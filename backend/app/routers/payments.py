"""Paying for a shop order through PayPal: start, capture, abandon."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import paypal
from ..config import settings
from ..deps import CurrentUser, DbSession
from ..models import Customer, Payment, PaymentStatus, SalesOrder, User
from ..order_totals import Totals
from ..order_writes import ORDER_NOT_FOUND, change_status, customer_for_user
from ..paypal import PayPalError, VaultRequest
from ..schemas import CheckoutOut, CheckoutPayIn, OrderOut
from ..store_checkout import (
    CheckoutIncomplete,
    capture_status,
    incomplete_response,
    place_checkout_order,
    record_capture,
    status_code_of,
)
from ._resolve import found_or_404
from .orders import order_out

router = APIRouter(prefix="/payments", tags=["payments"])

_DECLINED = "That payment method was declined. Choose another."
_COULD_NOT_START = "PayPal could not start the payment; nothing was charged"
_COULD_NOT_CAPTURE = "PayPal could not complete the payment. Try again."
_DECLINED_STATUSES = frozenset({"DECLINED", "FAILED"})
#: Until PayPal names the order, the payment row holds a placeholder: its own
#: id is the PayPal request id, so it must exist before PayPal is asked.
_PLACEHOLDER = "pending-"


def _declined() -> JSONResponse:
    """The 422 for a payment method PayPal refused."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _DECLINED, "issue": "INSTRUMENT_DECLINED"},
    )


@router.post("/checkout", response_model=CheckoutOut)
def start_checkout(
    payload: CheckoutPayIn, db: DbSession, user: CurrentUser
) -> CheckoutOut | JSONResponse:
    """Place the order and open a PayPal order for it.

    Listing locks are held across the one PayPal create call (10 s at most):
    the order and the PayPal order exist together or not at all, and a
    PayPal failure rolls the stock back with them.
    """
    if not settings.payments_on:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payments are not set up",
        )
    if payload.save_method and payload.method != "card":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Save PayPal or Venmo from your Account page",
        )
    try:
        order = place_checkout_order(db, user, payload.items, payload.expected_total)
    except CheckoutIncomplete as incomplete:
        return incomplete_response(incomplete)
    customer = customer_for_user(db, user)
    order_id = order.id
    payment = Payment(
        sales_order_id=order_id,
        paypal_order_id=f"{_PLACEHOLDER}{uuid4().hex}",
        amount=order.total_amount,
        status=PaymentStatus.created,
        save_method=payload.save_method,
    )
    db.add(payment)
    db.flush()
    vault = (
        VaultRequest("card", customer.paypal_customer_id)
        if payload.save_method
        else None
    )
    try:
        created = paypal.client().create_order(
            request_id=f"order-{payment.id}",
            total=Totals(
                order.subtotal_amount,
                order.shipping_amount,
                order.tax_amount,
                order.total_amount,
            ),
            reference=f"ccweb-{order_id}",
            vault=vault,
        )
        paypal_order_id = created["id"]
        if not isinstance(paypal_order_id, str):
            raise PayPalError("PayPal named no order", status=0)
    except (PayPalError, KeyError):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_COULD_NOT_START
        ) from None
    payment.paypal_order_id = paypal_order_id
    db.commit()
    return CheckoutOut(order_id=order_id, paypal_order_id=paypal_order_id)


def _own_order(db: Session, order_id: int, user: User) -> SalesOrder:
    """The buyer's own order; anyone else's is a 404, as a missing one is."""
    order = found_or_404(db.get(SalesOrder, order_id), ORDER_NOT_FOUND)
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    if customer is None or order.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=ORDER_NOT_FOUND
        )
    return order


def _latest_payment(db: Session, order_id: int) -> Payment | None:
    """The order's newest payment."""
    return db.scalar(
        select(Payment)
        .where(Payment.sales_order_id == order_id)
        .order_by(Payment.id.desc())
        .limit(1)
    )


@router.post("/checkout/{order_id}/capture", response_model=OrderOut)
def capture_checkout(
    order_id: int, db: DbSession, user: CurrentUser, response: Response
) -> OrderOut | JSONResponse:
    """Take the money for an order the buyer approved at PayPal.

    PayPal is asked before any order row is locked. Captured twice, the second
    call returns the order as it is. A capture PayPal reports as pending is a
    202: nothing is recorded yet.
    """
    order = _own_order(db, order_id, user)
    payment = _latest_payment(db, order_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="No payment to capture"
        )
    for_admin = False
    if payment.status == PaymentStatus.captured:
        return order_out(db, order_id, for_admin=for_admin)
    if payment.status != PaymentStatus.created:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment is closed; place a new order",
        )
    # Judged on the locked row, and the lock let go before PayPal is asked: an
    # order canceled meanwhile is caught by `record_capture`.
    locked = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    if status_code_of(db, locked) != "pending":
        payment.status = PaymentStatus.voided
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order was canceled; nothing was charged.",
        )
    db.rollback()
    try:
        result = paypal.client().capture_order(
            payment.paypal_order_id, request_id=f"capture-{payment.id}"
        )
    except PayPalError as error:
        if error.issue == "INSTRUMENT_DECLINED":
            return _declined()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_COULD_NOT_CAPTURE
        ) from None
    outcome = capture_status(result)
    if outcome in _DECLINED_STATUSES:
        payment.status = PaymentStatus.denied
        db.commit()
        return _declined()
    if outcome != "COMPLETED":
        response.status_code = status.HTTP_202_ACCEPTED
        return order_out(db, order_id, for_admin=for_admin)
    try:
        record_capture(db, order, payment, result, user)
    except HTTPException:
        db.rollback()
        raise
    db.commit()
    return order_out(db, order_id, for_admin=for_admin)


@router.post(
    "/checkout/{order_id}/abandon",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def abandon_checkout(order_id: int, db: DbSession, user: CurrentUser) -> None:
    """Cancel the buyer's own unpaid order now, returning its stock.

    Only a `pending` order whose payments have none captured: anything else
    is left exactly as it is, and the answer is the same 204.
    """
    _own_order(db, order_id, user)
    # Locked, then judged: a capture that lands between the read and the
    # cancel must not find its order canceled under it.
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
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    open_payments = [p for p in payments if p.status != PaymentStatus.voided]
    if (
        status_code_of(db, order) != "pending"
        or not open_payments
        or any(p.status == PaymentStatus.captured for p in payments)
    ):
        db.rollback()
        return
    try:
        change_status(db, order_id, "canceled", user, from_paypal=True)
    except HTTPException:
        db.rollback()
        raise
    for payment in open_payments:
        payment.status = PaymentStatus.voided
    db.commit()
