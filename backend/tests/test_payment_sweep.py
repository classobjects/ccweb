# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The abandoned-checkout sweep: reconcile with PayPal, then cancel or record."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from app import payment_sweep, paypal
from app.config import settings
from app.models import (
    Listing,
    Payment,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderStatus,
    User,
    utcnow,
)
from app.order_totals import Totals
from app.payment_sweep import SweepResult, sweep_once
from app.paypal import PayPalError
from app.store_checkout import PENDING_CAPTURE_ATTENTION, _capture_of, capture_status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_checkout_payments import FakePayPal, _checkout


class SweepPayPal(FakePayPal):
    """Adds `get_order`, answered per PayPal order id as scripted."""

    def __init__(self) -> None:
        """Nothing scripted: every order reads as `CREATED`."""
        super().__init__()
        self.read: list[str] = []
        self.answers: dict[str, dict[str, Any] | Exception] = {}

    def get_order(self, order_id: str) -> dict[str, Any]:
        """Answer the scripted order, or raise the scripted error."""
        self.read.append(order_id)
        answer = self.answers.get(order_id, {"id": order_id, "status": "CREATED"})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def charge_saved_method(
        self,
        *,
        request_id: str,
        total: Totals,
        reference: str,
        kind: str,
        vault_id: str,
    ) -> dict[str, Any]:
        """Never reached: no checkout here is an offer's charge."""
        raise AssertionError("no saved-method charge expected")


def _completed(order_id: str) -> dict[str, Any]:
    """A PayPal order whose one capture completed."""
    return {
        "id": order_id,
        "status": "COMPLETED",
        "payment_source": {"paypal": {"email_address": "buyer@example.com"}},
        "purchase_units": [
            {"payments": {"captures": [{"id": "CAP-X", "status": "COMPLETED"}]}}
        ],
    }


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[SweepPayPal]:
    """Payments on, and PayPal faked."""
    fake = SweepPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def _order_status(db: Session, order_id: int) -> str:
    """The order's status code, read fresh."""
    db.expire_all()
    order = db.get_one(SalesOrder, order_id)
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def _checkout_aged(
    client: TestClient,
    db: Session,
    headers: dict[str, str],
    listing: Listing,
    minutes: int,
) -> tuple[int, Payment]:
    """Check out one listing, then age its payment by this many minutes."""
    response = _checkout(client, headers, listing)
    assert response.status_code == 200, response.text
    order_id = response.json()["order_id"]
    payment = db.scalars(
        select(Payment).where(Payment.sales_order_id == order_id)
    ).one()
    payment.created_at = utcnow() - timedelta(minutes=minutes)
    db.commit()
    return order_id, payment


def test_an_abandoned_checkout_is_canceled_after_the_timeout(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=1, marked_paid=0)
    assert _order_status(db, order_id) == "canceled"
    db.refresh(payment)
    assert payment.status == PaymentStatus.voided
    lines = db.scalars(
        select(SalesOrderChange.to_value).where(
            SalesOrderChange.sales_order_id == order_id,
            SalesOrderChange.change == SalesOrderChangeKind.payment,
        )
    ).all()
    assert "Checkout abandoned" in lines


def test_a_young_checkout_is_left_alone(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 29)
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=0)
    assert pp.read == []
    assert _order_status(db, order_id) == "pending"
    db.refresh(payment)
    assert payment.status == PaymentStatus.created


def test_a_paypal_404_cancels_the_order(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = PayPalError(
        "gone", status=404, issue="RESOURCE_NOT_FOUND"
    )
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result.canceled == 1
    assert _order_status(db, order_id) == "canceled"


def test_a_paypal_outage_leaves_the_checkout_for_the_next_pass(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = PayPalError("down", status=503)
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=0)
    assert _order_status(db, order_id) == "pending"
    db.refresh(payment)
    assert payment.status == PaymentStatus.created


def test_the_sweep_marks_paid_what_paypal_captured(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = _completed(payment.paypal_order_id)
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=1)
    assert _order_status(db, order_id) == "paid"
    db.refresh(payment)
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-X"


def test_an_approved_order_is_captured_by_the_sweep(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = {
        "id": payment.paypal_order_id,
        "status": "APPROVED",
    }
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=1)
    assert pp.captured == [(payment.paypal_order_id, f"capture-{payment.id}-0")]
    assert _order_status(db, order_id) == "paid"


def test_a_capture_after_a_cancel_is_flagged_not_dropped(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = {
        "id": payment.paypal_order_id,
        "status": "APPROVED",
    }

    def cancel_meanwhile() -> None:
        """The buyer abandons while PayPal is taking the money."""
        from app.order_writes import change_status

        change_status(db, order_id, "canceled", None, from_paypal=True)
        db.commit()

    pp.during_capture = cancel_meanwhile
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=0, flagged=1)
    db.refresh(payment)
    assert payment.status == PaymentStatus.captured
    assert _order_status(db, order_id) == "canceled"


def test_a_declined_sweep_capture_cancels_the_order(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = {
        "id": payment.paypal_order_id,
        "status": "APPROVED",
    }
    pp.capture_error = PayPalError("declined", status=422, issue="INSTRUMENT_DECLINED")
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=1, marked_paid=0)
    assert _order_status(db, order_id) == "canceled"
    db.refresh(payment)
    assert payment.status == PaymentStatus.denied
    assert payment.capture_attempts == 1
    lines = db.scalars(
        select(SalesOrderChange.to_value).where(
            SalesOrderChange.sales_order_id == order_id,
            SalesOrderChange.change == SalesOrderChangeKind.payment,
        )
    ).all()
    assert "Declined at the sweep: checkout abandoned" in lines
    # Closed: the next pass finds nothing to retry.
    pp.captured.clear()
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 0)
    assert pp.captured == []


