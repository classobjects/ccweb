# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Paying for a shop order through PayPal: start, capture, abandon; webhooks.

Besides a checkout's own start, an order an accepted offer placed is paid
later through `pay_order` when charging the buyer's saved method was refused
(`app.buyer_offers`); capture and abandon serve both.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import buyer_offers, paypal, paypal_events, throttle
from ..config import settings
from ..deps import CurrentUser, DbSession
from ..marketplaces import sync
from ..models import Customer, Payment, PaymentStatus, SalesOrder, User
from ..models.base import utcnow
from ..order_totals import Totals
from ..order_writes import ORDER_NOT_FOUND, change_status, money
from ..paypal import PayPalError, VaultRequest
from ..schemas import CheckoutOut, CheckoutPayIn, OrderOut, PayMethodIn
from ..store_checkout import (
    DECLINED_STATUSES,
    MONEY_TAKEN_STATUSES,
    CheckoutIncomplete,
    capture_status,
    clear_pending_attention,
    incomplete_response,
    lock_order_and_payment,
    lock_order_and_payments,
    mark_capture_pending,
    note_payment,
    place_checkout_order,
    placeholder_paypal_id,
    record_capture,
    status_code_of,
)
from ._resolve import found_or_404
from .marketplaces import MarketClients
from .orders import order_out

_log = logging.getLogger(__name__)
router = APIRouter(prefix="/payments", tags=["payments"])
#: PayPal's own calls to the shop: no sign-in, PayPal's signature instead.
webhook_router = APIRouter(prefix="/paypal", tags=["payments"])

_DECLINED = "That payment method was declined. Choose another."
_COULD_NOT_START = "PayPal could not start the payment; nothing was charged"
_COULD_NOT_CAPTURE = "PayPal could not complete the payment. Try again."


def _declined(issue: str) -> JSONResponse:
    """The 422 for a refused payment.

    `INSTRUMENT_DECLINED`: the method was refused and the payment is still
    open, so the buyer may choose another. `PAYMENT_DENIED`: the capture was
    declined and the payment is closed; the next try is a new checkout.
    """
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _DECLINED, "issue": issue},
    )


