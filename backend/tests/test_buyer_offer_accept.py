# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Accepting a buyer's offer places the order and charges the saved method.

PayPal is faked at the HTTP transport, so the request the real client builds
is the one judged. A sale by checkout, and ending a listing, decline the
open offers on it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from app import buyer_offers, paypal
from app.account_state import add_shipping_address
from app.buyer_offers import OfferRefused
from app.config import settings
from app.mail import shop_link
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    Customer,
    Listing,
    OutboundMail,
    Payment,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderStatus,
    SavedPaymentMethod,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.paypal import PayPalClient
from app.schemas import OrderLineIn, ShipToIn
from app.security import hash_password
from app.store_checkout import place_checkout_order
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import build_listing

OWNER_EMAIL = "owner@example.com"
D = Decimal


@dataclass
class FakePayPal:
    """PayPal's side of the wire: records each charge, answers as scripted.

    `mode` is `completed`, `declined` (HTTP 422, `INSTRUMENT_DECLINED`),
    `denied` (an order whose capture was DECLINED) or `timeout`.
    """

    mode: str = "completed"
    charges: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer the token fetch, and each charge as `mode` says."""
        if request.url.path == "/v1/oauth2/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        self.charges.append(request)
        if self.mode == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if self.mode == "declined":
            return httpx.Response(
                422,
                json={
                    "name": "UNPROCESSABLE_ENTITY",
                    "details": [{"issue": "INSTRUMENT_DECLINED"}],
                },
            )
        value = json.loads(request.content)["purchase_units"][0]["amount"]["value"]
        capture = {
            "id": f"CAP-{len(self.charges)}",
            "status": "DECLINED" if self.mode == "denied" else "COMPLETED",
            "amount": {"currency_code": "USD", "value": value},
        }
        return httpx.Response(
            201,
            json={
                "id": f"PP-{len(self.charges)}",
                "status": "COMPLETED",
                "payment_source": {"card": {"brand": "VISA", "last_digits": "4242"}},
                "purchase_units": [{"payments": {"captures": [capture]}}],
            },
        )

    def bodies(self) -> list[dict[str, Any]]:
        """Each charge's JSON body, oldest first."""
        return [json.loads(request.content) for request in self.charges]


@pytest.fixture(autouse=True)
def _owner_is_mailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner has a mail address, so the owner's notices are queued."""
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakePayPal]:
    """Payments on, and PayPal faked at the transport.

    Asked for by each test that accepts, never by one that starts the app
    (`client`): with payments on, the app would start its payment sweeper.
    """
    fake = FakePayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "paypal_client_secret", "secret")
    http = httpx.Client(transport=httpx.MockTransport(fake.handle))
    client = PayPalClient(settings, http)
    monkeypatch.setattr(paypal, "client", lambda: client)
    yield fake


def _default_method(db: Session, customer: Customer) -> SavedPaymentMethod:
    """Give the customer a default saved card."""
    method = SavedPaymentMethod(
        customer_id=customer.id,
        paypal_token_id=f"TOK-{customer.id}",
        kind=PaymentMethodKind.card,
        display_hint="Visa ending 4242",
        is_default=True,
    )
    db.add(method)
    db.flush()
    return method


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """A verified, complete buyer in NY with a default saved card."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


@pytest.fixture
def owner(admin_user: User) -> User:
    """The shop owner's console login."""
    return admin_user


def _another_buyer(db: Session, email: str) -> User:
    """A second complete buyer with a default saved card."""
    user = User(
        email=email,
        full_name="Other Buyer",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
        email_verified_at=utcnow(),
    )
    db.add(user)
    db.flush()
    customer = customer_for_user(db, user)
    customer.phone = "+1 860 555 0101"
    db.flush()
    add_shipping_address(
        db,
        customer,
        ShipToIn(line1="2 Main St", city="Albany", state="NY", postal_code="12207"),
    )
    _default_method(db, customer)
    return user


def _offerable(db: Session, **overrides: object) -> Listing:
    """A store listing at 100.00 taking offers, minimum 80.00, one unit."""
    values: dict[str, object] = {
        "price": D("100.00"),
        "minimum_offer": D("80.00"),
        "accepts_offers": True,
        "quantity_available": 1,
        "title": "1881-S Morgan Dollar",
    }
    values.update(overrides)
    return build_listing(db, **values)


