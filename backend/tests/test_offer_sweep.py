# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The offer sweep, and the payment sweep's handling of an offer's order.

The offer sweep ends steps whose time has passed and cancels an accepted
offer's order left unpaid past `PAY_HOURS`. The payment sweep never cancels
an offer's order, and a charge acceptance could not confirm is sent again
under the same request id rather than looked up or abandoned.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from app import buyer_offers, main, offer_sweep, payment_sweep, paypal
from app.buyer_offers import PAY_HOURS
from app.config import settings
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    Listing,
    ListingStatus,
    Payment,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SavedPaymentMethod,
    User,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.paypal import PayPalClient
from app.store_checkout import PAYPAL_ID_PLACEHOLDER
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_buyer_offer_accept import (
    OWNER_EMAIL,
    FakePayPal,
    _accept,
    _another_buyer,
    _default_method,
    _mails,
    _offer,
    _offerable,
    _payment,
    _status,
)

D = Decimal


class ReplayPayPal(FakePayPal):
    """`FakePayPal`, plus two answers that are not declines.

    `already`, a 422 saying the order was captured; `throttled`, a 429.
    """

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer `already` and `throttled` here; the rest as `FakePayPal` does."""
        if request.url.path == "/v1/oauth2/token":
            return super().handle(request)
        if self.mode == "already":
            self.charges.append(request)
            return httpx.Response(
                422,
                json={
                    "name": "UNPROCESSABLE_ENTITY",
                    "details": [{"issue": "ORDER_ALREADY_CAPTURED"}],
                },
            )
        if self.mode == "throttled":
            self.charges.append(request)
            return httpx.Response(429, json={"name": "RATE_LIMIT_REACHED"})
        return super().handle(request)


@pytest.fixture(autouse=True)
def _owner_is_mailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner has a mail address, so the owner's notices are queued."""
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[ReplayPayPal]:
    """Payments on, and PayPal faked at the transport."""
    fake = ReplayPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "paypal_client_secret", "secret")
    http = httpx.Client(transport=httpx.MockTransport(fake.handle))
    client = PayPalClient(settings, http)
    monkeypatch.setattr(paypal, "client", lambda: client)
    yield fake


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """A verified, complete buyer with a default saved card."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


@pytest.fixture
def listing(db: Session) -> Listing:
    """A listing at 100.00 taking offers, minimum 80.00, one unit."""
    return _offerable(db)


def _accepted(
    db: Session, buyer: User, owner: User, listing: Listing, pp: FakePayPal, mode: str
) -> BuyerOffer:
    """An offer of 70.00 the owner accepted, its charge answered as `mode` says."""
    pp.mode = mode
    offer = _offer(db, buyer, listing, "70.00", utcnow())
    offer_id = offer.id
    _accept(db, offer_id, owner)
    return db.get_one(BuyerOffer, offer_id)


def _age_acceptance(db: Session, offer_id: int, hours: float) -> None:
    """Move the offer's acceptance this many hours into the past, committed."""
    offer = db.get_one(BuyerOffer, offer_id)
    assert offer.ended_at is not None
    offer.ended_at = utcnow() - timedelta(hours=hours)
    db.commit()


def _age_payments(db: Session, order_id: int, minutes: int = 31) -> None:
    """Make the order's payments older than the checkout timeout, committed."""
    for payment in db.scalars(
        select(Payment).where(Payment.sales_order_id == order_id)
    ):
        payment.created_at = utcnow() - timedelta(minutes=minutes)
    db.commit()


# ---------------------------------------------------------------------------
# The offer sweep
# ---------------------------------------------------------------------------


