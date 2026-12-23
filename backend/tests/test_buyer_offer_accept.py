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
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from app import buyer_offers, offering_writes, paypal, paypal_events
from app.account_state import add_shipping_address
from app.buyer_offers import NO_LONGER_FOR_SALE, OfferRefused
from app.config import settings
from app.mail import shop_link
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    Customer,
    InventoryItem,
    Listing,
    ListingFormat,
    ListingStatus,
    OutboundMail,
    Payment,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderStatus,
    SalesVenue,
    SavedPaymentMethod,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.order_writes import (
    Line,
    change_status,
    customer_for_user,
    place_order,
    revise_order,
)
from app.paypal import PayPalClient
from app.schemas import OrderLineIn, ShipToIn
from app.security import hash_password
from app.store_checkout import (
    CAPTURE_PENDING,
    LATE_CAPTURE_ATTENTION,
    PENDING_CAPTURE_ATTENTION,
    place_checkout_order,
)
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import build_listing, item_of
from tests.test_concurrency import RACE_TITLE, _seed

OWNER_EMAIL = "owner@example.com"
D = Decimal


@dataclass
class FakePayPal:
    """PayPal's side of the wire: records each charge, answers as scripted.

    `mode` is `completed`, `declined` (HTTP 422, `INSTRUMENT_DECLINED`),
    `forbidden` (HTTP 403 naming no issue: the shop's own setup), `denied`
    (an order whose capture was DECLINED), `pending` (a PENDING capture),
    `unavailable` (HTTP 503) or `timeout`. `during_charge` runs as the
    charge arrives, before PayPal answers.
    """

    mode: str = "completed"
    charges: list[httpx.Request] = field(default_factory=list)
    during_charge: Callable[[], None] | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer the token fetch, and each charge as `mode` says."""
        if request.url.path == "/v1/oauth2/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        self.charges.append(request)
        if self.during_charge is not None:
            self.during_charge()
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
        if self.mode == "forbidden":
            return httpx.Response(403, json={"name": "NOT_AUTHORIZED"})
        if self.mode == "unavailable":
            return httpx.Response(503, json={"name": "SERVICE_UNAVAILABLE"})
        value = json.loads(request.content)["purchase_units"][0]["amount"]["value"]
        capture = {
            "id": f"CAP-{len(self.charges)}",
            "status": {"denied": "DECLINED", "pending": "PENDING"}.get(
                self.mode, "COMPLETED"
            ),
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
    placed = db.scalars(
        select(SalesOrderChange).where(
            SalesOrderChange.sales_order_id == order.id,
            SalesOrderChange.change == SalesOrderChangeKind.offer,
        )
    ).one()
    assert placed.to_value == (
        f"Placed from offer {offer_id} at 70.00, accepted by Test Admin"
    )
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


def test_accept_keeps_the_insurance_the_step_was_quoted(
    db: Session,
    buyer: User,
    owner: User,
    listing: Listing,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "shop_shipping_flat", D("5.00"))
    monkeypatch.setattr(settings, "shop_usps_insurance", True)
    listing.price, listing.minimum_offer = D("300.00"), D("280.00")
    db.commit()
    offer = _offer(db, buyer, listing, "250.00", utcnow())
    offer_id = offer.id
    assert offer.steps[-1].insurance == D("4.55")
    # Turned off after the step: what was agreed still stands.
    monkeypatch.setattr(settings, "shop_usps_insurance", False)

    _accept(db, offer_id, owner)

    order = db.get_one(SalesOrder, db.get_one(BuyerOffer, offer_id).sales_order_id)
    assert order.insurance_amount == D("4.55")
    assert order.shipping_amount == D("9.55")
    assert order.total_amount == D("259.55")
    assert pp.bodies()[0]["purchase_units"][0]["amount"]["value"] == "259.55"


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
    assert "Charge refused: Visa ending 4242 (INSTRUMENT_DECLINED)" in _history(
        db, order.id
    )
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
    payment = _payment(db, order.id)
    assert payment.status is PaymentStatus.created
    # The token charged is kept, for the sweep to send the charge again.
    assert payment.paypal_token_id == f"TOK-{offer.customer_id}"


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
    offer_id = offer.id
    mails = len(_mails(db, buyer.email)) + len(_mails(db, OWNER_EMAIL))
    monkeypatch.setattr(settings, "paypal_client_id", None)

    with pytest.raises(OfferRefused) as refused:
        _accept(db, offer_id, owner)

    assert (refused.value.status, refused.value.detail) == (
        503,
        "Payments are not set up",
    )
    assert db.scalar(select(SalesOrder.id)) is None
    assert db.scalar(select(Payment.id)) is None
    assert pp.charges == []
    still = db.get_one(BuyerOffer, offer_id)
    assert still.status is BuyerOfferStatus.open
    assert still.sales_order_id is None
    assert len(_mails(db, buyer.email)) + len(_mails(db, OWNER_EMAIL)) == mails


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


def test_pausing_listing_declines_open_offers(
    db: Session, buyer: User, listing: Listing, ebay_venue: SalesVenue
) -> None:
    """Offering the item elsewhere pauses the store listing, ending its offers."""
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    offering_writes.offer(
        db,
        item=item_of(listing),
        venue=ebay_venue,
        listing_format=ListingFormat.fixed_price,
        price=D("120.00"),
        title="1881-S Morgan Dollar",
        description="",
        external_id="123456",
    )

    assert db.get_one(Listing, listing.id).status is ListingStatus.paused
    ended = db.get_one(BuyerOffer, offer_id)
    assert ended.status is BuyerOfferStatus.declined
    assert ended.ended_reason == NO_LONGER_FOR_SALE


def test_revision_taking_last_unit_declines_open_offers(
    db: Session, buyer: User, owner: User
) -> None:
    """Raising an order's quantity to the last unit ends the listing's offers."""
    listing = _offerable(db, quantity_available=2)
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    shopper = _another_buyer(db, "shopper@example.com")
    order = place_order(
        db, customer_for_user(db, shopper), [Line(listing.id, 1)], owner
    )
    assert db.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open

    revise_order(
        db,
        order,
        customer=order.customer,
        lines=[Line(listing.id, 2)],
        notes=None,
        version=order.version,
        by=owner,
    )

    assert db.get_one(Listing, listing.id).quantity_available == 0
    ended = db.get_one(BuyerOffer, offer_id)
    assert ended.status is BuyerOfferStatus.declined
    assert ended.ended_reason == NO_LONGER_FOR_SALE


def test_declined_capture_names_paypal_s_status(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """A capture PayPal declined says so in the order's history."""
    pp.mode = "denied"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    _accept(db, offer_id, owner)

    order_id = db.get_one(BuyerOffer, offer_id).sales_order_id
    assert order_id is not None
    assert "Charge refused: Visa ending 4242 (DECLINED)" in _history(db, order_id)


