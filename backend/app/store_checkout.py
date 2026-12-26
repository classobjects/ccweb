# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Shop checkout: placing an order, and recording what PayPal captured for it.

`place_checkout_order` is the one place a buyer's cart becomes a pending
order; the unpaid route (`routers.orders`) and the PayPal route
(`routers.payments`) both use it. `record_capture` is the one place a
captured payment is written down; the capture route, the sweeper and the
webhook all use it, so none of them can record one differently. An accepted
offer's order and its charge (`app.buyer_offers`) are written down through the
same helpers, including the placeholder id a payment holds before PayPal
names its order.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import paypal
from .account_state import missing_for_checkout, us_ship_to
from .config import settings
from .mail import queue_mail, shop_link
from .models import (
    Customer,
    Payment,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SalesOrderChangeKind,
    SalesOrderStatus,
    SavedPaymentMethod,
    User,
)
from .models.base import utcnow
from .order_totals import too_large_to_cover
from .order_writes import (
    Line,
    _change,
    change_status,
    clear_attention,
    customer_for_user,
    flag_attention,
    money,
    place_order,
    refuse_too_many_pending,
)
from .schemas import OrderLineIn

_log = logging.getLogger(__name__)

_VAULTED = "VAULTED"
_CURRENCY = "USD"
#: Capture statuses meaning PayPal refused the money.
DECLINED_STATUSES = frozenset({"DECLINED", "FAILED"})
#: Capture statuses meaning PayPal took the money, whatever it has given back
#: since: a capture refunded before the shop heard of it was still taken.
MONEY_TAKEN_STATUSES = frozenset({"COMPLETED", "PARTIALLY_REFUNDED", "REFUNDED"})
#: The `payment` history line, written once, for a capture PayPal holds.
CAPTURE_PENDING = "Capture pending at PayPal"
#: The attention a capture PayPal holds as PENDING leaves on its order, until
#: the capture completes or fails.
PENDING_CAPTURE_ATTENTION = "Payment pending at PayPal: do not cancel"
#: Until PayPal names the order, a payment row holds this placeholder and a
#: random suffix: its own id is part of the PayPal request id, so it must exist
#: before PayPal is asked.
PAYPAL_ID_PLACEHOLDER = "pending-"


def placeholder_paypal_id() -> str:
    """A unique `paypal_order_id` for a payment PayPal has not named yet."""
    return f"{PAYPAL_ID_PLACEHOLDER}{uuid4().hex}"


class CheckoutIncomplete(Exception):
    """The buyer's account lacks something checkout needs."""

    def __init__(self, missing: list[str]) -> None:
        """Keep what is missing: `email_verified`, `phone`, `shipping_address`."""
        super().__init__("Complete your account first")
        self.missing = missing


def incomplete_response(exc: CheckoutIncomplete) -> JSONResponse:
    """The 409 a buyer with an incomplete account is answered with."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Complete your account first", "missing": exc.missing},
    )


def place_checkout_order(
    db: Session,
    user: User,
    items: Sequence[OrderLineIn],
    expected_total: Decimal | None,
) -> SalesOrder:
    """Place a buyer's cart as a pending order, flushed and not committed.

    Raises `CheckoutIncomplete` for an account that cannot check out yet, and
    HTTPException (after a rollback) for a cart the shop will not sell: too
    many unpaid orders, a listing gone or repriced, too little stock, more
    than can be insured by mail (`too_large_to_cover`), or a total other than
    the one the buyer was shown.
    """
    # Asked before anything is written, so there is nothing to roll back.
    missing = missing_for_checkout(db, user)
    if missing:
        raise CheckoutIncomplete(list(missing))
    customer = customer_for_user(db, user)
    refuse_too_many_pending(db, customer)
    order = place_order(
        db,
        customer,
        [
            Line(line.listing_id, line.quantity, expected_price=line.expected_price)
            for line in items
        ],
        placed_by=user,
        ship_to=us_ship_to(db, customer),
    )
    if too_large := too_large_to_cover(order.subtotal_amount):
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=too_large)
    # Compared on the order as priced under the row locks, so a total that
    # moved after the buyer's page loaded is refused rather than charged.
    if expected_total is not None and order.total_amount != expected_total:
        now_total = money(order.total_amount)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"The total has changed to {now_total}; review your cart",
        )
    return order


def status_code_of(db: Session, order: SalesOrder) -> str:
    """The code of the order's status."""
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def _capture_of(paypal_order: Mapping[str, Any]) -> Mapping[str, Any]:
    """The capture that decides a PayPal order, or `{}` when it has none.

    Every capture of every purchase unit is looked at: one whose money was
    taken (`MONEY_TAKEN_STATUSES`) wins, whatever attempts came before it;
    otherwise the last one listed, the most recent attempt.
    """
    captures: list[Mapping[str, Any]] = []
    try:
        for unit in paypal_order["purchase_units"]:
            for capture in unit.get("payments", {}).get("captures", []):
                if isinstance(capture, dict):
                    captures.append(capture)
    except (KeyError, TypeError, AttributeError):
        return {}
    for capture in captures:
        if capture.get("status") in MONEY_TAKEN_STATUSES:
            return capture
    return captures[-1] if captures else {}