def test_sweep_expires_step(db: Session, buyer: User, listing: Listing) -> None:
    offer = _offer(db, buyer, listing, "70.00", utcnow() - timedelta(hours=49))
    offer_id = offer.id
    fresh = _offer(db, _another(db), listing, "60.00", utcnow() - timedelta(hours=47))
    fresh_id = fresh.id
    db.commit()

    assert offer_sweep.sweep_once(db, now=utcnow()) == (1, 0)

    db.expire_all()
    ended = db.get_one(BuyerOffer, offer_id)
    assert ended.status is BuyerOfferStatus.expired
    assert ended.ended_at == ended.steps[-1].expires_at
    assert db.get_one(BuyerOffer, fresh_id).status is BuyerOfferStatus.open
    assert any("expired" in m.subject for m in _mails(db, buyer.email))
    assert any("expired" in m.subject for m in _mails(db, OWNER_EMAIL))
    # A second pass finds nothing more to do.
    assert offer_sweep.sweep_once(db, now=utcnow()) == (0, 0)


def _another(db: Session) -> User:
    """A second complete buyer with a default saved card."""
    return _another_buyer(db, "other@example.com")


def test_sweep_cancels_unpaid_after_48h_and_returns_stock(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    offer = _accepted(db, buyer, admin_user, listing, pp, "declined")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    assert db.get_one(Listing, listing.id).quantity_available == 0
    _age_acceptance(db, offer_id, PAY_HOURS + 1)
    buyer_before = len(_mails(db, buyer.email))
    owner_before = len(_mails(db, OWNER_EMAIL))

    assert offer_sweep.sweep_once(db, now=utcnow()) == (0, 1)

    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, order_id)) == "canceled"
    back = db.get_one(Listing, listing.id)
    assert back.quantity_available == 1
    assert back.status is ListingStatus.active
    assert back.accepts_offers is True
    buyer_mail = _mails(db, buyer.email)[buyer_before:]
    owner_mail = _mails(db, OWNER_EMAIL)[owner_before:]
    assert len(buyer_mail) == 1
    assert len(owner_mail) == 1
    assert "canceled" in buyer_mail[0].subject.lower()
    assert f"{PAY_HOURS} hours" in buyer_mail[0].body
    assert "canceled" in owner_mail[0].subject.lower()
    # Canceled once: the next pass leaves it.
    assert offer_sweep.sweep_once(db, now=utcnow()) == (0, 0)
    # On sale again, and taking offers: another buyer's is accepted at once.
    again = _offer(db, _another(db), listing, "85.00", utcnow())
    assert again.status is BuyerOfferStatus.accepted


def test_sweep_leaves_paid_and_within_48h(
    db: Session, buyer: User, admin_user: User, pp: ReplayPayPal
) -> None:
    paid = _accepted(db, buyer, admin_user, _offerable(db), pp, "completed")
    refused = _accepted(db, buyer, admin_user, _offerable(db), pp, "declined")
    _age_acceptance(db, paid.id, PAY_HOURS + 1)
    _age_acceptance(db, refused.id, PAY_HOURS - 1)

    assert offer_sweep.sweep_once(db, now=utcnow()) == (0, 0)

    db.expire_all()
    assert paid.sales_order_id is not None and refused.sales_order_id is not None
    assert _status(db, db.get_one(SalesOrder, paid.sales_order_id)) == "paid"
    assert _status(db, db.get_one(SalesOrder, refused.sales_order_id)) == "pending"


@pytest.mark.parametrize("mode", ["timeout", "pending"])
def test_sweep_leaves_a_charge_paypal_may_hold(
    db: Session,
    buyer: User,
    admin_user: User,
    listing: Listing,
    pp: ReplayPayPal,
    mode: str,
) -> None:
    """An unconfirmed charge, or a capture PayPal holds, is never canceled here."""
    offer = _accepted(db, buyer, admin_user, listing, pp, mode)
    assert offer.sales_order_id is not None
    _age_acceptance(db, offer.id, PAY_HOURS + 1)

    assert offer_sweep.sweep_once(db, now=utcnow()) == (0, 0)

    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, offer.sales_order_id)) == "pending"