def _assert_denied_and_closed(
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    order_id: int,
    payment: Payment,
    before: int,
) -> None:
    """Denied, canceled, stock back, and a further pass captures nothing."""
    assert _order_status(db, order_id) == "canceled"
    db.refresh(payment)
    db.refresh(listing)
    assert payment.status == PaymentStatus.denied
    assert listing.quantity_available == before
    pp.captured.clear()
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 0)
    assert pp.captured == []


@pytest.mark.parametrize("declined", ["DECLINED", "FAILED"])
def test_a_capture_returned_declined_cancels_the_order(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    declined: str,
) -> None:
    before = listing.quantity_available
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = {
        "id": payment.paypal_order_id,
        "status": "APPROVED",
    }
    pp.capture_status = declined
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=1, marked_paid=0)
    _assert_denied_and_closed(db, pp, listing, order_id, payment, before)


@pytest.mark.parametrize("declined", ["DECLINED", "FAILED"])
def test_a_completed_order_with_a_failed_capture_cancels_the_order(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    declined: str,
) -> None:
    before = listing.quantity_available
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"][0]["status"] = declined
    pp.answers[payment.paypal_order_id] = found
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=1, marked_paid=0)
    _assert_denied_and_closed(db, pp, listing, order_id, payment, before)


def _two_captures(order_id: str) -> dict[str, Any]:
    """A PayPal order whose first capture was declined and second completed."""
    found = _completed(order_id)
    found["purchase_units"][0]["payments"]["captures"] = [
        {"id": "CAP-DECLINED", "status": "DECLINED"},
        {"id": "CAP-GOOD", "status": "COMPLETED"},
    ]
    return found


def test_capture_status_prefers_a_completed_capture() -> None:
    found = _two_captures("PP-1")
    assert capture_status(found) == "COMPLETED"
    assert _capture_of(found)["id"] == "CAP-GOOD"
    found["purchase_units"][0]["payments"]["captures"].reverse()
    assert capture_status(found) == "COMPLETED"
    only_bad = {
        "purchase_units": [
            {
                "payments": {
                    "captures": [
                        {"id": "A", "status": "FAILED"},
                        {"id": "B", "status": "DECLINED"},
                    ]
                }
            }
        ]
    }
    assert capture_status(only_bad) == "DECLINED"
    assert capture_status({"purchase_units": [{}]}) is None
    assert capture_status({}) is None


def test_the_sweep_records_money_when_a_later_capture_completed(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    pp.answers[payment.paypal_order_id] = _two_captures(payment.paypal_order_id)
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result == SweepResult(canceled=0, marked_paid=1)
    assert _order_status(db, order_id) == "paid"
    db.refresh(payment)
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-GOOD"


def _payment_lines(db: Session, order_id: int) -> list[str | None]:
    """The order's `payment` history texts, oldest first."""
    return list(
        db.scalars(
            select(SalesOrderChange.to_value)
            .where(
                SalesOrderChange.sales_order_id == order_id,
                SalesOrderChange.change == SalesOrderChangeKind.payment,
            )
            .order_by(SalesOrderChange.id)
        ).all()
    )


def test_a_pending_capture_is_noted_once_and_left_open(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"] = [{"status": "PENDING"}]
    pp.answers[payment.paypal_order_id] = found
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 0)
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 0)
    assert _order_status(db, order_id) == "pending"
    assert _payment_lines(db, order_id) == ["Capture pending at PayPal"]
    db.refresh(payment)
    assert payment.status == PaymentStatus.created
    assert payment.capture_pending_at is not None
    assert db.get_one(SalesOrder, order_id).attention == PENDING_CAPTURE_ATTENTION
    # Then PayPal clears it: recorded, and the note goes.
    pp.answers[payment.paypal_order_id] = _completed(payment.paypal_order_id)
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 1)
    assert _order_status(db, order_id) == "paid"
    assert db.get_one(SalesOrder, order_id).attention is None


