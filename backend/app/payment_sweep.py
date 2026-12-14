# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Cancel checkouts the buyer walked away from, after asking PayPal first.

A payment still `created` past `shop_payment_timeout` minutes under a
`pending` order is looked up at PayPal. What PayPal already took is recorded
(never lost to a cancel), even a capture PayPal has refunded since; for an
order canceled meanwhile it is recorded and the order flagged, not marked
paid. A capture PayPal holds as PENDING is noted once and left open. What
PayPal never got is voided and the order canceled, returning the stock.

An order an accepted offer placed is two exceptions. Its payment is voided
but the order kept: the buyer has `buyer_offers.PAY_HOURS` to pay, and the
offer sweep cancels it after. And the offer's charge PayPal never
confirmed, still under its placeholder id, is never looked up or abandoned:
it is sent again under the same request id, PayPal replaying the first
answer if it made one (`buyer_offers.retry_unconfirmed_charge`), for
`buyer_offers.RESEND_HOURS`; after that it is left for the owner.

No PayPal call is made while a row lock is held, the order row is always
locked before the payment row, and each candidate has its own
transaction: one failure is logged and the sweep goes on.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from . import buyer_offers, paypal
from .buyer_offers import SavedMethodCharger
from .config import settings
from .media_check import startup_session
from .models import (
    BuyerOffer,
    BuyerOfferStatus,
    Payment,
    PaymentStatus,
    SalesOrder,
    SalesOrderStatus,
)
from .models.base import utcnow
from .order_writes import change_status
from .paypal import PayPalError
from .store_checkout import (
    DECLINED_STATUSES,
    MONEY_TAKEN_STATUSES,
    PAYPAL_ID_PLACEHOLDER,
    capture_status,
    clear_pending_attention,
    lock_order_and_payment,
    mark_capture_pending,
    note_payment,
    record_capture,
    status_code_of,
)

_log = logging.getLogger(__name__)


class PayPalReader(SavedMethodCharger, Protocol):
    """The PayPal calls the sweep makes; `paypal.PayPalClient` has them all.

    Reading and capturing an order, and charging a saved method again for an
    offer's charge PayPal never confirmed.
    """

    def get_order(self, order_id: str) -> dict[str, Any]:
        """Read an order."""
        ...

    def capture_order(self, order_id: str, *, request_id: str) -> dict[str, Any]:
        """Capture an approved order."""
        ...


SWEEP_INTERVAL_SECONDS = 60
#: PayPal order statuses whose buyer never approved: nothing can be captured.
_NEVER_APPROVED = frozenset({"CREATED", "SAVED", "PAYER_ACTION_REQUIRED", "VOIDED"})


@dataclass(frozen=True)
class SweepResult:
    """What one pass did: orders canceled, orders marked paid, late captures.

    `flagged` counts payments PayPal captured for an order that was canceled
    meanwhile; they are recorded and marked for a refund, not marked paid.
    """

    canceled: int
    marked_paid: int
    flagged: int = 0


@dataclass(frozen=True)
class _Candidate:
    """An open payment found stale: ids only, so no row stays locked or stale."""

    order_id: int
    payment_id: int
    paypal_order_id: str
    request_id: str
    #: PayPal has answered that it holds the capture as PENDING.
    capture_pending: bool = False
    #: The accepted offer that placed the order, if one did.
    offer_id: int | None = None

    @property
    def unconfirmed_offer_charge(self) -> bool:
        """An offer's charge PayPal never named an order for: no id to read."""
        return self.offer_id is not None and self.paypal_order_id.startswith(
            PAYPAL_ID_PLACEHOLDER
        )