def test_sweep_goes_on_past_a_failure(
    db: Session,
    buyer: User,
    listing: Listing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One offer that fails is logged; the next is still ended."""
    first = _offer(db, buyer, listing, "70.00", utcnow() - timedelta(hours=49))
    second = _offer(db, _another(db), listing, "60.00", utcnow() - timedelta(hours=49))
    first_id, second_id = first.id, second.id
    db.commit()
    real = buyer_offers.expire_if_due

    def failing(db: Session, offer: BuyerOffer, *, now: datetime) -> bool:
        """Fail for the first offer only."""
        if offer.id == first_id:
            raise RuntimeError("boom")
        return real(db, offer, now=now)

    monkeypatch.setattr(buyer_offers, "expire_if_due", failing)

    assert offer_sweep.sweep_once(db, now=utcnow()) == (1, 0)

    db.expire_all()
    assert db.get_one(BuyerOffer, first_id).status is BuyerOfferStatus.open
    assert db.get_one(BuyerOffer, second_id).status is BuyerOfferStatus.expired


def test_the_offer_sweeper_starts_and_stops_with_the_payment_sweeper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With payments on, the app's lifespan runs both sweepers and stops both."""
    started: list[str] = []

    async def idle(name: str) -> None:
        """Note the start, then wait to be cancelled."""
        started.append(name)
        await asyncio.Event().wait()

    async def offers(_provide: object) -> None:
        """The offer sweeper, idle."""
        await idle("offers")

    async def payments(_provide: object) -> None:
        """The payment sweeper, idle."""
        await idle("payments")

    monkeypatch.setattr(offer_sweep, "run_sweeper", offers)
    monkeypatch.setattr(payment_sweep, "run_sweeper", payments)
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "paypal_client_secret", "secret")
    monkeypatch.setattr(main.media_check, "check_at_startup", lambda _p: None)
    monkeypatch.setattr(main.default_kind_check, "check_at_startup", lambda _p: None)
    monkeypatch.setattr(main.shop_settings_check, "check_at_startup", lambda _p: None)

    async def run() -> None:
        """Enter and leave the lifespan once."""
        async with main._lifespan(main.app):
            await asyncio.sleep(0)
            await asyncio.sleep(0)

    with contextlib.suppress(asyncio.CancelledError):
        asyncio.run(run())

    assert sorted(started) == ["offers", "payments"]


# ---------------------------------------------------------------------------
# The payment sweep and an offer's order
# ---------------------------------------------------------------------------


class _Reader:
    """A PayPal that reads every order as never approved."""

    def __init__(self) -> None:
        """Nothing read yet."""
        self.read: list[str] = []

    def get_order(self, order_id: str) -> dict[str, Any]:
        """Every order is `CREATED`: the buyer never approved it."""
        self.read.append(order_id)
        return {"id": order_id, "status": "CREATED"}

    def capture_order(self, order_id: str, *, request_id: str) -> dict[str, Any]:
        """Never reached: nothing is approved."""
        raise AssertionError("no capture expected")

    def charge_saved_method(self, **_kwargs: object) -> dict[str, Any]:
        """Never reached: the payment carries PayPal's own id."""
        raise AssertionError("no charge expected")