def test_a_pending_capture_is_not_canceled_on_a_paypal_404(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"] = [{"status": "PENDING"}]
    pp.answers[payment.paypal_order_id] = found
    sweep_once(db, now=utcnow(), paypal=pp)
    pp.answers[payment.paypal_order_id] = PayPalError(
        "gone", status=404, issue="RESOURCE_NOT_FOUND"
    )
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 0)
    assert _order_status(db, order_id) == "pending"
    db.refresh(payment)
    assert payment.status == PaymentStatus.created
    assert db.get_one(SalesOrder, order_id).attention == PENDING_CAPTURE_ATTENTION


def test_a_pending_capture_that_fails_clears_the_note(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"] = [{"status": "PENDING"}]
    pp.answers[payment.paypal_order_id] = found
    sweep_once(db, now=utcnow(), paypal=pp)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"][0]["status"] = "DECLINED"
    pp.answers[payment.paypal_order_id] = found
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(1, 0)
    assert _order_status(db, order_id) == "canceled"
    assert db.get_one(SalesOrder, order_id).attention is None


@pytest.mark.parametrize("refunded", ["REFUNDED", "PARTIALLY_REFUNDED"])
def test_a_capture_already_refunded_is_money_taken(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    refunded: str,
) -> None:
    order_id, payment = _checkout_aged(client, db, customer_headers, listing, 31)
    found = _completed(payment.paypal_order_id)
    found["purchase_units"][0]["payments"]["captures"][0]["status"] = refunded
    pp.answers[payment.paypal_order_id] = found
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(0, 1)
    db.refresh(payment)
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-X"
    assert _order_status(db, order_id) == "paid"
    # No longer polled.
    pp.read.clear()
    sweep_once(db, now=utcnow(), paypal=pp)
    assert pp.read == []


def test_the_sweep_voids_in_the_same_commit_as_the_cancel(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    from app.order_writes import change_status

    order_id, _payment = _checkout_aged(client, db, customer_headers, listing, 31)
    seen: list[PaymentStatus] = []

    def watching(
        session: Session,
        order_id: int,
        new_status: str,
        by: User | None,
        *,
        from_paypal: bool = False,
    ) -> SalesOrder:
        # `change_status` commits: the void and its note must be in it.
        seen.extend(p.status for p in session.dirty if isinstance(p, Payment))
        seen.extend(
            PaymentStatus.voided
            for c in session.new
            if isinstance(c, SalesOrderChange) and c.to_value == "Checkout abandoned"
        )
        return change_status(session, order_id, new_status, by, from_paypal=from_paypal)

    monkeypatch.setattr(payment_sweep, "change_status", watching)
    assert sweep_once(db, now=utcnow(), paypal=pp) == SweepResult(1, 0)
    assert seen == [PaymentStatus.voided, PaymentStatus.voided]
    assert _order_status(db, order_id) == "canceled"


def test_one_failure_does_not_stop_the_sweep(
    client: TestClient,
    db: Session,
    pp: SweepPayPal,
    make_listing: Callable[..., Listing],
    customer_headers: dict[str, str],
) -> None:
    _first_id, first = _checkout_aged(client, db, customer_headers, make_listing(), 40)
    second_id, _second = _checkout_aged(
        client, db, customer_headers, make_listing(), 35
    )
    pp.answers[first.paypal_order_id] = RuntimeError("boom")
    result = sweep_once(db, now=utcnow(), paypal=pp)
    assert result.canceled == 1
    assert _order_status(db, second_id) == "canceled"
    db.refresh(first)
    assert first.status == PaymentStatus.created


def test_the_sweeper_survives_a_failed_pass(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def failing(*_args: object, **_kwargs: object) -> SweepResult:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database down")
        raise asyncio.CancelledError

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(payment_sweep, "sweep_once", failing)
    monkeypatch.setattr(payment_sweep.asyncio, "sleep", no_wait)
    monkeypatch.setattr(paypal, "client", lambda: object())
    with contextlib.suppress(asyncio.CancelledError):
        asyncio.run(payment_sweep.run_sweeper(lambda: db))
    assert len(calls) == 2