def capture_status(paypal_order: Mapping[str, Any]) -> str | None:
    """`COMPLETED`, `DECLINED`, `FAILED`, `PENDING`...: the capture's status."""
    value = _capture_of(paypal_order).get("status")
    return value if isinstance(value, str) else None


def paypal_amount(resource: Mapping[str, Any]) -> Decimal | None:
    """A PayPal resource's positive `amount.value`, or None."""
    amount = resource.get("amount")
    value = amount.get("value") if isinstance(amount, dict) else None
    if not isinstance(value, str):
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() and parsed > 0 else None


def _taken(capture: Mapping[str, Any], total: Decimal) -> tuple[Decimal | None, str]:
    """What PayPal took, in dollars when it can be counted so, and any mismatch.

    The first is the amount in dollars (None when PayPal named none, or
    another currency); the second, empty when the capture matches the order's
    total or names no amount, the attention text saying it does not.
    """
    value = paypal_amount(capture)
    if value is None:
        return None, ""
    raw = capture.get("amount")
    currency = raw.get("currency_code") if isinstance(raw, dict) else None
    if currency not in (None, _CURRENCY):
        return (
            None,
            f"PayPal took {value} {currency}; the order total is {money(total)}",
        )
    if value == total:
        return value, ""
    return value, f"PayPal took {money(value)}; the order total is {money(total)}"


def _flag_appended(db: Session, order: SalesOrder, text: str, by: User | None) -> None:
    """Flag the order with `text`, after whatever attention it already carries."""
    flag_attention(
        db, order, text if order.attention is None else f"{order.attention}; {text}", by
    )


def clear_pending_attention(db: Session, order: SalesOrder) -> None:
    """Clear `PENDING_CAPTURE_ATTENTION`, when that is still the order's note."""
    if order.attention == PENDING_CAPTURE_ATTENTION:
        clear_attention(db, order, None)


def unconfirmed_charge_attention(offer_id: int) -> str:
    """The attention an accepted offer's charge PayPal never confirmed leaves."""
    return f"Charge for offer {offer_id} not confirmed: check PayPal"


_UNCONFIRMED_CHARGE = re.compile(r"Charge for offer \d+ not confirmed: check PayPal")


def clear_unconfirmed_charge_attention(db: Session, order: SalesOrder) -> None:
    """Clear `unconfirmed_charge_attention`, when that alone is the order's note.

    For a capture recorded at last: the charge is confirmed. Any other note,
    or that one with others appended, is left for the owner.
    """
    if order.attention is not None and _UNCONFIRMED_CHARGE.fullmatch(order.attention):
        clear_attention(db, order, None)


def mark_capture_pending(
    db: Session, order_id: int, payment_id: int, by: User | None
) -> bool:
    """Record, once, that PayPal holds the payment's capture as PENDING. Commits.

    Sets the payment's `capture_pending_at`, writes the `CAPTURE_PENDING`
    history line and flags the order `PENDING_CAPTURE_ATTENTION` unless it
    already carries a note. False, with nothing written, for a payment no
    longer `created` or already marked: the capture route and the sweep may
    each see the same pending capture many times.
    """
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    if (
        payment.status != PaymentStatus.created
        or payment.capture_pending_at is not None
    ):
        db.rollback()
        return False
    payment.capture_pending_at = utcnow()
    note_payment(db, order_id, by, CAPTURE_PENDING)
    if order.attention is None:
        flag_attention(db, order, PENDING_CAPTURE_ATTENTION, by)
    db.commit()
    return True


