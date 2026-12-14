# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PayPal's webhook events, and the refunds both they and the console record.

`receive` takes one event whose signature PayPal has already confirmed
(`routers.payments.paypal_webhook`), stores it so a repeat delivery is
recognised, and hands it to its handler. A captured, denied or refunded
payment and a dispute are each recorded on their order; any other event is
stored and ignored.

`record_refund` is the one place a refund is written down: the console's
Refund (`routers.orders.refund_order`) and a refund PayPal reports both use
it, and whichever arrives second finds the refund id stored and adds
nothing. A refund this shop asked for carries its PayPal request id as
`custom_id`, so a webhook that reports it before the console has recorded
it is still recorded as the console's, returning the stock as the console
would. A refund made on PayPal's own site cannot be refused: its money is
recorded, its stock kept, and the owner told to decide.

No PayPal call is made here, so none is made while a row is locked.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import buyer_offers
from .config import settings
from .mail import queue_mail, shop_link
from .models import (
    Payment,
    PaymentDispute,
    PaymentRefund,
    PaymentRefundSource,
    PaymentStatus,
    PaypalWebhookEvent,
    SalesOrder,
    SalesOrderChangeKind,
    User,
)
from .models.base import utcnow
from .order_writes import (
    STOCK_KEPT_ATTENTION,
    _change,
    change_status,
    clear_attention,
    flag_attention,
    money,
    stock_would_return,
)
from .routers._tx import UNIQUE_VIOLATION
from .store_checkout import (
    LATE_CAPTURE_ATTENTION,
    lock_order_and_payment,
    note_payment,
    paypal_amount,
    record_capture,
    status_code_of,
)

_log = logging.getLogger(__name__)

DENIED_ATTENTION = "PayPal denied the payment"
DISPUTE_ATTENTION = "Dispute opened on PayPal"
PARTLY_REFUNDED_ATTENTION = "Partly refunded on PayPal"
#: The `payment` history line beside a refund PayPal has accepted but not
#: yet paid out.
REFUND_PENDING = "Refund pending at PayPal"

#: The longest id the event table and PayPal's own ids are held to.
_ID_LENGTH = 64
_TYPE_LENGTH = 128
_CAPTURE_PATH = "/v2/payments/captures/"

Handler = Callable[[Session, Mapping[str, Any]], None]


class RetryLater(Exception):
    """The event came before the one it depends on; nothing is stored.

    `receive` lets it through with nothing stored, and the webhook answers
    503, so PayPal sends the event again later.
    """


def _text(value: object) -> str | None:
    """A non-empty string, or None for anything else."""
    return value if isinstance(value, str) and value else None


def _short_id(value: object) -> str | None:
    """A non-empty string that fits an id column, or None."""
    text = _text(value)
    return text if text is not None and len(text) <= _ID_LENGTH else None


def _owner_mail(db: Session, subject: str, body: str) -> None:
    """Queue a notice to the shop's owner, when one is set."""
    if settings.shop_owner_email:
        queue_mail(db, settings.shop_owner_email, subject, body)


# --------------------------------------------------------------------------
# Refunds
# --------------------------------------------------------------------------


def refund_request_prefix(payment_id: int) -> str:
    """The start of every console refund's request id for this payment."""
    return f"refund-{payment_id}-"


def refund_request_id(payment_id: int, attempt: int) -> str:
    """The request id of a console refund: the payment and the attempt index.

    The index is `payment.refund_attempts` as read when the refund was
    judged. It moves only when PayPal has answered a refund for certain
    (`count_refund_attempt`, `record_refund`). A call PayPal never answered
    leaves it, so the retry sends the same id and PayPal answers with the
    refund it may already have made, never a second.
    """
    return f"{refund_request_prefix(payment_id)}{attempt}"


def _past_attempt(payment: Payment, attempt: int) -> None:
    """Move the payment's attempt counter past the index that was sent.

    `max`, not `+= 1`: two consoles that sent the same index, both answered,
    count it once, and an answer for an older index never winds it back.
    """
    payment.refund_attempts = max(payment.refund_attempts, attempt + 1)


def count_refund_attempt(
    db: Session, order_id: int, payment_id: int, attempt: int
) -> None:
    """Count a refund PayPal refused for certain, under the locks. Commits.

    `attempt` is the index the refused request id carried.
    """
    _order, payment = lock_order_and_payment(db, order_id, payment_id)
    _past_attempt(payment, attempt)
    db.commit()