def _stale_candidates(db: Session, now: datetime) -> list[_Candidate]:
    """Payments `created` before the timeout whose order is still `pending`."""
    cutoff = now - timedelta(minutes=settings.shop_payment_timeout)
    rows = db.execute(
        select(Payment, BuyerOffer.id)
        .join(SalesOrder, SalesOrder.id == Payment.sales_order_id)
        .join(SalesOrderStatus, SalesOrderStatus.id == SalesOrder.sales_order_status_id)
        .outerjoin(
            BuyerOffer,
            and_(
                BuyerOffer.sales_order_id == SalesOrder.id,
                BuyerOffer.status == BuyerOfferStatus.accepted,
            ),
        )
        .where(
            Payment.status == PaymentStatus.created,
            Payment.created_at < cutoff,
            SalesOrderStatus.code == "pending",
        )
        .order_by(Payment.id)
    ).all()
    found = [
        _Candidate(
            p.sales_order_id,
            p.id,
            p.paypal_order_id,
            f"capture-{p.id}-{p.capture_attempts}",
            p.capture_pending_at is not None,
            offer_id,
        )
        for p, offer_id in rows
    ]
    # The read's transaction ends here: PayPal is asked with nothing held.
    db.rollback()
    return found


def _is_gone(error: PayPalError) -> bool:
    """PayPal has no such order."""
    return error.status == 404 or error.issue == "RESOURCE_NOT_FOUND"


def _abandon(db: Session, candidate: _Candidate, *, declined: bool = False) -> bool:
    """Close the payment and cancel the order, if both are still open. Commits.

    The payment is `voided`, or `denied` when the capture was declined; a
    `PENDING_CAPTURE_ATTENTION` the order carried goes. Locks order first,
    after PayPal has answered. The payment, its note and the cancel are
    written before `change_status`, which commits them together, or none.

    An order an accepted offer placed is not canceled: the buyer has
    `buyer_offers.PAY_HOURS` from the acceptance to pay it, and the offer
    sweep cancels it after that. Only the payment closes, and False.
    """
    order, payment = lock_order_and_payment(
        db, candidate.order_id, candidate.payment_id
    )
    if payment.status != PaymentStatus.created or status_code_of(db, order) != (
        "pending"
    ):
        db.rollback()
        return False
    if declined:
        # The buyer is gone and cannot pick another method: the decline stays
        # visible as `denied`, and the next try would only replay it.
        payment.status = PaymentStatus.denied
        payment.capture_attempts += 1
        note_payment(
            db, candidate.order_id, None, "Declined at the sweep: checkout abandoned"
        )
    else:
        payment.status = PaymentStatus.voided
        note_payment(db, candidate.order_id, None, "Checkout abandoned")
    clear_pending_attention(db, order)
    if candidate.offer_id is not None:
        db.commit()
        return False
    try:
        change_status(db, candidate.order_id, "canceled", None, from_paypal=True)
    except HTTPException as refusal:
        db.rollback()
        _log.warning(
            "sweep: order %s not canceled: %s", candidate.order_id, refusal.detail
        )
        return False
    db.commit()
    return True


def _record(db: Session, candidate: _Candidate, paypal_order: dict[str, Any]) -> str:
    """Record a completed capture: `paid`, or `flagged` when the order was canceled."""
    order, payment = lock_order_and_payment(
        db, candidate.order_id, candidate.payment_id
    )
    try:
        record_capture(db, order, payment, paypal_order, None)
    except HTTPException:
        # A capture after a cancel: `record_capture` committed it, flagged.
        db.rollback()
        return "flagged"
    db.commit()
    return "paid"