def test_setup_fault_is_unconfirmed_not_refused(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """A 403 naming no decline (the shop's PayPal setup) is not a refusal.

    It says nothing about the buyer's money: the order is flagged and both
    sides told the charge awaits PayPal, as for a timeout; no attempt counts.
    """
    pp.mode = "forbidden"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    before = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.charge_attempts == 0
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert order.attention == f"Charge for offer {offer_id} not confirmed: check PayPal"
    assert _payment(db, order.id).status is PaymentStatus.created
    assert not any(line.startswith("Charge refused") for line in _history(db, order.id))
    buyer_mails, owner_mails = _mails(db, buyer.email), _mails(db, OWNER_EMAIL)
    assert len(buyer_mails) == before[0] + 1
    assert "PayPal has not yet confirmed" in buyer_mails[-1].body
    assert len(owner_mails) == before[1] + 1


def test_paypal_unavailable_flags_attention(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """A 5xx from PayPal leaves the charge unconfirmed, not refused."""
    pp.mode = "unavailable"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.charge_attempts == 0
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert order.attention == f"Charge for offer {offer_id} not confirmed: check PayPal"
    assert _payment(db, order.id).status is PaymentStatus.created


def test_pending_capture_is_noted_and_both_are_told(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """A capture PayPal holds as PENDING: order pending, flagged, both mailed."""
    pp.mode = "pending"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    before = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))

    _accept(db, offer_id, owner)

    offer = db.get_one(BuyerOffer, offer_id)
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "pending"
    assert order.attention == PENDING_CAPTURE_ATTENTION
    payment = _payment(db, order.id)
    assert payment.status is PaymentStatus.created
    assert payment.paypal_order_id == "PP-1"
    assert payment.capture_pending_at is not None
    assert CAPTURE_PENDING in _history(db, order.id)
    buyer_mails, owner_mails = _mails(db, buyer.email), _mails(db, OWNER_EMAIL)
    assert len(buyer_mails) == before[0] + 1
    assert "PayPal has not yet confirmed" in buyer_mails[-1].body
    assert len(owner_mails) == before[1] + 1


def test_a_paid_acceptance_mails_each_side_once(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """The offer's own "accepted and paid" mail, and no checkout receipt beside it."""
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    all_before = db.scalar(select(func.count()).select_from(OutboundMail)) or 0
    before = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))

    _accept(db, offer_id, owner)

    paid = "offer accepted and paid"
    buyer_mails = _mails(db, buyer.email)[before[0] :]
    owner_mails = _mails(db, OWNER_EMAIL)[before[1] :]
    assert [m.subject.lower().startswith(paid) for m in buyer_mails] == [True]
    assert [m.subject.lower().startswith(paid) for m in owner_mails] == [True]
    assert db.scalar(select(func.count()).select_from(OutboundMail)) == all_before + 2