@pytest.fixture
def listing(db: Session) -> Listing:
    """The listing the offers are made on."""
    return _offerable(db)


def _offer(
    db: Session, user: User, listing: Listing, amount: str, now: datetime
) -> BuyerOffer:
    """Make an offer at `amount`, sending the total the quote shows."""
    quoted = buyer_offers.quote(db, user, listing.id, D(amount))
    return buyer_offers.make_offer(
        db, user, listing.id, D(amount), quoted.total, now=now
    )


def _accept(db: Session, offer_id: int, owner: User) -> BuyerOffer:
    """The owner accepts the buyer's step."""
    return buyer_offers.accept(db, offer_id, by_owner=True, user=owner, now=utcnow())


def _mails(db: Session, to: str) -> list[OutboundMail]:
    """The mail queued to one address, oldest first."""
    return list(
        db.scalars(
            select(OutboundMail)
            .where(OutboundMail.to_address == to)
            .order_by(OutboundMail.id)
        )
    )


def _status(db: Session, order: SalesOrder) -> str:
    """The order's status code."""
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def _history(db: Session, order_id: int) -> list[str]:
    """The `after` text of each history row of the order, oldest first."""
    return [
        row.to_value or ""
        for row in db.scalars(
            select(SalesOrderChange)
            .where(SalesOrderChange.sales_order_id == order_id)
            .order_by(SalesOrderChange.id)
        )
    ]


def _payment(db: Session, order_id: int) -> Payment:
    """The order's one payment."""
    return db.scalars(select(Payment).where(Payment.sales_order_id == order_id)).one()