def _keep_vaulted_method(
    db: Session, customer: Customer, kind: str, source: Mapping[str, Any], hint: str
) -> None:
    """Save the token PayPal vaulted with the purchase, when it did vault one."""
    vault_id, vault_status, paypal_customer = paypal.vault_from(source.get(kind) or {})
    if vault_status != _VAULTED or not vault_id:
        return
    if paypal_customer and customer.paypal_customer_id is None:
        customer.paypal_customer_id = paypal_customer
    known = db.scalar(
        select(SavedPaymentMethod.id).where(
            SavedPaymentMethod.paypal_token_id == vault_id
        )
    )
    if known is not None:
        return
    has_default = db.scalar(
        select(SavedPaymentMethod.id).where(
            SavedPaymentMethod.customer_id == customer.id,
            SavedPaymentMethod.is_default.is_(True),
        )
    )
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id=vault_id,
            kind=PaymentMethodKind(kind),
            display_hint=hint,
            is_default=has_default is None,
        )
    )


def _keep_vaulted_quietly(
    db: Session, customer_id: int, kind: str, source: Mapping[str, Any], hint: str
) -> None:
    """`_keep_vaulted_method` in a savepoint: a collision loses the token only.

    Another request that saved the same token, or the same buyer's first
    default, at the same moment trips a unique constraint. The token is a
    convenience; the capture around it is money, so the collision is logged
    and the savepoint alone rolled back.
    """
    customer = db.get_one(Customer, customer_id)
    # Flushed outside the savepoint, so a failure of the capture's own rows
    # is never mistaken for the token's.
    db.flush()
    try:
        with db.begin_nested():
            _keep_vaulted_method(db, customer, kind, source, hint)
            db.flush()
    except IntegrityError as exc:
        _log.warning(
            "Saved payment method not kept for customer %s: %s", customer_id, exc
        )


def _queue_mails(db: Session, order: SalesOrder, hint: str) -> None:
    """The buyer's receipt, and a notice to the shop's owner when one is set."""
    insurance = (
        f"Insurance: {money(order.insurance_amount)}\n"
        if order.insurance_amount
        else ""
    )
    figures = (
        f"Items: {money(order.subtotal_amount)}\n"
        f"Shipping: {money(order.shipping_amount - order.insurance_amount)}\n"
        f"{insurance}"
        f"Tax: {money(order.tax_amount)}\n"
        f"Total: {money(order.total_amount)}"
    )
    if order.customer.email:
        queue_mail(
            db,
            order.customer.email,
            f"Your order #{order.id} is paid",
            f"Thank you. We received your payment for order #{order.id}.\n\n"
            f"{figures}\n"
            f"Paid with: {hint}\n\n"
            f"See your order: {shop_link('/orders')}\n",
        )
    if settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            f"Order #{order.id} was paid",
            f"{order.customer.display_name} paid for order #{order.id} "
            f"through PayPal ({hint}).\n\n{figures}\n",
            about_customer_id=order.customer_id,
        )


