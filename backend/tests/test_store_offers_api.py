# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer's offers API, `/api/my-offers`: a thin router over `app.buyer_offers`.

The negotiation's rules are `test_buyer_offers.py`'s; here, what the routes
answer and what they leave written: a refusal rolls back, except an expiry
the call itself wrote, which is committed before the refusal is answered.
Acceptance only marks the offer (`buyer_offers.mark_accepted`) unless a test
says otherwise.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from app import buyer_offers
from app.account_state import add_shipping_address
from app.buyer_offers import OfferRefused
from app.config import settings
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Customer,
    Listing,
    OutboundMail,
    PaymentMethodKind,
    SavedPaymentMethod,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.schemas import ShipToIn
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.conftest import _token_headers, build_listing

URL = "/api/my-offers"
OWNER_EMAIL = "owner@example.com"
OTHER_PASSWORD = "otherpassword"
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


def _default_method(db: Session, customer: Customer) -> None:
    """Give the customer a default saved card, committed."""
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id=f"TOK-{customer.id}",
            kind=PaymentMethodKind.card,
            display_hint="Visa ending 4242",
            is_default=True,
        )
    )
    db.commit()


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """A verified, complete buyer with a default saved card."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


@pytest.fixture
def headers(client: TestClient, buyer: User) -> dict[str, str]:
    """The buyer, signed in."""
    return _token_headers(client, buyer.email, "customerpassword")


def _offerable(db: Session, **overrides: object) -> Listing:
    """A store listing at 100.00 taking offers, minimum 80.00, committed."""
    values: dict[str, object] = {
        "price": D("100.00"),
        "minimum_offer": D("80.00"),
        "accepts_offers": True,
        "quantity_available": 1,
        "title": "1881-S Morgan Dollar",
        # Named by its title alone: no description to head it instead.
        "description": "",
    }
    values.update(overrides)
    return build_listing(db, **values)


@pytest.fixture
def listing(db: Session) -> Listing:
    """The listing the offers are made on."""
    return _offerable(db)


def _other_buyer(db: Session) -> User:
    """A second complete buyer with a default card, committed."""
    user = User(
        email="other@example.com",
        full_name="Other Buyer",
        hashed_password=hash_password(OTHER_PASSWORD),
        role=UserRole.customer,
        email_verified_at=utcnow(),
    )
    db.add(user)
    db.commit()
    customer = customer_for_user(db, user)
    customer.phone = "+1 860 555 0101"
    db.commit()
    add_shipping_address(
        db,
        customer,
        ShipToIn(line1="2 Main St", city="Albany", state="NY", postal_code="12207"),
    )
    _default_method(db, customer)
    return user


def _offer_now(
    db: Session, user: User, listing: Listing, amount: str, now: datetime
) -> int:
    """An offer made directly, at `now`, committed; its id."""
    quoted = buyer_offers.quote(db, user, listing.id, D(amount))
    offer = buyer_offers.make_offer(
        db, user, listing.id, D(amount), quoted.total, now=now
    )
    db.commit()
    return offer.id


def _owner_counters(db: Session, offer_id: int, amount: str, now: datetime) -> None:
    """The owner counters, committed."""
    owner = db.scalar(select(User).where(User.role == UserRole.manager))
    if owner is None:
        owner = User(
            email="manager@example.com",
            full_name="Owner",
            hashed_password="x",
            role=UserRole.manager,
        )
        db.add(owner)
        db.commit()
    buyer_offers.counter(db, offer_id, D(amount), by_owner=True, user=owner, now=now)
    db.commit()


def _post_offer(
    client: TestClient, headers: dict[str, str], listing_id: int, amount: str
) -> httpx.Response:
    """Quote, then offer with the quoted total; the response."""
    quoted = client.post(
        f"{URL}/quote",
        headers=headers,
        json={"listing_id": listing_id, "amount": amount},
    )
    assert quoted.status_code == 200, quoted.text
    return client.post(
        URL,
        headers=headers,
        json={
            "listing_id": listing_id,
            "amount": amount,
            "expected_total": quoted.json()["total"],
        },
    )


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


def _mail_subjects(db: Session, to: str) -> list[str]:
    """The subjects of the mail queued to one address, oldest first."""
    return list(
        db.scalars(
            select(OutboundMail.subject)
            .where(OutboundMail.to_address == to)
            .order_by(OutboundMail.id)
        )
    )


@pytest.mark.usefixtures("payments_on")
def test_quote_equals_the_stored_step_figures(
    client: TestClient,
    db: Session,
    headers: dict[str, str],
    listing: Listing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "shop_shipping_flat", D("5.00"))

    quoted = client.post(
        f"{URL}/quote",
        headers=headers,
        json={"listing_id": listing.id, "amount": "70.00"},
    )
    assert quoted.status_code == 200, quoted.text
    figures = quoted.json()
    assert figures == {
        "subtotal": "70.00",
        "shipping": "5.00",
        "insurance": "0.00",
        "tax": "0.00",
        "total": "75.00",
    }

    made = client.post(
        URL,
        headers=headers,
        json={"listing_id": listing.id, "amount": "70.00", "expected_total": "75.00"},
    )

    assert made.status_code == 201, made.text
    body = made.json()
    assert set(body) == {
        "id",
        "listing_id",
        "listing_title",
        "item_photo_url",
        "status",
        "ended_reason",
        "waiting_on",
        "expires_at",
        "sales_order_id",
        "order_status",
        "pay_by",
        "charge_pending",
        "steps",
    }
    assert (body["status"], body["waiting_on"]) == ("open", "owner")
    assert (body["order_status"], body["pay_by"], body["charge_pending"]) == (
        None,
        None,
        False,
    )
    assert body["listing_title"] == "1881-S Morgan Dollar"
    assert body["item_photo_url"] is None
    step = body["steps"][0]
    assert {k: step[k] for k in figures} == figures
    assert (step["amount"], step["from_owner"]) == ("70.00", False)
    db.expire_all()
    stored = db.scalars(
        select(BuyerOfferStep).where(BuyerOfferStep.buyer_offer_id == body["id"])
    ).one()
    assert (stored.subtotal, stored.shipping, stored.tax, stored.total) == (
        D("70.00"),
        D("5.00"),
        D("0.00"),
        D("75.00"),
    )


@pytest.mark.usefixtures("payments_on")
def test_a_changed_total_is_refused_and_nothing_is_written(
    client: TestClient, db: Session, headers: dict[str, str], listing: Listing
) -> None:
    refused = client.post(
        URL,
        headers=headers,
        json={"listing_id": listing.id, "amount": "70.00", "expected_total": "1.00"},
    )

    assert refused.status_code == 409, refused.text
    assert refused.json() == {
        "detail": "The total has changed to 70.00; review your offer"
    }
    assert db.scalar(select(func.count()).select_from(BuyerOffer)) == 0


@pytest.mark.usefixtures("payments_on")
def test_an_offer_at_the_minimum_is_accepted_at_once(
    client: TestClient, headers: dict[str, str], listing: Listing
) -> None:
    made = _post_offer(client, headers, listing.id, "85.00")

    assert made.status_code == 201, made.text
    assert (made.json()["status"], made.json()["waiting_on"]) == ("accepted", None)
    assert made.json()["expires_at"] is None


def test_payments_off_refuses_every_offer_write(
    client: TestClient, db: Session, headers: dict[str, str], listing: Listing
) -> None:
    for path, body in (
        (URL, {"listing_id": listing.id, "amount": "70.00", "expected_total": "70"}),
        (f"{URL}/1/counter", {"amount": "70.00", "expected_total": "70.00"}),
        (f"{URL}/1/accept", None),
    ):
        refused = client.post(path, headers=headers, json=body)
        assert refused.status_code == 503, (path, refused.text)
        assert refused.json() == {"detail": "Payments are not set up"}
    assert db.scalar(select(func.count()).select_from(BuyerOffer)) == 0


@pytest.mark.usefixtures("payments_on")
def test_an_incomplete_account_is_answered_as_checkout_answers_it(
    client: TestClient, db: Session, buyer: User, headers: dict[str, str]
) -> None:
    listing = _offerable(db)
    customer_for_user(db, buyer).phone = None
    db.commit()

    refused = client.post(
        URL,
        headers=headers,
        json={"listing_id": listing.id, "amount": "70.00", "expected_total": "70.00"},
    )

    assert refused.status_code == 409, refused.text
    assert refused.json() == {
        "detail": "Complete your account first",
        "missing": ["phone"],
    }


@pytest.mark.usefixtures("payments_on")
def test_the_list_is_open_first_then_newest(
    client: TestClient, db: Session, buyer: User, headers: dict[str, str]
) -> None:
    first, second, third = (_offerable(db, title=f"Coin {n}") for n in (1, 2, 3))
    older_open = _post_offer(client, headers, first.id, "70.00").json()["id"]
    ended = _post_offer(client, headers, second.id, "70.00").json()["id"]
    withdrawn = client.post(f"{URL}/{ended}/withdraw", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    newer_open = _post_offer(client, headers, third.id, "70.00").json()["id"]

    listed = client.get(URL, headers=headers)

    assert listed.status_code == 200, listed.text
    assert [o["id"] for o in listed.json()] == [newer_open, older_open, ended]
    assert listed.json()[2]["ended_reason"] == "The buyer withdrew the offer"
    assert "customer" not in listed.json()[0]


@pytest.mark.usefixtures("payments_on")
def test_counter_then_accept_the_sellers_counter(
    client: TestClient, db: Session, buyer: User, headers: dict[str, str]
) -> None:
    listing = _offerable(db, minimum_offer=None)
    offer_id = _post_offer(client, headers, listing.id, "60.00").json()["id"]
    _owner_counters(db, offer_id, "90.00", utcnow())

    quoted = client.post(
        f"{URL}/quote",
        headers=headers,
        json={"listing_id": listing.id, "amount": "75.00"},
    ).json()
    countered = client.post(
        f"{URL}/{offer_id}/counter",
        headers=headers,
        json={"amount": "75.00", "expected_total": quoted["total"]},
    )
    assert countered.status_code == 200, countered.text
    assert countered.json()["waiting_on"] == "owner"
    assert [s["amount"] for s in countered.json()["steps"]] == [
        "60.00",
        "90.00",
        "75.00",
    ]
    _owner_counters(db, offer_id, "85.00", utcnow())

    accepted = client.post(f"{URL}/{offer_id}/accept", headers=headers)

    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"


@pytest.mark.usefixtures("payments_on")
def test_a_counter_whose_total_changed_is_refused(
    client: TestClient, db: Session, buyer: User, headers: dict[str, str]
) -> None:
    listing = _offerable(db, minimum_offer=None)
    offer_id = _post_offer(client, headers, listing.id, "60.00").json()["id"]
    _owner_counters(db, offer_id, "90.00", utcnow())

    refused = client.post(
        f"{URL}/{offer_id}/counter",
        headers=headers,
        json={"amount": "75.00", "expected_total": "1.00"},
    )

    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == (
        "The total has changed to 75.00; review your offer"
    )
    db.expire_all()
    assert _steps(db, offer_id) == 2


def test_decline_the_sellers_counter(
    client: TestClient, db: Session, buyer: User, headers: dict[str, str]
) -> None:
    listing = _offerable(db, minimum_offer=None)
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())
    _owner_counters(db, offer_id, "90.00", utcnow())

    declined = client.post(f"{URL}/{offer_id}/decline", headers=headers)

    assert declined.status_code == 200, declined.text
    assert declined.json()["status"] == "declined"
    assert declined.json()["ended_reason"] == "The buyer declined the seller's counter"
    assert declined.json()["waiting_on"] is None


@pytest.mark.usefixtures("payments_on")
def test_a_refused_counter_leaves_no_step_written(
    client: TestClient,
    db: Session,
    buyer: User,
    headers: dict[str, str],
    listing: Listing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())
    _owner_counters(db, offer_id, "95.00", utcnow())

    def refuse_after_the_step(*_: object) -> None:
        """Refuse as acceptance does with payments off, after the step is added."""
        raise OfferRefused(503, "Payments are not set up")

    monkeypatch.setattr(buyer_offers, "accept_hook", refuse_after_the_step)
    quoted = client.post(
        f"{URL}/quote", headers=headers, json={"listing_id": listing.id, "amount": "85"}
    ).json()

    refused = client.post(
        f"{URL}/{offer_id}/counter",
        headers=headers,
        json={"amount": "85.00", "expected_total": quoted["total"]},
    )

    assert refused.status_code == 503, refused.text
    db.expire_all()
    assert _steps(db, offer_id) == 2
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open


def test_accepting_a_lapsed_step_ends_the_offer_and_keeps_the_mail(
    client: TestClient,
    db: Session,
    buyer: User,
    headers: dict[str, str],
    listing: Listing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    long_ago = utcnow() - timedelta(hours=buyer_offers.STEP_HOURS + 1)
    offer_id = _offer_now(db, buyer, listing, "60.00", long_ago)
    _owner_counters(db, offer_id, "95.00", long_ago + timedelta(minutes=1))
    before = len(_mail_subjects(db, buyer.email))
    monkeypatch.setattr(settings, "paypal_client_id", "cid")

    refused = client.post(f"{URL}/{offer_id}/accept", headers=headers)

    assert refused.status_code == 409, refused.text
    assert refused.json() == {"detail": "This offer has expired"}
    db.expire_all()
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.expired
    subjects = _mail_subjects(db, buyer.email)
    assert len(subjects) == before + 1
    assert subjects[-1].startswith("Offer expired")
    assert _mail_subjects(db, OWNER_EMAIL)[-1].startswith("Offer expired")


def test_a_lapsed_step_reads_as_expired_and_nothing_is_written(
    client: TestClient,
    db: Session,
    buyer: User,
    headers: dict[str, str],
    listing: Listing,
) -> None:
    long_ago = utcnow() - timedelta(hours=buyer_offers.STEP_HOURS + 1)
    offer_id = _offer_now(db, buyer, listing, "60.00", long_ago)

    listed = client.get(URL, headers=headers)

    assert listed.status_code == 200, listed.text
    shown = listed.json()[0]
    assert (shown["status"], shown["waiting_on"]) == ("expired", None)
    assert shown["ended_reason"] == buyer_offers.EXPIRED_REASON
    db.expire_all()
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open


@pytest.mark.usefixtures("payments_on")
def test_withdraw_an_unanswered_offer(
    client: TestClient, headers: dict[str, str], listing: Listing
) -> None:
    offer_id = _post_offer(client, headers, listing.id, "60.00").json()["id"]

    withdrawn = client.post(f"{URL}/{offer_id}/withdraw", headers=headers)

    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "withdrawn"


@pytest.mark.usefixtures("payments_on")
def test_another_buyers_offer_is_not_found(
    client: TestClient, db: Session, buyer: User, listing: Listing
) -> None:
    other = _other_buyer(db)
    offer_id = _offer_now(db, buyer, listing, "60.00", utcnow())
    _owner_counters(db, offer_id, "95.00", utcnow())
    theirs = _token_headers(client, other.email, OTHER_PASSWORD)

    for action, body in (
        ("counter", {"amount": "70.00", "expected_total": "70.00"}),
        ("accept", None),
        ("decline", None),
        ("withdraw", None),
    ):
        refused = client.post(f"{URL}/{offer_id}/{action}", headers=theirs, json=body)
        assert refused.status_code == 404, (action, refused.text)
        assert refused.json() == {"detail": "Not found"}
    assert client.get(URL, headers=theirs).json() == []
    db.expire_all()
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open


def test_a_manager_has_no_store_offers(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    refused = client.get(URL, headers=admin_headers)

    assert refused.status_code == 403, refused.text
    assert refused.json() == {"detail": "Only customers have a store account"}


def test_signed_out_is_401(client: TestClient) -> None:
    assert client.get(URL).status_code == 401