def _denied_event(paypal_order_id: str, capture_id: str) -> dict[str, Any]:
    """PayPal's `PAYMENT.CAPTURE.DENIED` for a capture of one of its orders."""
    return {
        "id": f"WH-DENIED-{capture_id}",
        "event_type": "PAYMENT.CAPTURE.DENIED",
        "resource": {
            "id": capture_id,
            "status": "DECLINED",
            "supplementary_data": {"related_ids": {"order_id": paypal_order_id}},
        },
    }


def test_a_denied_pending_capture_is_a_refused_charge(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """PayPal denies the capture it held: the buyer is told to pay, as at acceptance."""
    pp.mode = "pending"
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    _accept(db, offer_id, owner)
    order_id = db.get_one(BuyerOffer, offer_id).sales_order_id
    assert order_id is not None
    before = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))

    assert paypal_events.receive(db, _denied_event("PP-1", "CAP-1")) is True

    db.expire_all()
    assert _payment(db, order_id).status is PaymentStatus.denied
    assert db.get_one(BuyerOffer, offer_id).charge_attempts == 1
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    buyer_mails = _mails(db, buyer.email)[before[0] :]
    assert len(buyer_mails) == 1
    assert "payment needed" in buyer_mails[0].subject
    assert f"within {buyer_offers.PAY_HOURS} hours" in buyer_mails[0].body
    assert shop_link("/orders") in buyer_mails[0].body
    # The owner hears of it once, from the denial itself.
    assert len(_mails(db, OWNER_EMAIL)) == before[1] + 1
    # Pay now is the buyer's again.
    assert order_id in buyer_offers.pay_by_order(db, [order_id])


