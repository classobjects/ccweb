# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Paying later for an accepted offer whose charge was refused.

`POST /payments/orders/{id}/pay` opens a PayPal order for the order's stored
total, as checkout does; the checkout capture route then takes the money.
Only the buyer's own pending order an accepted offer placed, within
`PAY_HOURS`, with no payment captured or under way. The order JSON carries
`pay_by` for such an order.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from app import buyer_offers, paypal
from app.buyer_offers import PAY_HOURS
from app.config import settings
from app.models import (
    BuyerOffer,
    Payment,
    PaymentStatus,
    SalesOrder,
    User,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.paypal import PayPalError
from app.schemas import OrderLineIn
from app.store_checkout import place_checkout_order
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_buyer_offer_accept import _default_method, _offer, _offerable, _status
from tests.test_checkout_payments import FakePayPal


class OfferPayPal(FakePayPal):
    """Checkout's fake PayPal; each saved-method charge answers `charge_answer`.

    By default the saved card is declined.
    """

    def __init__(self) -> None:
        """Script a declined saved-method charge."""
        super().__init__()
        self.charge_answer: dict[str, Any] | PayPalError = PayPalError(
            "declined", status=422, issue="INSTRUMENT_DECLINED"
        )

    def charge_saved_method(self, **_kwargs: object) -> dict[str, Any]:
        """Answer, or raise, `charge_answer`."""
        if isinstance(self.charge_answer, PayPalError):
            raise self.charge_answer
        return self.charge_answer


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[OfferPayPal]:
    """Payments on, and PayPal faked.

    Each test asks for `client` before this, so the app starts with
    payments off and runs no sweeper on the shared session.
    """
    fake = OfferPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """The signed-in customer, with a default saved card."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


def _refused_offer_order(db: Session, buyer: User, owner: User) -> tuple[int, int]:
    """An offer the owner accepted whose charge was refused: (offer, order)."""
    listing = _offerable(db)
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    buyer_offers.accept(db, offer_id, by_owner=True, user=owner, now=utcnow())
    order_id = db.get_one(BuyerOffer, offer_id).sales_order_id
    assert order_id is not None
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    return offer_id, order_id


def _pay(
    client: TestClient, headers: dict[str, str], order_id: int, **body: object
) -> Response:
    """POST /payments/orders/{id}/pay."""
    return client.post(
        f"/api/payments/orders/{order_id}/pay",
        json={"method": "card", **body},
        headers=headers,
    )


def test_pay_later_opens_paypal_order_then_capture_pays(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    _offer_id, order_id = _refused_offer_order(db, buyer, admin_user)
    order = db.get_one(SalesOrder, order_id)
    total = order.total_amount

    response = _pay(client, customer_headers, order_id, save_method=True)

    assert response.status_code == 200, response.text
    assert response.json() == {"order_id": order_id, "paypal_order_id": "PP-ORDER-1"}
    created = pp.created[0]
    assert created["total"].total == total
    assert created["reference"] == f"ccweb-{order_id}"
    assert created["vault"] is not None
    payment = db.scalars(
        select(Payment)
        .where(Payment.sales_order_id == order_id)
        .order_by(Payment.id.desc())
    ).first()
    assert payment is not None
    assert created["request_id"] == f"order-{payment.id}"
    assert payment.status is PaymentStatus.created
    assert payment.save_method is True

    captured = client.post(
        f"/api/payments/checkout/{order_id}/capture", headers=customer_headers
    )

    assert captured.status_code == 200, captured.text
    assert captured.json()["status"] == "paid"


def test_pay_later_refuses_checkout_order_and_paid_order(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    listing = _offerable(db, minimum_offer=None)
    checkout = place_checkout_order(
        db, buyer, [OrderLineIn(listing_id=listing.id, quantity=1)], None
    )
    db.commit()

    response = _pay(client, customer_headers, checkout.id)

    assert response.status_code == 409
    assert "offer" in response.json()["detail"]

    _offer_id, order_id = _refused_offer_order(db, buyer, admin_user)
    assert _pay(client, customer_headers, order_id).status_code == 200
    # A payment under way: a second Pay is refused until it ends.
    under_way = _pay(client, customer_headers, order_id)
    assert under_way.status_code == 409
    assert "under way" in under_way.json()["detail"]
    client.post(f"/api/payments/checkout/{order_id}/capture", headers=customer_headers)

    paid = _pay(client, customer_headers, order_id)

    assert paid.status_code == 409
    assert "not waiting for payment" in paid.json()["detail"]
    assert len(pp.created) == 1


def test_pay_later_refused_after_the_time_to_pay(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    offer_id, order_id = _refused_offer_order(db, buyer, admin_user)
    db.get_one(BuyerOffer, offer_id).ended_at = utcnow() - timedelta(
        hours=PAY_HOURS, minutes=1
    )
    db.commit()

    response = _pay(client, customer_headers, order_id)

    assert response.status_code == 409
    assert "time to pay" in response.json()["detail"]
    assert pp.created == []


def test_pay_later_is_the_buyer_s_own_and_needs_payments(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _offer_id, order_id = _refused_offer_order(db, buyer, admin_user)

    assert _pay(client, admin_headers, order_id).status_code == 404
    assert _pay(client, customer_headers, order_id + 1000).status_code == 404
    paypal_kind = _pay(
        client, customer_headers, order_id, method="paypal", save_method=True
    )
    assert paypal_kind.status_code == 422
    monkeypatch.setattr(settings, "paypal_client_id", None)
    assert _pay(client, customer_headers, order_id).status_code == 503
    assert pp.created == []


def test_order_json_carries_pay_by(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    offer_id, order_id = _refused_offer_order(db, buyer, admin_user)
    ended_at = db.get_one(BuyerOffer, offer_id).ended_at
    assert ended_at is not None
    listing = _offerable(db, minimum_offer=None)
    checkout = place_checkout_order(
        db, buyer, [OrderLineIn(listing_id=listing.id, quantity=1)], None
    )
    db.commit()

    orders = client.get("/api/orders?mine=true", headers=customer_headers).json()

    by_id = {o["id"]: o for o in orders}
    pay_by = datetime.fromisoformat(by_id[order_id]["pay_by"])
    assert pay_by == ended_at + timedelta(hours=PAY_HOURS)
    assert by_id[checkout.id]["pay_by"] is None
    one = client.get(f"/api/orders/{order_id}", headers=customer_headers).json()
    assert datetime.fromisoformat(one["pay_by"]) == pay_by


def test_no_pay_by_while_a_payment_is_under_way(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    """The shop's unconfirmed charge, or a checkout open: no Pay now.

    `charge_pending` says which is the shop's own charge awaiting PayPal.
    """
    _offer_id, refused_id = _refused_offer_order(db, buyer, admin_user)
    pp.charge_answer = PayPalError("unavailable", status=503)
    listing = _offerable(db)
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    unconfirmed_offer_id = offer.id
    buyer_offers.accept(
        db, unconfirmed_offer_id, by_owner=True, user=admin_user, now=utcnow()
    )
    unconfirmed_id = db.get_one(BuyerOffer, unconfirmed_offer_id).sales_order_id
    assert unconfirmed_id is not None

    def shown(order_id: int) -> tuple[object, object]:
        """The order's `pay_by` and `charge_pending`, as the buyer reads them."""
        one = client.get(f"/api/orders/{order_id}", headers=customer_headers).json()
        return one["pay_by"], one["charge_pending"]

    assert shown(unconfirmed_id) == (None, True)
    listed = client.get("/api/orders?mine=true", headers=customer_headers).json()
    by_id = {o["id"]: o for o in listed}
    assert (
        by_id[unconfirmed_id]["pay_by"],
        by_id[unconfirmed_id]["charge_pending"],
    ) == (
        None,
        True,
    )
    pay_by, pending = shown(refused_id)
    assert pay_by is not None
    assert pending is False

    # The buyer opens a checkout for the refused one: no Pay now while it is open.
    assert _pay(client, customer_headers, refused_id).status_code == 200
    assert shown(refused_id) == (None, False)


@pytest.mark.parametrize(
    ("answer", "order_status", "with_pay_by", "charge_pending"),
    [
        ("declined", "pending", True, False),
        ("unclear", "pending", False, True),
    ],
)
def test_an_offer_accepted_at_once_says_how_its_order_stands(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    pp: OfferPayPal,
    answer: str,
    order_status: str,
    with_pay_by: bool,
    charge_pending: bool,
) -> None:
    """The create answer carries the order's status, `pay_by` and `charge_pending`."""
    if answer == "unclear":
        pp.charge_answer = PayPalError("unavailable", status=503)
    listing = _offerable(db)
    db.commit()
    quoted = client.post(
        "/api/my-offers/quote",
        json={"listing_id": listing.id, "amount": "85.00"},
        headers=customer_headers,
    )
    assert quoted.status_code == 200, quoted.text

    made = client.post(
        "/api/my-offers",
        json={
            "listing_id": listing.id,
            "amount": "85.00",
            "expected_total": quoted.json()["total"],
        },
        headers=customer_headers,
    )

    assert made.status_code == 201, made.text
    body = made.json()
    assert body["status"] == "accepted"
    assert body["order_status"] == order_status
    assert (body["pay_by"] is not None) is with_pay_by
    assert body["charge_pending"] is charge_pending


def test_abandon_keeps_an_offer_order(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    """Closing PayPal's window voids the attempt; the accepted offer's order stays."""
    _offer_id, order_id = _refused_offer_order(db, buyer, admin_user)
    assert _pay(client, customer_headers, order_id).status_code == 200

    response = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )

    assert response.status_code == 204
    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    statuses = db.scalars(
        select(Payment.status).where(Payment.sales_order_id == order_id)
    ).all()
    assert PaymentStatus.created not in statuses
    # And the buyer may try again.
    assert _pay(client, customer_headers, order_id).status_code == 200


def test_abandon_leaves_the_shop_s_unconfirmed_charge(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    buyer: User,
    admin_user: User,
    pp: OfferPayPal,
) -> None:
    """Acceptance's charge, unclear under a real PayPal id, is not the buyer's to void.

    It is left for the payment sweep, which asks PayPal what became of it.
    """
    pp.charge_answer = {"id": "PP-CHARGE", "status": "CREATED"}
    listing = _offerable(db)
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    buyer_offers.accept(db, offer_id, by_owner=True, user=admin_user, now=utcnow())
    order_id = db.get_one(BuyerOffer, offer_id).sales_order_id
    assert order_id is not None
    charge = db.scalars(select(Payment).where(Payment.sales_order_id == order_id)).one()
    charge_id = charge.id
    assert charge.paypal_order_id == "PP-CHARGE"
    assert charge.status is PaymentStatus.created

    response = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )

    assert response.status_code == 204
    db.expire_all()
    assert db.get_one(Payment, charge_id).status is PaymentStatus.created
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