@router.post("/checkout", response_model=CheckoutOut)
def start_checkout(
    payload: CheckoutPayIn,
    db: DbSession,
    user: CurrentUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> CheckoutOut | JSONResponse:
    """Place the order and open a PayPal order for it.

    Listing locks are held across the one PayPal create call (10 s at most):
    the order and the PayPal order exist together or not at all, and a
    PayPal failure rolls the stock back with them. Once both are committed,
    the item's other listings, now at quantity 0, are sent to their
    marketplaces once the answer has gone (`sync.push_for_orders_later`):
    the buyer never waits on one.
    """
    _refuse_unpayable_choice(payload)
    try:
        order = place_checkout_order(db, user, payload.items, payload.expected_total)
    except CheckoutIncomplete as incomplete:
        return incomplete_response(incomplete)
    order_id = order.id
    opened = _open_paypal_order(db, order, save_method=payload.save_method)
    sync.push_for_orders_later(background, db, [order_id], client_for=clients)
    return opened


def _refuse_unpayable_choice(payload: PayMethodIn) -> None:
    """Refuse what no payment may start with, before anything is written.

    Payments off (503), or saving a PayPal or Venmo account during a
    purchase (422).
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


def _open_paypal_order(
    db: Session, order: SalesOrder, *, save_method: bool
) -> CheckoutOut:
    """Open a PayPal order for the order's stored total, and its payment. Commits.

    The payment is written `created` under a placeholder id first, since its
    own id names the PayPal request. Whatever locks the caller holds stay
    held across the one PayPal create call; a PayPal failure rolls back the
    payment and everything else the transaction holds, then a 502.
    """
    customer = db.get_one(Customer, order.customer_id)
    order_id = order.id
    payment = Payment(
        sales_order_id=order_id,
        paypal_order_id=placeholder_paypal_id(),
        amount=order.total_amount,
        status=PaymentStatus.created,
        save_method=save_method,
    )
    db.add(payment)
    db.flush()
    vault = VaultRequest("card", customer.paypal_customer_id) if save_method else None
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


def _conflict(detail: str) -> HTTPException:
    """A 409 with the words a buyer is shown."""
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


@router.post("/orders/{order_id}/pay", response_model=CheckoutOut)
def pay_order(
    order_id: int, payload: PayMethodIn, db: DbSession, user: CurrentUser
) -> CheckoutOut:
    """Open a PayPal order to pay for an accepted offer's order, later.

    For an offer whose charge to the saved method was refused: the buyer's
    own order (404 otherwise), still `pending`, placed by an accepted offer,
    within `buyer_offers.PAY_HOURS` of the acceptance, with no payment
    captured or under way (`created`: a checkout open, a charge PayPal has
    not confirmed, or a capture it holds). Anything else is a 409 saying
    which. Judged with the order and its payments locked, held across the
    PayPal call as checkout's are. The buyer then approves at PayPal and
    `capture_checkout` takes the money.
    """
    _refuse_unpayable_choice(payload)
    _own_order(db, order_id, user)
    order, payments = lock_order_and_payments(db, order_id)
    offer = buyer_offers.accepted_offer_for_order(db, order_id)
    due = None if offer is None else buyer_offers.pay_by(offer)
    refusal: str | None = None
    if status_code_of(db, order) != "pending":
        refusal = "This order is not waiting for payment"
    elif offer is None or due is None:
        refusal = "Only an accepted offer's order is paid from here; check out instead"
    elif utcnow() >= due:
        refusal = "The time to pay this order has passed"
    elif any(p.status == PaymentStatus.created for p in payments):
        refusal = "A payment for this order is already under way"
    if refusal is not None:
        db.rollback()
        raise _conflict(refusal)
    return _open_paypal_order(db, order, save_method=payload.save_method)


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


def _close_attempt(
    db: Session,
    order_id: int,
    payment_id: int,
    user: User,
    *,
    declined: bool,
    result: Mapping[str, Any] | None = None,
) -> None:
    """Record a refused capture try, order row first, in its own transaction.

    `declined` False: PayPal refused the method; the payment stays open and
    the next try gets a new request id. True: the capture itself was declined
    or failed, and the payment is denied; a `PENDING_CAPTURE_ATTENTION` it
    left goes, so the buyer may abandon the order.
    """
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    if payment.status == PaymentStatus.created:
        if declined:
            payment.status = PaymentStatus.denied
            clear_pending_attention(db, order)
            source = (result or {}).get("payment_source") or {}
            _kind, hint = paypal.display_hint(source) if source else ("", "")
            text = (
                f"Declined: {money(payment.amount)} by {hint}" if hint else "Declined"
            )
        else:
            payment.capture_attempts += 1
            text = "Declined: choose another method"
        note_payment(db, order_id, user, text)
    db.commit()


@router.post("/checkout/{order_id}/capture", response_model=OrderOut)
def capture_checkout(
    order_id: int, db: DbSession, user: CurrentUser, response: Response
) -> OrderOut | JSONResponse:
    """Take the money for an order the buyer approved at PayPal.

    The order and payment rows are locked and judged first, and the locks are
    released before PayPal is asked. Captured twice, the second call returns
    the order as it is; PayPal answering `ORDER_ALREADY_CAPTURED` (a first
    answer lost) is read back and recorded. A capture PayPal holds as
    PENDING is a 202: the payment stays open, and the first such answer
    writes a history line and flags the order (`mark_capture_pending`), so
    it is neither canceled by hand nor lost on reload.
    """
    order = _own_order(db, order_id, user)
    payment = _latest_payment(db, order_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="No payment to capture"
        )
    for_admin = False
    payment_id = payment.id
    # Judged on the rows as locked now, order first: a payment captured since
    # the read above is returned as it is, never voided; only a payment still
    # `created` under an order no longer pending is voided. The locks are let
    # go before PayPal is asked; an order canceled meanwhile is caught by
    # `record_capture`.
    locked, payment = lock_order_and_payment(db, order_id, payment_id)
    if payment.status == PaymentStatus.captured:
        db.rollback()
        return order_out(db, order_id, for_admin=for_admin)
    if payment.status != PaymentStatus.created:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment is closed; place a new order",
        )
    if status_code_of(db, locked) != "pending":
        payment.status = PaymentStatus.voided
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order was canceled; nothing was charged.",
        )
    paypal_order_id = payment.paypal_order_id
    request_id = f"capture-{payment_id}-{payment.capture_attempts}"
    db.rollback()
    try:
        result = _capture_or_read(paypal_order_id, request_id)
    except PayPalError as error:
        if error.issue == "INSTRUMENT_DECLINED":
            # A new try must not carry the id PayPal stored this decline under.
            _close_attempt(db, order_id, payment_id, user, declined=False)
            return _declined("INSTRUMENT_DECLINED")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_COULD_NOT_CAPTURE
        ) from None
    outcome = capture_status(result)
    if outcome in DECLINED_STATUSES:
        _close_attempt(db, order_id, payment_id, user, declined=True, result=result)
        return _declined("PAYMENT_DENIED")
    if outcome not in MONEY_TAKEN_STATUSES:
        # PayPal holds it: written down once, so nobody cancels a paid order.
        if outcome == "PENDING":
            mark_capture_pending(db, order_id, payment_id, user)
        response.status_code = status.HTTP_202_ACCEPTED
        return order_out(db, order_id, for_admin=for_admin)
    try:
        record_capture(db, order, payment, result, user)
    except HTTPException:
        db.rollback()
        raise
    db.commit()
    return order_out(db, order_id, for_admin=for_admin)


def _capture_or_read(paypal_order_id: str, request_id: str) -> dict[str, Any]:
    """Capture the PayPal order; one PayPal says is captured already is read.

    `ORDER_ALREADY_CAPTURED` answers a capture whose first answer was lost:
    the money was taken, and the order as PayPal holds it says so.
    """
    client = paypal.client()
    try:
        return client.capture_order(paypal_order_id, request_id=request_id)
    except PayPalError as error:
        if error.issue != "ORDER_ALREADY_CAPTURED":
            raise
    return client.get_order(paypal_order_id)


@router.post(
    "/checkout/{order_id}/abandon",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def abandon_checkout(
    order_id: int,
    db: DbSession,
    user: CurrentUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> None:
    """Cancel the buyer's own unpaid order now, returning its stock.

    Only a `pending` order whose payments have none captured and none held
    as PENDING at PayPal: anything else is left exactly as it is, and the
    answer is the same 204. The payments are voided before the cancel, so
    `change_status` commits both together. An order an accepted offer placed
    is not canceled: only the buyer's own open checkout on it is voided, and
    it waits, within `buyer_offers.PAY_HOURS`, for the buyer to pay it from
    Orders. The shop's charge of the saved method is never voided here.
    A cancel brings the item's other listings back to 1 on their
    marketplaces once the answer has gone (`sync.push_for_orders_later`).
    """
    _own_order(db, order_id, user)
    # Locked, then judged: a capture that lands between the read and the
    # cancel must not find its order canceled under it.
    order, payments = lock_order_and_payments(db, order_id)
    open_payments = [p for p in payments if p.status != PaymentStatus.voided]
    if (
        status_code_of(db, order) != "pending"
        or not open_payments
        or any(p.status == PaymentStatus.captured for p in payments)
        or any(
            p.status == PaymentStatus.created and p.capture_pending_at is not None
            for p in open_payments
        )
    ):
        db.rollback()
        return
    if buyer_offers.accepted_offer_for_order(db, order_id) is not None:
        # An accepted offer's order stays for the buyer to pay until the
        # offer sweep cancels it: only the buyer's own open checkout closes
        # (no vault token: opened by `_open_paypal_order`). The shop's charge
        # of the saved method (a token) is the payment sweep's to settle with
        # PayPal, whatever id it has, and a refused one stays `denied`.
        for payment in open_payments:
            if (
                payment.status == PaymentStatus.created
                and payment.paypal_token_id is None
            ):
                payment.status = PaymentStatus.voided
        db.commit()
        return
    for payment in open_payments:
        payment.status = PaymentStatus.voided
    try:
        change_status(db, order_id, "canceled", user, from_paypal=True)
    except HTTPException as refusal:
        # "Anything else: 204, no change": the buyer is not shown the refusal.
        db.rollback()
        _log.warning("Abandon of order %s refused: %s", order_id, refusal.detail)
        return
    db.commit()
    sync.push_for_orders_later(background, db, [order_id], client_for=clients)


async def _webhook_body(request: Request) -> bytes | None:
    """The raw body, or None past `paypal.MAX_WEBHOOK_BODY`, read no further."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > paypal.MAX_WEBHOOK_BODY:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


@webhook_router.post("/webhook", response_class=Response)
def paypal_webhook(
    request: Request,
    db: DbSession,
    body: Annotated[bytes | None, Depends(_webhook_body)],
) -> Response:
    """Take one event from PayPal, verified by PayPal before anything is read.

    An event PayPal does not vouch for -- a bad signature, no
    `PAYPAL_WEBHOOK_ID`, a body too big or not one JSON object -- is a 400
    with nothing stored and nothing parsed. Each such failure counts against
    the caller's address (`throttle.WEBHOOK_FAILURES_BY_ADDRESS`), checked
    before PayPal is asked, so a flood of forgeries cannot make the shop call
    PayPal without end; a verified event never counts. PayPal unreachable is
    a 503 that counts nothing, and PayPal sends the event again.

    A verified event is handled once (`paypal_events.receive`) and answered
    200, even when the order refused what it said: what could be recorded
    was, the order is flagged, and PayPal must not resend it for ever. A
    failure that is not such a refusal is a 500 with nothing stored, so
    PayPal resends it. An event that arrived before the one it follows
    (`paypal_events.RetryLater`, a refund before its capture) is a 503 with
    nothing stored, for PayPal to resend once the first is recorded.
    """
    limit = throttle.WEBHOOK_FAILURES_BY_ADDRESS
    address = throttle.caller_address(request)
    stamp = limit.take(address)
    verified = False
    if body is not None:
        try:
            verified = paypal.client().verify_webhook(request.headers, body)
        except PayPalError as error:
            if error.status == 0 or error.status >= 500:
                limit.give_back(stamp, address)
                _log.warning("PayPal webhook check unavailable: %s", error)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="PayPal could not check the event",
                ) from None
            _log.warning("PayPal webhook check refused: %s", error)
    event: object = None
    if verified and body is not None:
        # PayPal's check passed only one plain JSON object (`paypal.py`);
        # parsed only now, after it.
        try:
            event = json.loads(body)
        except ValueError:
            event = None
    if not isinstance(event, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Event not verified"
        )
    limit.give_back(stamp, address)
    try:
        paypal_events.receive(db, event)
    except paypal_events.RetryLater as early:
        db.rollback()
        _log.info("PayPal event held for a resend: %s", early)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Not ready for this event; send it again",
        ) from None
    except Exception:
        db.rollback()
        raise
    return Response(status_code=status.HTTP_200_OK)