def test_order_canceled_during_the_charge_keeps_paypal_s_id(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """Money taken for an order canceled meanwhile is recorded under PayPal's id.

    The order is canceled while PayPal is charging; the capture is then a
    late one (`record_capture` flags the order for a refund and refuses,
    409), and the payment still carries the PayPal order id, so PayPal's
    notifications and the owner can find it.
    """
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id

    def cancel() -> None:
        """The owner cancels the new order while PayPal is charging it."""
        order_id = db.get_one(BuyerOffer, offer_id).sales_order_id
        assert order_id is not None
        change_status(db, order_id, "canceled", owner)
        db.commit()

    pp.during_charge = cancel

    with pytest.raises(OfferRefused) as refused:
        _accept(db, offer_id, owner)

    assert refused.value.status == 409
    order = db.get_one(SalesOrder, db.get_one(BuyerOffer, offer_id).sales_order_id)
    assert _status(db, order) == "canceled"
    assert order.attention == LATE_CAPTURE_ATTENTION
    payment = _payment(db, order.id)
    assert payment.status is PaymentStatus.captured
    assert payment.paypal_order_id == "PP-1"
    assert payment.capture_id == "CAP-1"


def test_buyer_counter_at_minimum_is_charged(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal
) -> None:
    """A buyer's counter at or above the minimum is accepted and charged at once."""
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    offer_id = offer.id
    buyer_offers.counter(db, offer_id, D("95.00"), by_owner=True, user=owner, now=now)

    buyer_offers.counter(db, offer_id, D("85.00"), by_owner=False, user=buyer, now=now)

    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.status is BuyerOfferStatus.accepted
    order = db.get_one(SalesOrder, offer.sales_order_id)
    assert _status(db, order) == "paid"
    assert order.subtotal_amount == D("85.00")
    assert pp.bodies()[0]["purchase_units"][0]["amount"]["value"] == "85.00"
    assert (
        f"Placed from offer {offer_id} at 85.00, accepted at the minimum offer"
        in _history(db, order.id)
    )


# ---------------------------------------------------------------------------
# A checkout and an acceptance of the last unit at once
# ---------------------------------------------------------------------------


@pytest.fixture
def committed(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Real, committing sessions; removes every row the race creates."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    with factory() as cleanup:
        for table in (
            "buyer_offer_step",
            "buyer_offer",
            "payment",
            "sales_order_item_share",
            "sales_order_change",
            "sales_order_item",
            "sales_order",
            "outbound_mail",
            "saved_payment_method",
            "address",
            "customer",
            "listing",
        ):
            cleanup.execute(text(f"DELETE FROM {table}"))
        cleanup.query(InventoryItem).filter(
            InventoryItem.source_title == RACE_TITLE
        ).delete(synchronize_session=False)
        cleanup.query(User).filter(User.email.like("race%@example.com")).delete(
            synchronize_session=False
        )
        cleanup.commit()


def _wait_for_a_lock_wait(factory: sessionmaker[Session]) -> None:
    """Return once some session is waiting on a row lock; fail after 10 s."""
    deadline = time.monotonic() + 10
    with factory() as watcher:
        while time.monotonic() < deadline:
            waiting = watcher.scalar(
                text("SELECT count(*) FROM pg_locks WHERE NOT granted")
            )
            watcher.rollback()
            if waiting:
                return
            time.sleep(0.05)
    pytest.fail("the checkout never waited on a lock")


def test_checkout_and_accept_of_the_last_unit_do_not_deadlock(
    committed: sessionmaker[Session],
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner accepts while a shopper checks out the last unit: no deadlock.

    The acceptance is held, mid-way, under its locks while the checkout
    starts; the checkout must wait on the listing and then be refused the
    sold unit. Were acceptance to lock the offer before the listing, the
    checkout would hold the listing and wait on the offer (to decline it)
    while the acceptance waited on the listing: PostgreSQL would abort one.
    """
    listing_id, (buyer_id, shopper_id) = _seed(committed, stock=1, buyers=2)
    with committed() as seed:
        listing = seed.get_one(Listing, listing_id)
        listing.accepts_offers = True
        manager = User(
            email="race-owner@example.com",
            full_name="Race Owner",
            hashed_password=hash_password("x" * 12),
            role=UserRole.manager,
        )
        seed.add(manager)
        buyer = seed.get_one(User, buyer_id)
        _default_method(seed, customer_for_user(seed, buyer))
        offer = _offer(seed, buyer, listing, "70.00", utcnow())
        seed.commit()
        offer_id, owner_id = offer.id, manager.id

    holding, go = threading.Event(), threading.Event()

    def held_acceptance(
        db: Session, offer: BuyerOffer, by: User | None, now: datetime
    ) -> None:
        """Wait, holding every lock acceptance has taken, then accept."""
        holding.set()
        go.wait(10)
        buyer_offers.complete_acceptance(db, offer, by, now)

    monkeypatch.setattr(buyer_offers, "accept_hook", held_acceptance)

    def owner_accepts() -> str:
        """The owner's accept in its own session; how it ended."""
        with committed() as session:
            try:
                buyer_offers.accept(
                    session,
                    offer_id,
                    by_owner=True,
                    user=session.get_one(User, owner_id),
                    now=utcnow(),
                )
            except OfferRefused as refused:
                session.rollback()
                return f"{refused.status} {refused.detail}"
            return "accepted"

    def shopper_checks_out() -> str:
        """The shopper's checkout of the last unit; how it ended."""
        with committed() as session:
            try:
                place_checkout_order(
                    session,
                    session.get_one(User, shopper_id),
                    [OrderLineIn(listing_id=listing_id, quantity=1)],
                    None,
                )
            except HTTPException as refused:
                return f"{refused.status_code} {refused.detail}"
            session.commit()
            return "bought"

    with ThreadPoolExecutor(max_workers=2) as pool:
        accepting = pool.submit(owner_accepts)
        assert holding.wait(10)
        buying = pool.submit(shopper_checks_out)
        _wait_for_a_lock_wait(committed)
        go.set()
        accepted, bought = accepting.result(timeout=30), buying.result(timeout=30)

    assert accepted == "accepted"
    assert bought.startswith("409 "), bought
    with committed() as check:
        assert check.get_one(Listing, listing_id).quantity_available == 0
        assert check.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.accepted
