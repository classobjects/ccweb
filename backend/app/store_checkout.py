# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Shop checkout: placing an order, and recording what PayPal captured for it.

`place_checkout_order` is the one place a buyer's cart becomes a pending
order; the unpaid route (`routers.orders`) and the PayPal route
(`routers.payments`) both use it. `record_capture` is the one place a
captured payment is written down; the capture route, the sweeper and the
webhook all use it, so none of them can record one differently.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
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
from .order_writes import (
    Line,
    _change,
    change_status,
    customer_for_user,
    money,
    place_order,
    refuse_too_many_pending,
)
from .schemas import OrderLineIn

_VAULTED = "VAULTED"
#: Capture statuses meaning PayPal refused the money.
DECLINED_STATUSES = frozenset({"DECLINED", "FAILED"})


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
    many unpaid orders, a listing gone or repriced, too little stock, or a
    total other than the one the buyer was shown.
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

    Every capture of every purchase unit is looked at: a COMPLETED one wins
    (money taken, whatever attempts came before it); otherwise the last one
    listed, the most recent attempt.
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
        if capture.get("status") == "COMPLETED":
            return capture
    return captures[-1] if captures else {}


def capture_status(paypal_order: Mapping[str, Any]) -> str | None:
    """`COMPLETED`, `DECLINED`, `FAILED`, `PENDING`...: the capture's status."""
    value = _capture_of(paypal_order).get("status")
    return value if isinstance(value, str) else None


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


def _queue_mails(db: Session, order: SalesOrder, hint: str) -> None:
    """The buyer's receipt, and a notice to the shop's owner when one is set."""
    figures = (
        f"Items: {money(order.subtotal_amount)}\n"
        f"Shipping: {money(order.shipping_amount)}\n"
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


def note_payment(db: Session, order_id: int, by: User | None, text: str) -> None:
    """Add a `payment` line to the order's history."""
    db.add(_change(order_id, by, SalesOrderChangeKind.payment, after=text))


def _record_late_capture(
    db: Session,
    order_id: int,
    payment_id: int,
    capture_id: str,
    kind: str,
    hint: str,
    amount: Decimal,
    by: User | None,
) -> None:
    """In a fresh transaction, record money PayPal took for an unpayable order.

    The payment is `captured`, the history says so, the order (left as it is)
    carries an `attention` note, and the owner is mailed when one is set.
    Commits: nothing here may be lost to the caller's own rollback.
    """
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    payment.capture_id = capture_id
    payment.method = PaymentMethodKind(kind)
    payment.display_hint = hint[:64] or None
    payment.status = PaymentStatus.captured
    payment.captured_at = utcnow()
    order.attention = LATE_CAPTURE_ATTENTION
    db.add(
        _change(
            order_id,
            by,
            SalesOrderChangeKind.payment,
            after=f"{money(amount)} by {hint or kind} (order was canceled)",
        )
    )
    if settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            f"Order #{order_id} was paid after it was canceled",
            f"PayPal took {money(amount)} for order #{order_id} after it was "
            f"canceled (capture {capture_id}). Refund it.\n",
        )
    db.commit()


LATE_CAPTURE_ATTENTION = "Paid on PayPal after the order was canceled: refund it"


def record_capture(
    db: Session,
    order: SalesOrder,
    payment: Payment,
    paypal_order: Mapping[str, Any],
    by: User | None,
) -> None:
    """Write down a completed PayPal capture. Flushes; never commits.

    Idempotent: a payment already `captured` is left alone, so the capture
    route, the sweeper and the webhook may each report the same capture. The
    payment row is re-read under its lock first for that reason. Records the
    capture id, the method used and its hint, moves the order to paid (by
    PayPal's word, `from_paypal`), writes the `payment` history row, keeps a
    vaulted method the buyer asked to save, and queues both mails.

    The caller commits. When the order can no longer be paid (it was canceled
    while PayPal took the money) the money is still recorded, never dropped:
    the failed transaction is rolled back and `_record_late_capture` commits
    the payment as captured with the order flagged for a refund, then the
    refusal (409) is raised for the caller to pass on.
    """
    # The order row first, then the payment: the house lock order, which
    # `change_status` and the abandon route follow too.
    lock_order_and_payment(db, order.id, payment.id)
    if payment.status == PaymentStatus.captured:
        return
    capture_id = _capture_of(paypal_order).get("id")
    if not isinstance(capture_id, str) or not capture_id:
        raise ValueError("The PayPal order has no completed capture")
    source = paypal_order.get("payment_source") or {}
    kind, hint = paypal.display_hint(source)
    order_id, payment_id = order.id, payment.id
    amount = payment.amount
    payment.capture_id = capture_id
    payment.method = PaymentMethodKind(kind)
    payment.display_hint = hint[:64] or None
    payment.status = PaymentStatus.captured
    payment.captured_at = utcnow()
    db.flush()
    try:
        change_status(db, order_id, "paid", by, from_paypal=True)
    except HTTPException:
        db.rollback()
        _record_late_capture(
            db, order_id, payment_id, capture_id, kind, hint, amount, by
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order was canceled; the owner will refund your payment.",
        ) from None
    db.add(
        _change(
            order.id,
            by,
            SalesOrderChangeKind.payment,
            after=f"{money(payment.amount)} by {hint or kind}",
        )
    )
    if payment.save_method:
        customer = db.get_one(Customer, order.customer_id)
        _keep_vaulted_method(db, customer, kind, source, hint)
    _queue_mails(db, order, hint or kind)
    db.flush()