def test_accept_charges_and_pays(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id, step_total = offer.id, offer.steps[-1].total

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.status is BuyerOfferStatus.accepted
    assert offer.sales_order_id is not None
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "paid"
    assert order.total_amount == step_total
    assert order.subtotal_amount == D("70.00")
    payment = _payment(db, order.id)
    assert payment.status is PaymentStatus.captured
    assert payment.paypal_order_id == "PP-1"
    assert payment.capture_id == "CAP-1"
    assert payment.amount == step_total
    assert db.get_one(Listing, listing.id).quantity_available == 0
    assert pp.charges[0].headers["paypal-request-id"] == f"offer-charge-{offer_id}-0"
    assert pp.bodies()[0]["payment_source"] == {
        "card": {
            "vault_id": f"TOK-{offer.customer_id}",
            "stored_credential": {
                "payment_initiator": "MERCHANT",
                "payment_type": "UNSCHEDULED",
                "usage": "SUBSEQUENT",
            },
        }
    }
    history = _history(db, order.id)
    assert f"Placed from offer {offer_id} at 70.00, accepted by Test Admin" in history
    assert any(
        "accepted and paid" in m.subject.lower() for m in _mails(db, buyer.email)
    )
    assert any(
        "accepted and paid" in m.subject.lower() for m in _mails(db, OWNER_EMAIL)
    )


def test_offer_at_minimum_is_charged_at_once(
    db: Session, buyer: User, listing: Listing, pp: FakePayPal
) -> None:
    offer = _offer(db, buyer, listing, "85.00", utcnow())
    offer = db.get_one(BuyerOffer, offer.id)

    assert offer.status is BuyerOfferStatus.accepted
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "paid"
    assert order.placed_by_id == buyer.id
    assert (
        f"Placed from offer {offer.id} at 85.00, accepted at the minimum offer"
        in _history(db, order.id)
    )


def test_accept_uses_step_figures_and_address(
    db: Session,
    buyer: User,
    owner: User,
    listing: Listing,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "shop_shipping_flat", D("5.00"))
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    step = offer.steps[-1]
    offer_id, address_id = offer.id, step.shipping_address_id
    assert step.shipping == D("5.00")
    # After the step: the shipping charge and the buyer's address both change.
    monkeypatch.setattr(settings, "shop_shipping_flat", D("9.00"))
    moved = add_shipping_address(
        db,
        customer_for_user(db, buyer),
        ShipToIn(line1="9 Elm St", city="Hartford", state="CT", postal_code="06103"),
    )
    assert moved.id != address_id

    _accept(db, offer_id, owner)

    order = db.get_one(SalesOrder, db.get_one(BuyerOffer, offer_id).sales_order_id)
    assert order.subtotal_amount == D("70.00")
    assert order.shipping_amount == D("5.00")
    assert order.tax_amount == D("0.00")
    assert order.total_amount == D("75.00")
    assert order.shipping_address_id == address_id
    assert pp.bodies()[0]["purchase_units"][0]["amount"]["value"] == "75.00"


def test_accept_declines_others_when_sold_out(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    other = _another_buyer(db, "other@example.com")
    now = utcnow()
    mine = _offer(db, buyer, listing, "70.00", now)
    theirs = _offer(db, other, listing, "60.00", now)
    mine_id, theirs_id = mine.id, theirs.id

    _accept(db, mine_id, owner)

    ended = db.get_one(BuyerOffer, theirs_id)
    assert ended.status is BuyerOfferStatus.declined
    assert ended.ended_reason == "The item sold to another buyer"
    assert any("declined" in m.subject for m in _mails(db, other.email))
    assert db.get_one(BuyerOffer, mine_id).status is BuyerOfferStatus.accepted


def test_accept_keeps_others_when_stock_remains(
    db: Session, buyer: User, owner: User, pp: FakePayPal
) -> None:
    listing = _offerable(db, quantity_available=2)
    other = _another_buyer(db, "other@example.com")
    now = utcnow()
    mine = _offer(db, buyer, listing, "70.00", now)
    theirs = _offer(db, other, listing, "60.00", now)
    mine_id, theirs_id = mine.id, theirs.id

    _accept(db, mine_id, owner)

    assert db.get_one(BuyerOffer, theirs_id).status is BuyerOfferStatus.open
    assert db.get_one(Listing, listing.id).quantity_available == 1


def test_charge_refused_leaves_order_pending(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    pp.mode = "declined"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.status is BuyerOfferStatus.accepted
    assert offer.charge_attempts == 1
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert db.get_one(Listing, listing.id).quantity_available == 0
    assert _payment(db, order.id).status is PaymentStatus.denied
    assert "Charge refused: Visa ending 4242" in _history(db, order.id)
    buyer_mail = _mails(db, buyer.email)[-1]
    assert shop_link("/orders") in buyer_mail.body
    assert "48 hours" in buyer_mail.body
    assert any("not paid" in m.subject.lower() for m in _mails(db, OWNER_EMAIL))


def test_capture_declined_is_a_refused_charge(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    pp.mode = "denied"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    payment = _payment(db, order.id)
    assert payment.status is PaymentStatus.denied
    assert payment.paypal_order_id == "PP-1"
    assert offer.charge_attempts == 1


def test_charge_timeout_flags_attention(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    pp.mode = "timeout"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.charge_attempts == 0
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert order.attention == f"Charge for offer {offer_id} not confirmed: check PayPal"
    assert _payment(db, order.id).status is PaymentStatus.created


def test_no_default_method_is_a_refused_charge(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    for method in db.scalars(select(SavedPaymentMethod)):
        method.is_default = False
    db.flush()

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert pp.charges == []
    assert "Charge refused: no default payment method" in _history(db, order.id)
    assert shop_link("/orders") in _mails(db, buyer.email)[-1].body


def test_acceptance_refused_when_payments_are_off(
    db: Session,
    buyer: User,
    owner: User,
    listing: Listing,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    monkeypatch.setattr(settings, "paypal_client_id", None)

    with pytest.raises(OfferRefused) as refused:
        _accept(db, offer.id, owner)

    assert (refused.value.status, refused.value.detail) == (
        503,
        "Payments are not set up",
    )
    assert db.scalar(select(SalesOrder.id)) is None
    assert pp.charges == []


def test_checkout_sellout_declines_open_offers(
    db: Session, buyer: User, listing: Listing
) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    shopper = _another_buyer(db, "shopper@example.com")

    place_checkout_order(
        db, shopper, [OrderLineIn(listing_id=listing.id, quantity=1)], None
    )

    ended = db.get_one(BuyerOffer, offer_id)
    assert ended.status is BuyerOfferStatus.declined
    assert ended.ended_reason == "The item is no longer for sale"
    assert any("declined" in m.subject for m in _mails(db, buyer.email))


def test_ending_listing_declines_open_offers(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    buyer: User,
    listing: Listing,
) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    response = client.post(f"/api/listings/{listing.id}/end", headers=admin_headers)

    assert response.status_code == 200, response.text
    ended = db.get_one(BuyerOffer, offer_id)
    assert ended.status is BuyerOfferStatus.declined
    assert ended.ended_reason == "The item is no longer for sale"