def lock_order_and_payment(
    db: Session, order_id: int, payment_id: int
) -> tuple[SalesOrder, Payment]:
    """Lock the order row, then the payment row, and re-read both.

    Every path touching a payment and its order takes them in this order.
    """
    order = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    payment = db.execute(
        select(Payment)
        .where(Payment.id == payment_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    return order, payment


def lock_order_and_payments(
    db: Session, order_id: int
) -> tuple[SalesOrder, list[Payment]]:
    """Lock the order row, then every payment of it, and re-read them all.

    The house order, as `lock_order_and_payment`: for a decision about the
    order that rests on all of its payments.
    """
    order = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    payments = list(
        db.scalars(
            select(Payment)
            .where(Payment.sales_order_id == order_id)
            .order_by(Payment.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    return order, payments


def note_payment(db: Session, order_id: int, by: User | None, text: str) -> None:
    """Add a `payment` line to the order's history."""
    db.add(_change(order_id, by, SalesOrderChangeKind.payment, after=text))


@dataclass(frozen=True)
class _Capture:
    """What a completed capture says: its id, the method and hint, the money.

    `amount` is what PayPal took in dollars (the payment's own amount when
    PayPal named none, or another currency); `mismatch` the attention text
    when that is not the order's total, else empty.
    """

    capture_id: str
    kind: str
    hint: str
    amount: Decimal
    mismatch: str


def _set_captured(payment: Payment, capture: _Capture) -> None:
    """Mark the payment captured with what the capture says."""
    payment.capture_id = capture.capture_id
    payment.method = PaymentMethodKind(capture.kind)
    payment.display_hint = capture.hint[:64] or None
    payment.amount = capture.amount
    payment.status = PaymentStatus.captured
    payment.captured_at = utcnow()


def _record_late_capture(
    db: Session, order_id: int, payment_id: int, capture: _Capture, by: User | None
) -> None:
    """In a fresh transaction, record money PayPal took for an unpayable order.

    The payment is `captured`, the history says so, the order (left as it is)
    carries `LATE_CAPTURE_ATTENTION` (and the amount's mismatch, if any), and
    the owner is mailed when one is set. Commits: nothing here may be lost to
    the caller's own rollback.
    """
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    _set_captured(payment, capture)
    text = LATE_CAPTURE_ATTENTION
    if capture.mismatch:
        text = f"{text}; {capture.mismatch}"
    flag_attention(db, order, text, by)
    db.add(
        _change(
            order_id,
            by,
            SalesOrderChangeKind.payment,
            after=f"{money(capture.amount)} by {capture.hint or capture.kind} "
            "(order was canceled)",
        )
    )
    if settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            f"Order #{order_id} was paid after it was canceled",
            f"PayPal took {money(capture.amount)} for order #{order_id} after it "
            f"was canceled (capture {capture.capture_id}). Refund it.\n",
        )
    db.commit()


LATE_CAPTURE_ATTENTION = "Paid on PayPal after the order was canceled: refund it"


def record_capture(
    db: Session,
    order: SalesOrder,
    payment: Payment,
    paypal_order: Mapping[str, Any],
    by: User | None,
    *,
    mail: bool = True,
) -> None:
    """Write down a completed PayPal capture. Commits, through `change_status`.

    Idempotent: a payment already `captured` is left alone (and nothing is
    committed), so the capture route, the sweeper and the webhook may each
    report the same capture. The payment row is re-read under its lock first
    for that reason.

    Records the capture id, the method used and its hint, writes the
    `payment` history row, keeps a vaulted method the buyer asked to save,
    queues both mails (not with `mail` False: an accepted offer's charge,
    whose caller mails each side its own words), clears
    `PENDING_CAPTURE_ATTENTION` and an offer's `unconfirmed_charge_attention`
    (each only when it is the order's whole note), and then moves the
    order to paid (by PayPal's word, `from_paypal`): `change_status` commits
    all of it together, or none of it. The method is kept in a savepoint, so
    a token another request saved at the same moment costs the token only.

    What PayPal took is compared with the order's total. Taken in dollars,
    it becomes the payment's amount, which is what may be refunded; either
    way a mismatch is recorded, never refused, and the order flagged with it
    after any note it already carries.

    When the order can no longer be paid (it was canceled while PayPal took
    the money) the money is still recorded, never dropped: the refused
    transaction is rolled back and `_record_late_capture` commits the payment
    as captured with the order flagged for a refund, then the refusal (409)
    is raised for the caller to pass on.
    """
    # The order row first, then the payment: the house lock order, which
    # `change_status` and the abandon route follow too.
    lock_order_and_payment(db, order.id, payment.id)
    if payment.status == PaymentStatus.captured:
        return
    found = _capture_of(paypal_order)
    capture_id = found.get("id")
    if not isinstance(capture_id, str) or not capture_id:
        raise ValueError("The PayPal order has no completed capture")
    source = paypal_order.get("payment_source") or {}
    kind, hint = paypal.display_hint(source)
    taken, mismatch = _taken(found, order.total_amount)
    capture = _Capture(
        capture_id, kind, hint, payment.amount if taken is None else taken, mismatch
    )
    order_id, payment_id = order.id, payment.id
    _set_captured(payment, capture)
    db.add(
        _change(
            order_id,
            by,
            SalesOrderChangeKind.payment,
            after=f"{money(capture.amount)} by {hint or kind}",
        )
    )
    clear_pending_attention(db, order)
    clear_unconfirmed_charge_attention(db, order)
    if mismatch:
        _flag_appended(db, order, mismatch, by)
    if payment.save_method:
        _keep_vaulted_quietly(db, order.customer_id, kind, source, hint)
    if mail:
        _queue_mails(db, order, hint or kind)
    db.flush()
    try:
        change_status(db, order_id, "paid", by, from_paypal=True)
    except HTTPException:
        db.rollback()
        _record_late_capture(db, order_id, payment_id, capture, by)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order was canceled; the owner will refund your payment.",
        ) from None