def _retry_offer_charge(
    db: Session, candidate: _Candidate, client: PayPalReader, now: datetime
) -> str | None:
    """Send an offer's unconfirmed charge again: `paid`, `flagged` or None.

    Never read at PayPal and never abandoned: under a placeholder id there
    is no PayPal order to read, and a 404 would not prove the charge was
    never made. `buyer_offers.retry_unconfirmed_charge` replays it under the
    acceptance's request id and settles PayPal's answer as acceptance does,
    for `buyer_offers.RESEND_HOURS`; after that it is left for the owner
    (`stopped`, logged once there). A refused charge keeps the order for
    the buyer to pay later.
    """
    assert candidate.offer_id is not None
    try:
        outcome = buyer_offers.retry_unconfirmed_charge(
            db,
            candidate.offer_id,
            candidate.order_id,
            candidate.payment_id,
            client,
            now=now,
        )
    except buyer_offers.OfferRefused:
        # Taken for an order canceled meanwhile: recorded, flagged for refund.
        return "flagged"
    if outcome is None or outcome == "unclear":
        # `stopped` is not repeated here: `retry_unconfirmed_charge` said it once.
        _log.warning(
            "sweep: offer %s's charge for order %s still unconfirmed; will retry",
            candidate.offer_id,
            candidate.order_id,
        )
    return "paid" if outcome == "taken" else None


def _sweep_one(
    db: Session, candidate: _Candidate, client: PayPalReader, now: datetime
) -> str | None:
    """Reconcile one candidate: `canceled`, `paid`, `flagged`, or None (left)."""
    if candidate.unconfirmed_offer_charge:
        return _retry_offer_charge(db, candidate, client, now)
    try:
        found = client.get_order(candidate.paypal_order_id)
    except PayPalError as error:
        if not _is_gone(error):
            _log.warning(
                "sweep: PayPal order %s unreadable (%s); will retry",
                candidate.paypal_order_id,
                error,
            )
            return None
        if candidate.capture_pending:
            # PayPal said it holds money for this order: a 404 now is not
            # proof it never will, so the order is left for the owner.
            _log.warning(
                "sweep: PayPal order %s not found, but its capture was "
                "pending; order %s left as it is",
                candidate.paypal_order_id,
                candidate.order_id,
            )
            return None
        return "canceled" if _abandon(db, candidate) else None
    state = found.get("status")
    if state == "APPROVED":
        try:
            found = client.capture_order(
                candidate.paypal_order_id, request_id=candidate.request_id
            )
        except PayPalError as error:
            if error.issue == "INSTRUMENT_DECLINED":
                return "canceled" if _abandon(db, candidate, declined=True) else None
            _log.warning(
                "sweep: capture of %s failed (%s); will retry",
                candidate.paypal_order_id,
                error,
            )
            return None
        state = "COMPLETED"
    if state == "COMPLETED":
        outcome = capture_status(found)
        if outcome in DECLINED_STATUSES:
            return "canceled" if _abandon(db, candidate, declined=True) else None
        if outcome not in MONEY_TAKEN_STATUSES:
            if outcome == "PENDING":
                mark_capture_pending(db, candidate.order_id, candidate.payment_id, None)
            return None
        # Taken, even if refunded since: recorded, so it stops being polled,
        # and PayPal's refund notification then applies to it.
        return _record(db, candidate, found)
    if state in _NEVER_APPROVED:
        return "canceled" if _abandon(db, candidate) else None
    return None


def sweep_once(db: Session, *, now: datetime, paypal: PayPalReader) -> SweepResult:
    """One pass over the stale open payments; see the module docstring."""
    counts = {"canceled": 0, "paid": 0, "flagged": 0}
    for candidate in _stale_candidates(db, now):
        try:
            outcome = _sweep_one(db, candidate, paypal, now)
        except Exception:
            db.rollback()
            _log.exception("sweep: order %s failed", candidate.order_id)
            continue
        if outcome is not None:
            counts[outcome] += 1
    return SweepResult(counts["canceled"], counts["paid"], counts["flagged"])


def _pass(provide: Callable[[], object]) -> None:
    """One sweep on its own session, at the real time."""
    with startup_session(provide) as db:
        sweep_once(db, now=utcnow(), paypal=paypal.client())


async def run_sweeper(provide: Callable[[], object]) -> None:
    """Sweep every `SWEEP_INTERVAL_SECONDS` until cancelled.

    A pass that fails (the database down, say) is logged and tried again.
    """
    while True:
        try:
            await asyncio.to_thread(_pass, provide)
        except Exception:
            _log.exception("payment sweep pass failed")
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
