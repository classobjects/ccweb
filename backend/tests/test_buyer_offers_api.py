# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The owner's offers API, `/api/buyer-offers`: a thin router over `app.buyer_offers`.

A manager only. Acceptance only marks the offer (`buyer_offers.mark_accepted`)
except in the one test that charges through a faked PayPal.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from app import buyer_offers, paypal
from app.config import settings
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Listing,
    OutboundMail,
    User,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.paypal import PayPalClient
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.conftest import item_of
from tests.test_buyer_offer_accept import FakePayPal
from tests.test_store_offers_api import (
    OWNER_EMAIL,
    _default_method,
    _offer_now,
    _offerable,
    _other_buyer,
    _owner_counters,
)

URL = "/api/buyer-offers"
D = Decimal


@pytest.fixture(autouse=True)
def _owner_is_mailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner has a mail address, so the owner's notices are queued."""
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)


@pytest.fixture(autouse=True)
def _acceptance_only_marks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accepting only marks the offer: no order, no charge."""
    monkeypatch.setattr(buyer_offers, "accept_hook", buyer_offers.mark_accepted)


@pytest.fixture
def payments_on(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """PayPal named, after `client` has started the app, so no sweeper runs."""
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "paypal_client_secret", "secret")


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """A verified, complete buyer with a default saved card."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


@pytest.fixture
def listing(db: Session) -> Listing:
    """The listing the offers are made on."""
    return _offerable(db)


def _steps(db: Session, offer_id: int) -> int:
    """How many steps the offer has."""
    return (
        db.scalar(
            select(func.count())
            .select_from(BuyerOfferStep)
            .where(BuyerOfferStep.buyer_offer_id == offer_id)
        )
        or 0
    )


def test_the_list_is_open_first_by_time_left_then_newest(
    client: TestClient,
    db: Session,
    buyer: User,
    admin_headers: dict[str, str],
) -> None:
    now = utcnow()
    first, second, third = (_offerable(db, title=f"Coin {n}") for n in (1, 2, 3))
    later = _offer_now(db, buyer, first, "60.00", now)
    sooner = _offer_now(db, buyer, second, "60.00", now - timedelta(hours=1))
    ended = _offer_now(db, buyer, third, "60.00", now)
    buyer_offers.withdraw(db, ended, user=buyer, now=now)
    db.commit()

    listed = client.get(URL, headers=admin_headers)

    assert listed.status_code == 200, listed.text
    assert [o["id"] for o in listed.json()] == [sooner, later, ended]
    assert listed.headers["X-Total-Count"] == "3"
    assert listed.json()[0]["customer"] == {
        "id": db.get_one(BuyerOffer, sooner).customer_id,
        "name": "Test Customer",
    }
    assert listed.json()[0]["waiting_on"] == "owner"

    open_only = client.get(URL, headers=admin_headers, params={"status": "open"})
    assert [o["id"] for o in open_only.json()] == [sooner, later]
    ended_only = client.get(URL, headers=admin_headers, params={"status": "ended"})
    assert [o["id"] for o in ended_only.json()] == [ended]
    by_listing = client.get(URL, headers=admin_headers, params={"listing_id": first.id})
    assert [o["id"] for o in by_listing.json()] == [later]
    by_item = client.get(
        URL, headers=admin_headers, params={"item_id": item_of(second).id}
    )
    assert [o["id"] for o in by_item.json()] == [sooner]
    bad = client.get(URL, headers=admin_headers, params={"status": "lost"})
    assert bad.status_code == 422, bad.text


def test_a_row_names_its_item_and_one_offer_can_be_asked_for(
    client: TestClient,
    db: Session,
    buyer: User,
    admin_headers: dict[str, str],
) -> None:
    """The console links each row to its item, and a message to its offer."""
    now = utcnow()
    first, second = (_offerable(db, title=f"Coin {n}") for n in (1, 2))
    wanted = _offer_now(db, buyer, first, "60.00", now)
    _offer_now(db, buyer, second, "60.00", now)
    db.commit()

    one = client.get(URL, headers=admin_headers, params={"offer_id": wanted})

    assert one.status_code == 200, one.text
    assert [o["id"] for o in one.json()] == [wanted]
    item = item_of(first)
    assert one.json()[0]["item_code"] == item.item_code
    assert one.json()[0]["item_kind"] == item.item_kind.code