def refundable(db: Session, payment: Payment) -> Decimal:
    """What may still be refunded on the payment.

    Counted in the database, not from `payment.refunds`, which a session may
    hold from before the last refund was written.
    """
    total = db.scalar(
        select(func.coalesce(func.sum(PaymentRefund.amount), 0)).where(
            PaymentRefund.payment_id == payment.id
        )
    )
    if payment.status != PaymentStatus.captured:
        return Decimal("0.00")
    return max(payment.amount - Decimal(total or 0), Decimal("0.00"))


def _write_refund(
    db: Session,
    order_id: int,
    payment_id: int,
    refund_id: str,
    amount: Decimal,
    source: PaymentRefundSource,
    by: User | None,
    *,
    pending: bool,
    asked: Decimal | None,
    attempt: int | None,
) -> tuple[SalesOrder, bool] | None:
    """Lock order then payment and write the refund and its history.

    `attempt`, the index of the console's answered request id, is counted
    first (`_past_attempt`), whatever follows. None when the refund id is
    already stored. Otherwise the order, and whether nothing is left to
    refund. Flushes; never commits.
    """
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    if attempt is not None:
        _past_attempt(payment, attempt)
    known = db.scalar(
        select(PaymentRefund.id).where(PaymentRefund.paypal_refund_id == refund_id)
    )
    if known is not None:
        return None
    db.add(
        PaymentRefund(
            payment_id=payment_id,
            paypal_refund_id=refund_id,
            amount=amount,
            source=source,
            refunded_by_id=None if by is None else by.id,
        )
    )
    db.add(_change(order_id, by, SalesOrderChangeKind.refund, after=money(amount)))
    if asked is not None and asked != amount:
        note_payment(db, order_id, by, refund_differs(amount, asked))
    if pending:
        note_payment(db, order_id, by, REFUND_PENDING)
    db.flush()
    db.expire(payment, ["refunds"])
    return order, refundable(db, payment) == 0


def refund_differs(refunded: Decimal, asked: Decimal) -> str:
    """The note for a refund PayPal made for another amount than was asked."""
    return f"PayPal refunded {money(refunded)} ({money(asked)} was asked)"


def _end_unwritten(db: Session, *, counted: bool) -> bool:
    """End a transaction that found the refund already stored; False.

    The counted attempt, when there is one, is kept; nothing else was written.
    """
    if counted:
        db.commit()
    else:
        db.rollback()
    return False


def _refund_mail(
    db: Session, order: SalesOrder, amount: Decimal, source: PaymentRefundSource
) -> None:
    """The buyer's notice of a console refund; the owner's of one made on PayPal."""
    if source is PaymentRefundSource.console:
        if order.customer.email:
            queue_mail(
                db,
                order.customer.email,
                f"Your refund for order #{order.id}",
                f"We refunded {money(amount)} for order #{order.id} through "
                "PayPal, to the payment method you used.\n\n"
                f"See your order: {shop_link('/orders')}\n",
            )
        return
    _owner_mail(
        db,
        f"Order #{order.id} was refunded on PayPal",
        f"{money(amount)} was refunded on PayPal's site for order #{order.id}. "
        "Look at the order and decide about its stock.\n",
    )