def test_payment_sweep_voids_but_keeps_offer_order(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """A Pay-later checkout the buyer walked away from: voided, order kept."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "declined")
    order_id = offer.sales_order_id
    assert order_id is not None
    order = db.get_one(SalesOrder, order_id)
    later = Payment(
        sales_order_id=order_id,
        paypal_order_id="PP-LATER",
        amount=order.total_amount,
        status=PaymentStatus.created,
    )
    db.add(later)
    db.commit()
    later_id = later.id
    _age_payments(db, order_id)
    reader = _Reader()

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=reader)

    assert reader.read == ["PP-LATER"]
    assert result.canceled == 0
    db.expire_all()
    assert db.get_one(Payment, later_id).status is PaymentStatus.voided
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    assert db.get_one(Listing, listing.id).quantity_available == 0


def test_payment_sweep_recharges_an_unconfirmed_offer_charge(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """Never looked up: the charge is sent again under the same request id."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    first = pp.charges[0]
    assert _payment(db, order_id).paypal_order_id.startswith(PAYPAL_ID_PLACEHOLDER)
    _age_payments(db, order_id)
    pp.mode = "completed"

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    assert result.marked_paid == 1
    assert len(pp.charges) == 2
    again = pp.charges[1]
    assert (again.method, again.url.path) == ("POST", "/v2/checkout/orders")
    assert again.headers["paypal-request-id"] == f"offer-charge-{offer_id}-0"
    assert again.content == first.content
    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, order_id)) == "paid"
    payment = _payment(db, order_id)
    assert payment.status is PaymentStatus.captured
    assert payment.paypal_order_id == "PP-2"
    # Acceptance's "not confirmed" note goes with the capture.
    assert db.get_one(SalesOrder, order_id).attention is None
    assert any(
        "accepted and paid" in m.subject.lower() for m in _mails(db, buyer.email)
    )


@pytest.mark.parametrize(
    "mode", ["timeout", "unavailable", "already", "throttled", "forbidden"]
)
def test_payment_sweep_never_abandons_an_unconfirmed_offer_charge(
    db: Session,
    buyer: User,
    admin_user: User,
    listing: Listing,
    pp: ReplayPayPal,
    mode: str,
) -> None:
    """An answer still unclear leaves all as it is.

    `already`, a 429 and a 403 included: none of them is a decline.
    """
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    _age_payments(db, order_id)
    mails = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))
    pp.mode = mode

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    assert result == payment_sweep.SweepResult(canceled=0, marked_paid=0)
    assert [r.url.path for r in pp.charges] == ["/v2/checkout/orders"] * 2
    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    payment = _payment(db, order_id)
    assert payment.status is PaymentStatus.created
    assert payment.paypal_order_id.startswith(PAYPAL_ID_PLACEHOLDER)
    assert db.get_one(BuyerOffer, offer_id).charge_attempts == 0
    assert (len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))) == mails


def test_payment_sweep_records_a_refused_replay_as_refused(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """A replay PayPal refuses is a refused charge: order kept, buyer told."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    _age_payments(db, order_id)
    pp.mode = "declined"

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    assert result.canceled == 0
    db.expire_all()
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"
    assert _payment(db, order_id).status is PaymentStatus.denied
    assert db.get_one(BuyerOffer, offer_id).charge_attempts == 1
    assert "payment needed" in _mails(db, buyer.email)[-1].subject


def test_recharge_uses_the_method_acceptance_charged(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """The default moved to another card since: the replay names the first."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    order_id = offer.sales_order_id
    assert order_id is not None
    customer = customer_for_user(db, buyer)
    for method in db.scalars(select(SavedPaymentMethod)):
        method.is_default = False
    db.flush()
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id="TOK-NEW",
            kind=PaymentMethodKind.card,
            display_hint="Mastercard ending 5555",
            is_default=True,
        )
    )
    db.commit()
    _age_payments(db, order_id)
    pp.mode = "completed"

    payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    bodies = pp.bodies()
    assert bodies[1]["payment_source"] == bodies[0]["payment_source"]
    assert bodies[1]["payment_source"]["card"]["vault_id"] == f"TOK-{customer.id}"