def test_a_lapsed_offer_is_listed_as_ended(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    long_ago = utcnow() - timedelta(hours=buyer_offers.STEP_HOURS + 1)
    offer_id = _offer_now(db, buyer, listing, "60.00", long_ago)

    open_only = client.get(URL, headers=admin_headers, params={"status": "open"})
    ended_only = client.get(URL, headers=admin_headers, params={"status": "ended"})

    assert open_only.json() == []
    assert [(o["id"], o["status"]) for o in ended_only.json()] == [
        (offer_id, "expired")
    ]


@pytest.mark.usefixtures("payments_on")
def test_counter_accept_and_decline(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())

    countered = client.post(
        f"{URL}/{offer_id}/counter", headers=admin_headers, json={"amount": "95.00"}
    )
    assert countered.status_code == 200, countered.text
    assert countered.json()["waiting_on"] == "buyer"
    assert [s["from_owner"] for s in countered.json()["steps"]] == [False, True]

    not_your_turn = client.post(f"{URL}/{offer_id}/accept", headers=admin_headers)
    assert not_your_turn.status_code == 409, not_your_turn.text
    assert not_your_turn.json() == {
        "detail": "This offer is waiting for the other side"
    }

    second = _offer_now(db, buyer, _offerable(db), "60.00", utcnow())
    accepted = client.post(f"{URL}/{second}/accept", headers=admin_headers)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    third = _offer_now(db, buyer, _offerable(db), "60.00", utcnow())
    declined = client.post(f"{URL}/{third}/decline", headers=admin_headers)
    assert declined.status_code == 200, declined.text
    assert declined.json()["ended_reason"] == "The seller declined the offer"


@pytest.mark.usefixtures("payments_on")
def test_a_wrong_way_counter_is_refused_with_no_step(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())

    refused = client.post(
        f"{URL}/{offer_id}/counter", headers=admin_headers, json={"amount": "50.00"}
    )

    assert refused.status_code == 422, refused.text
    assert refused.json() == {
        "detail": "A counter of 50.00 must be above the buyer's offer of 60.00"
    }
    db.expire_all()
    assert _steps(db, offer_id) == 1


def test_accepting_a_lapsed_step_ends_the_offer_and_keeps_the_mail(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    long_ago = utcnow() - timedelta(hours=buyer_offers.STEP_HOURS + 1)
    offer_id = _offer_now(db, buyer, listing, "60.00", long_ago)

    refused = client.post(f"{URL}/{offer_id}/accept", headers=admin_headers)

    assert refused.status_code == 409, refused.text
    assert refused.json() == {"detail": "This offer has expired"}
    db.expire_all()
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.expired
    subjects = list(
        db.scalars(
            select(OutboundMail.subject).where(OutboundMail.to_address == buyer.email)
        )
    )
    assert any(s.startswith("Offer expired") for s in subjects)


def test_a_missing_offer_is_not_found(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    for action in ("accept", "decline"):
        refused = client.post(f"{URL}/999999/{action}", headers=admin_headers)
        assert refused.status_code == 404, refused.text
        assert refused.json() == {"detail": "Not found"}


def test_a_buyer_is_refused_every_console_route(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())

    for method, path, body in (
        ("GET", URL, None),
        ("POST", f"{URL}/{offer_id}/counter", {"amount": "95.00"}),
        ("POST", f"{URL}/{offer_id}/accept", None),
        ("POST", f"{URL}/{offer_id}/decline", None),
    ):
        refused = client.request(method, path, headers=customer_headers, json=body)
        assert refused.status_code == 403, (path, refused.text)
    db.expire_all()
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open


@pytest.fixture
def charged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[FakePayPal]:
    """Payments on after the app started, PayPal faked, acceptance real."""
    fake = FakePayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "paypal_client_secret", "secret")
    http = httpx.Client(transport=httpx.MockTransport(fake.handle))
    paypal_client = PayPalClient(settings, http)
    monkeypatch.setattr(paypal, "client", lambda: paypal_client)
    monkeypatch.setattr(buyer_offers, "accept_hook", buyer_offers.complete_acceptance)
    yield fake


def test_the_owner_accepts_and_the_buyer_is_charged(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
    charged: FakePayPal,
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())
    other = _other_buyer(db)
    other_offer = _offer_now(db, other, listing, "55.00", utcnow())

    accepted = client.post(f"{URL}/{offer_id}/accept", headers=admin_headers)

    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    assert accepted.json()["sales_order_id"] is not None
    assert len(charged.charges) == 1
    db.expire_all()
    assert db.get_one(BuyerOffer, other_offer).status is BuyerOfferStatus.declined


@pytest.mark.usefixtures("payments_on")
def test_an_owner_counter_after_a_buyer_counter(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())
    _owner_counters(db, offer_id, "95.00", utcnow())
    buyer_offers.counter(
        db, offer_id, D("70.00"), by_owner=False, user=buyer, now=utcnow()
    )
    db.commit()

    countered = client.post(
        f"{URL}/{offer_id}/counter", headers=admin_headers, json={"amount": "90.00"}
    )

    assert countered.status_code == 200, countered.text
    assert [s["amount"] for s in countered.json()["steps"]] == [
        "60.00",
        "95.00",
        "70.00",
        "90.00",
    ]


def test_an_owner_counter_needs_payments(
    client: TestClient,
    db: Session,
    buyer: User,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    """A counter the buyer could never pay for is not made: 503, as the store's."""
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())

    refused = client.post(
        f"{URL}/{offer_id}/counter", headers=admin_headers, json={"amount": "95.00"}
    )

    assert refused.status_code == 503, refused.text
    assert refused.json() == {"detail": "Payments are not set up"}
    db.expire_all()
    assert _steps(db, offer_id) == 1