def record_refund(
    db: Session,
    *,
    order_id: int,
    payment_id: int,
    refund_id: str,
    amount: Decimal,
    source: PaymentRefundSource,
    by: User | None,
    pending: bool,
    asked: Decimal | None = None,
    attempt: int | None = None,
) -> bool:
    """Record a refund PayPal has made, and what follows from it. Commits.

    `amount` is what PayPal says it refunded; `asked`, when given and
    different, is noted beside it (`refund_differs`). `attempt` (the
    console's request id index) is counted in the same transaction, even
    when the refund turns out to be stored already.

    False, with nothing else written, when the refund id is already stored.

    A refund on a `canceled` order (money PayPal took after the cancel) is
    recorded with no status move: the order stays canceled, and a refund
    leaving nothing to refund clears `LATE_CAPTURE_ATTENTION`; a partial one
    leaves it. Otherwise a
    refund that leaves nothing to refund moves the order to `refunded`: from
    the console that returns the stock of an unshipped order; from PayPal's
    site (`source` paypal) it keeps the stock and flags the order. A buyer
    is mailed about a console refund, the owner about one made on PayPal,
    in the same transaction.

    When the order cannot be moved to `refunded` the refusal is rolled back
    and the refund recorded again without the move, the order flagged with
    the reason: money PayPal has returned is never left unrecorded.
    """
    on_paypal = source is PaymentRefundSource.paypal

    def write() -> tuple[SalesOrder, bool] | None:
        """Lock, count and write the refund (`_write_refund`)."""
        return _write_refund(
            db,
            order_id,
            payment_id,
            refund_id,
            amount,
            source,
            by,
            pending=pending,
            asked=asked,
            attempt=attempt,
        )

    written = write()
    if written is None:
        return _end_unwritten(db, counted=attempt is not None)
    order, full = written
    _refund_mail(db, order, amount, source)
    if status_code_of(db, order) == "canceled":
        # Money PayPal took after the order was canceled: the order stays
        # canceled, and once all of it is back the owner has nothing to do.
        if full and order.attention == LATE_CAPTURE_ATTENTION:
            clear_attention(db, order, by)
        db.commit()
        return True
    if not full:
        if on_paypal:
            flag_attention(db, order, PARTLY_REFUNDED_ATTENTION, by)
        db.commit()
        return True
    # `change_status` flags an unshipped order whose stock it keeps; one
    # with no stock to keep is flagged here, so either way the owner looks.
    if on_paypal and not stock_would_return(
        db, order_id, status_code_of(db, order), "refunded"
    ):
        flag_attention(db, order, STOCK_KEPT_ATTENTION, by)
    try:
        change_status(
            db, order_id, "refunded", by, from_paypal=True, keep_stock=on_paypal
        )
    except HTTPException as refusal:
        db.rollback()
        _log.warning(
            "Order %s refunded in full but not marked refunded: %s",
            order_id,
            refusal.detail,
        )
        written = write()
        if written is None:
            return _end_unwritten(db, counted=attempt is not None)
        order, _full = written
        where = " on PayPal" if on_paypal else ""
        flag_attention(
            db,
            order,
            f"Refunded in full{where}, but the order could not be marked "
            f"refunded: {refusal.detail}",
            by,
        )
        _refund_mail(db, order, amount, source)
        db.commit()
    return True


# --------------------------------------------------------------------------
# Webhook events
# --------------------------------------------------------------------------


def _related(resource: Mapping[str, Any]) -> Mapping[str, Any]:
    """The resource's `supplementary_data.related_ids`, or `{}`."""
    supplementary = resource.get("supplementary_data")
    if not isinstance(supplementary, dict):
        return {}
    related = supplementary.get("related_ids")
    return related if isinstance(related, dict) else {}


def _payment_by_order(db: Session, paypal_order_id: str | None) -> Payment | None:
    """The payment PayPal knows by this order id."""
    if paypal_order_id is None:
        return None
    return db.scalar(select(Payment).where(Payment.paypal_order_id == paypal_order_id))


def _payment_by_capture(db: Session, capture_id: str | None) -> Payment | None:
    """The payment holding this capture."""
    if capture_id is None:
        return None
    return db.scalar(select(Payment).where(Payment.capture_id == capture_id))


def _capture_payment(db: Session, resource: Mapping[str, Any]) -> Payment | None:
    """The payment a capture event names: by its PayPal order, else its capture."""
    return _payment_by_order(
        db, _short_id(_related(resource).get("order_id"))
    ) or _payment_by_capture(db, _short_id(resource.get("id")))


def _capture_completed(db: Session, resource: Mapping[str, Any]) -> None:
    """A capture PayPal completed: record it if the capture route did not.

    The capture is wrapped in the shape of the PayPal order `record_capture`
    reads. A webhook's capture names no payment source, so the method is
    recorded as PayPal with no hint.
    """
    capture_id = _short_id(resource.get("id"))
    if capture_id is None or resource.get("status") != "COMPLETED":
        _log.warning("PayPal capture event without a completed capture; ignored")
        return
    payment = _capture_payment(db, resource)
    if payment is None:
        _log.warning("PayPal capture %s names no payment here", capture_id)
        return
    if payment.status == PaymentStatus.captured:
        return
    order = db.get_one(SalesOrder, payment.sales_order_id)
    wrapped = {
        "purchase_units": [{"payments": {"captures": [dict(resource)]}}],
        "payment_source": {},
    }
    try:
        record_capture(db, order, payment, wrapped, None)
    except HTTPException as refusal:
        # The capture itself is already committed and the order flagged
        # (`record_capture`); only the move to paid was refused.
        db.rollback()
        _log.warning(
            "PayPal capture %s for order %s: %s",
            capture_id,
            payment.sales_order_id,
            refusal.detail,
        )