def test_recharge_sends_the_stored_token_after_the_method_is_removed(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """The token is on the payment: removing the saved method changes nothing."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    order_id = offer.sales_order_id
    assert order_id is not None
    for method in db.scalars(select(SavedPaymentMethod)):
        db.delete(method)
    db.commit()
    _age_payments(db, order_id)
    pp.mode = "completed"

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    assert result.marked_paid == 1
    bodies = pp.bodies()
    assert bodies[1]["payment_source"] == bodies[0]["payment_source"]


def test_recharge_with_no_token_is_left_for_the_owner(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """A payment naming no token: nothing is sent, nothing is changed."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    order_id = offer.sales_order_id
    assert order_id is not None
    _payment(db, order_id).paypal_token_id = None
    db.commit()
    _age_payments(db, order_id)

    result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    assert result == payment_sweep.SweepResult(canceled=0, marked_paid=0)
    assert len(pp.charges) == 1
    db.expire_all()
    assert _payment(db, order_id).status is PaymentStatus.created
    assert _status(db, db.get_one(SalesOrder, order_id)) == "pending"


def test_a_capture_clears_only_the_unconfirmed_note(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """A note beside the unconfirmed one is the owner's: the capture keeps it."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    order_id = offer.sales_order_id
    assert order_id is not None
    order = db.get_one(SalesOrder, order_id)
    noted = f"{order.attention}; Buyer asked to ship Friday"
    order.attention = noted
    db.commit()
    _age_payments(db, order_id)
    pp.mode = "completed"

    payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    db.expire_all()
    order = db.get_one(SalesOrder, order_id)
    assert _status(db, order) == "paid"
    assert order.attention == noted


def test_payment_sweep_stops_resending_after_resend_hours(
    db: Session,
    buyer: User,
    admin_user: User,
    listing: Listing,
    pp: ReplayPayPal,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Past `RESEND_HOURS` nothing is sent and nothing changes: the owner settles it.

    Said in the log once, not on every pass.
    """
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    _age_payments(db, order_id, minutes=buyer_offers.RESEND_HOURS * 60 + 1)
    attention = db.get_one(SalesOrder, order_id).attention
    assert attention is not None and "check PayPal" in attention
    mails = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))
    pp.mode = "completed"

    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            result = payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())
            assert result == payment_sweep.SweepResult(canceled=0, marked_paid=0)

    assert len(pp.charges) == 1
    db.expire_all()
    payment = _payment(db, order_id)
    assert payment.status is PaymentStatus.created
    assert payment.paypal_order_id.startswith(PAYPAL_ID_PLACEHOLDER)
    order = db.get_one(SalesOrder, order_id)
    assert _status(db, order) == "pending"
    assert order.attention == attention
    assert db.get_one(BuyerOffer, offer_id).charge_attempts == 0
    assert (len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))) == mails
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert len([m for m in said if f"order {order_id} " in m]) == 1


def test_a_refusal_after_the_time_to_pay_cancels_with_one_mail_each(
    db: Session, buyer: User, admin_user: User, listing: Listing, pp: ReplayPayPal
) -> None:
    """A replay refused once `pay_by` has passed: canceled, never "pay within"."""
    offer = _accepted(db, buyer, admin_user, listing, pp, "timeout")
    offer_id, order_id = offer.id, offer.sales_order_id
    assert order_id is not None
    _age_payments(db, order_id)
    _age_acceptance(db, offer_id, PAY_HOURS + 1)
    before = len(_mails(db, buyer.email)), len(_mails(db, OWNER_EMAIL))
    pp.mode = "declined"

    payment_sweep.sweep_once(db, now=utcnow(), paypal=paypal.client())

    db.expire_all()
    assert _payment(db, order_id).status is PaymentStatus.denied
    assert _status(db, db.get_one(SalesOrder, order_id)) == "canceled"
    assert db.get_one(Listing, listing.id).quantity_available == 1
    buyer_mail = _mails(db, buyer.email)[before[0] :]
    owner_mail = _mails(db, OWNER_EMAIL)[before[1] :]
    assert len(buyer_mail) == 1
    assert len(owner_mail) == 1
    assert "canceled" in buyer_mail[0].subject.lower()
    assert "refused" in buyer_mail[0].body
    assert "has been canceled" in buyer_mail[0].body
    assert "payment needed" not in buyer_mail[0].subject.lower()
    assert "Pay order" not in buyer_mail[0].body