def _capture_denied(db: Session, resource: Mapping[str, Any]) -> None:
    """A capture PayPal denied: the open payment is denied and the order flagged.

    The order stays `pending`, for the owner to cancel or chase; the denial's
    note replaces a `PENDING_CAPTURE_ATTENTION` it carried. On an order an
    accepted offer placed it is also a refused charge, as at acceptance
    (`buyer_offers.note_denied_capture`): the buyer is told to pay from
    Orders. The offer is locked before the order, the house order.
    """
    payment = _capture_payment(db, resource)
    if payment is None:
        _log.warning("PayPal denied a capture that names no payment here")
        return
    offer = buyer_offers.lock_offer_of_order(db, payment.sales_order_id)
    order, payment = lock_order_and_payment(db, payment.sales_order_id, payment.id)
    if payment.status != PaymentStatus.created:
        _log.info("PayPal denied payment %s, which is %s", payment.id, payment.status)
        return
    payment.status = PaymentStatus.denied
    note_payment(db, order.id, None, "Denied by PayPal")
    flag_attention(db, order, DENIED_ATTENTION, None)
    _owner_mail(
        db,
        f"PayPal denied the payment for order #{order.id}",
        f"PayPal denied the payment of {money(payment.amount)} for order "
        f"#{order.id}. The order is still unpaid.\n",
    )
    if offer is not None:
        buyer_offers.note_denied_capture(db, offer, order.id, payment)


def _refunded_capture(resource: Mapping[str, Any]) -> str | None:
    """The capture a refund is against: its related id, else its `up` link."""
    related = _short_id(_related(resource).get("capture_id"))
    if related is not None:
        return related
    links = resource.get("links")
    for link in links if isinstance(links, list) else []:
        href = link.get("href") if isinstance(link, dict) else None
        # `href` is a string only when `link` is an object.
        if isinstance(href, str) and link.get("rel") == "up" and _CAPTURE_PATH in href:
            return _short_id(href.rstrip("/").rsplit("/", 1)[-1])
    return None


def _capture_refunded(db: Session, resource: Mapping[str, Any]) -> None:
    """A refund PayPal made: recorded unless already stored (`record_refund`).

    Raises `RetryLater` for a payment not yet captured here, and ignores one
    for a payment denied or voided.
    """
    refund_id = _short_id(resource.get("id"))
    amount = paypal_amount(resource)
    if refund_id is None or amount is None:
        _log.warning("PayPal refund event without a refund id or amount; ignored")
        return
    payment = _payment_by_capture(db, _refunded_capture(resource)) or (
        _payment_by_order(db, _short_id(_related(resource).get("order_id")))
    )
    if payment is None:
        _log.warning("PayPal refund %s names no payment here", refund_id)
        return
    if payment.status == PaymentStatus.created:
        # The refund overtook its capture's notification: recorded only once
        # the capture is, so PayPal is asked to send it again.
        raise RetryLater(f"refund {refund_id} before its capture is recorded")
    if payment.status != PaymentStatus.captured:
        _log.warning(
            "PayPal refund %s names payment %s, which is %s; ignored",
            refund_id,
            payment.id,
            payment.status,
        )
        return
    custom_id = _text(resource.get("custom_id"))
    ours = custom_id is not None and custom_id.startswith(
        refund_request_prefix(payment.id)
    )
    record_refund(
        db,
        order_id=payment.sales_order_id,
        payment_id=payment.id,
        refund_id=refund_id,
        amount=amount,
        source=PaymentRefundSource.console if ours else PaymentRefundSource.paypal,
        by=None,
        pending=resource.get("status") == "PENDING",
    )


def _disputed_payment(db: Session, resource: Mapping[str, Any]) -> Payment | None:
    """The payment whose capture a dispute names.

    That is a `disputed_transactions[].seller_transaction_id`.
    """
    transactions = resource.get("disputed_transactions")
    for transaction in transactions if isinstance(transactions, list) else []:
        if isinstance(transaction, dict):
            payment = _payment_by_capture(
                db, _short_id(transaction.get("seller_transaction_id"))
            )
            if payment is not None:
                return payment
    return None


def _dispute(db: Session, resource: Mapping[str, Any], *, resolved: bool) -> None:
    """Create or update the dispute; an opened one flags the order and mails the owner.

    Every change of its status is a `dispute` history row. A resolved
    dispute gets its `resolved_at` and leaves the order's attention for the
    owner to clear.
    """
    dispute_id = _short_id(resource.get("dispute_id"))
    payment = _disputed_payment(db, resource)
    if dispute_id is None or payment is None:
        _log.warning("PayPal dispute %s names no payment here", dispute_id)
        return
    order, payment = lock_order_and_payment(db, payment.sales_order_id, payment.id)
    status = _text(resource.get("status")) or ("RESOLVED" if resolved else "OPEN")
    resolved = resolved or status == "RESOLVED"
    reason = _text(resource.get("reason"))
    dispute = db.scalar(
        select(PaymentDispute).where(PaymentDispute.paypal_dispute_id == dispute_id)
    )
    before: str | None = None
    if dispute is None:
        dispute = PaymentDispute(
            payment_id=payment.id,
            paypal_dispute_id=dispute_id,
            reason=reason,
            status=status,
        )
        db.add(dispute)
        opened = not resolved
    else:
        before = dispute.status
        dispute.status = status
        if reason is not None:
            dispute.reason = reason
        opened = False
    if resolved and dispute.resolved_at is None:
        dispute.resolved_at = utcnow()
    if before != status:
        db.add(
            _change(
                order.id,
                None,
                SalesOrderChangeKind.dispute,
                before=None if before is None else f"{dispute_id}: {before}",
                after=f"{dispute_id}: {status}",
            )
        )
    if opened:
        flag_attention(db, order, DISPUTE_ATTENTION, None)
        _owner_mail(
            db,
            f"A dispute was opened on order #{order.id}",
            f"The buyer opened dispute {dispute_id} with PayPal over order "
            f"#{order.id} ({reason or 'no reason given'}). Answer it on PayPal.\n",
        )


def _dispute_changed(db: Session, resource: Mapping[str, Any]) -> None:
    """A dispute opened or updated."""
    _dispute(db, resource, resolved=False)


def _dispute_resolved(db: Session, resource: Mapping[str, Any]) -> None:
    """A dispute resolved."""
    _dispute(db, resource, resolved=True)


#: The events handled, by type; any other is stored and ignored.
HANDLERS: dict[str, Handler] = {
    "PAYMENT.CAPTURE.COMPLETED": _capture_completed,
    "PAYMENT.CAPTURE.DENIED": _capture_denied,
    "PAYMENT.CAPTURE.REFUNDED": _capture_refunded,
    "CUSTOMER.DISPUTE.CREATED": _dispute_changed,
    "CUSTOMER.DISPUTE.UPDATED": _dispute_changed,
    "CUSTOMER.DISPUTE.RESOLVED": _dispute_resolved,
}


def _event_stored(db: Session, event_id: str) -> bool:
    """Whether this transaction sees the event's row."""
    found = db.scalar(
        select(PaypalWebhookEvent.id).where(PaypalWebhookEvent.event_id == event_id)
    )
    return found is not None


def _store_event(
    db: Session, event_id: str, event_type: str, resource_id: str | None
) -> bool:
    """Insert the event's row, flushed; False when another delivery holds it.

    Flushed at once, so a second delivery of the same event waits on the
    unique index until the first one's transaction ends, then is refused.
    """
    try:
        with db.begin_nested():
            db.add(
                PaypalWebhookEvent(
                    event_id=event_id,
                    event_type=event_type,
                    resource_id=resource_id,
                )
            )
            db.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != UNIQUE_VIOLATION:
            raise
        return False
    return True


def receive(db: Session, event: Mapping[str, Any]) -> bool:
    """Handle one verified event once and store it. Commits.

    False, with nothing changed, for an event already stored (a repeat
    delivery) or one with no usable id. The event row is written first, so
    a repeat delivering at the same moment waits for this one.

    A handler refused by the order (an HTTPException) has already rolled
    back and recorded what it could; the event is stored again and the
    answer is the same, so PayPal does not send it for ever. Any other
    failure, `RetryLater` among them, propagates with nothing stored, so
    PayPal delivers it again.
    """
    event_id = _short_id(event.get("id"))
    if event_id is None:
        _log.warning("PayPal webhook event without a usable id; ignored")
        return False
    event_type = (_text(event.get("event_type")) or "")[:_TYPE_LENGTH]
    raw_resource = event.get("resource")
    resource: Mapping[str, Any] = raw_resource if isinstance(raw_resource, dict) else {}
    resource_id = _short_id(resource.get("id")) or _short_id(resource.get("dispute_id"))
    if _event_stored(db, event_id) or not _store_event(
        db, event_id, event_type, resource_id
    ):
        db.rollback()
        return False
    handler = HANDLERS.get(event_type)
    if handler is not None:
        try:
            handler(db, resource)
        except HTTPException as refusal:
            db.rollback()
            _log.warning("PayPal event %s refused: %s", event_id, refusal.detail)
    # A handler that rolled back took the event's row with it.
    if not _event_stored(db, event_id) and not _store_event(
        db, event_id, event_type, resource_id
    ):
        db.rollback()
        return False
    db.commit()
    return True
