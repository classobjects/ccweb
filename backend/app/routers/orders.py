# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Purchase flow. Customers create and read their own orders; admins see all.

Orders reference `listing`, which references `inventory_item` -- one foreign
key chain to either a coin or a banknote. That chain is what keeping a single
inventory table buys: with split coin/currency tables every order line would
need two nullable foreign keys and a constraint saying exactly one is set.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, cast

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from .. import paypal
from ..account_state import missing_for_checkout, ship_to_out, us_ship_to
from ..buyer_offers import charge_pending_orders, pay_by_order
from ..clock import local_today
from ..config import settings
from ..deps import AdminUser, CurrentUser, DbSession
from ..listing_prices import price_in_effect
from ..marketplaces import sync
from ..models import (
    Address,
    Customer,
    Listing,
    ListingStatus,
    Payment,
    PaymentRefundSource,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderItem,
    SalesOrderStatus,
    User,
    UserRole,
)
from ..order_totals import too_large_to_cover
from ..order_writes import (
    ORDER_NOT_FOUND,
    Line,
    change_status,
    clear_attention,
    money,
    paid_with_by_order,
    payment_adjustment_due,
    pending_capture_order_ids,
    refuse_unplaceable_in_shop,
    revise_order,
    totals_for,
)
from ..paypal import PayPalError
from ..paypal_events import (
    count_refund_attempt,
    record_refund,
    refund_differs,
    refund_request_id,
    refundable,
)
from ..schemas import (
    AttentionClear,
    OrderChangeOut,
    OrderCreate,
    OrderOut,
    OrderRevision,
    OrderStatusUpdate,
    PaymentDisputeOut,
    PaymentOut,
    PaymentRefundOut,
    QuoteOut,
    RefundIn,
    RefundOut,
)
from ..store_checkout import (
    CheckoutIncomplete,
    incomplete_response,
    lock_order_and_payment,
    paypal_amount,
    place_checkout_order,
)
from ._paging import DEFAULT_LIMIT, TOTAL_HEADER, Limit, Offset, page
from ._resolve import found_or_404, get_or_404, get_or_422
from ._tx import commit
from .marketplaces import MarketClients

_log = logging.getLogger(__name__)
router = APIRouter(prefix="/orders", tags=["orders"])

#: The refund statuses PayPal answers with for a refund it has made, and
#: for one it has refused.
_REFUND_MADE = frozenset({"COMPLETED", "PENDING"})
_REFUND_REFUSED = frozenset({"FAILED", "CANCELLED"})
_REFUND_NOT_MADE = "PayPal did not make the refund; nothing was refunded"
_REFUND_UNKNOWN = (
    "PayPal did not answer; the refund may have been made. "
    "Reload the order before trying again."
)
#: The only 4xx answers that say for certain no refund was made: anything
#: else (a 409, a 429, a 401 after the token retry, a request id still in
#: use) may stand for a refund PayPal is still making or has made.
_DEFINITE_REFUSAL_STATUSES = frozenset({400, 403, 422})
_UNCERTAIN_ISSUES = ("REQUEST_ID", "IN_PROGRESS")


def _definite_refusal(error: PayPalError) -> bool:
    """Whether a PayPal error says for certain that no refund was made."""
    issue = error.issue or ""
    return error.status in _DEFINITE_REFUSAL_STATUSES and not any(
        word in issue for word in _UNCERTAIN_ISSUES
    )


def _earlier_refund(amount: Decimal) -> str:
    """The note for a refund PayPal answered with that was already recorded."""
    return (
        f"Already recorded from PayPal's notification: {money(amount)}; "
        "nothing new was refunded."
    )


_ORDER_NOT_FOUND = ORDER_NOT_FOUND


def _sold_as(line: SalesOrderItem) -> str:
    """What the line sold, as it was called then; today's name for older lines.

    **The offer's own wording first**, which is what the buyer was reading
    when they bought it. `routers.catalog.to_catalog_item` shows
    `listing.title or <the subject's own title>` in the shop, and this line
    is the same purchase seen afterwards: the two disagreeing means a buyer
    is shown one name on the page and another on their order.

    For a lot the difference is not cosmetic. `sales_lot.title` is the
    group's working name, chosen for the office -- the catalog deliberately
    keeps it out of the shop, which
    `test_a_lot_entry_shows_the_offer_wording_not_the_lots` pins -- so the
    listing wording sitting beside it in the same snapshot is preferred.

    Falling back rather than choosing: an offer made with no wording of its
    own (`listing.title` is `""` by default) is named by what it sold, which
    for a lot line is the lot's title, because a lot snapshot has no `item`
    at all (`sale_snapshot`, version 2).
    """
    snapshot = line.item_snapshot or {}
    if not isinstance(snapshot, dict):
        snapshot = {}
    offered = snapshot.get("listing")
    offered_as = offered.get("title") if isinstance(offered, dict) else None
    if offered_as:
        return str(offered_as)
    item = snapshot.get("item")
    title = item.get("source_title") if isinstance(item, dict) else None
    if title:
        return str(title)
    lot = snapshot.get("lot")
    lot_title = lot.get("title") if isinstance(lot, dict) else None
    if lot_title:
        return str(lot_title)
    # A line whose snapshot predates lots and carries no title: fall back to
    # the listing, whose own title covers both shapes.
    return _listing_title(line.listing) or f"Listing #{line.listing_id}"


def _listing_title(listing: Listing | None) -> str | None:
    """A listing's name for a person: its item's title, or its lot's.

    Either shape, because a lot listing has no item: `list_order_changes`
    below builds its history rows from this, and `_sold_as` falls back to it.
    """
    if listing is None:
        return None
    item = listing.inventory_item
    if item is not None:
        return item.source_title
    lot = listing.sales_lot
    return lot.title if lot is not None else None


def _order_out(
    db: Session,
    order: SalesOrder,
    status_code: str,
    *,
    for_admin: bool,
    with_snapshot: bool = True,
    address: Address | None = None,
    paid_with: str | None = None,
    payments: list[PaymentOut] | None = None,
    payment_pending: bool = False,
    pay_by: datetime | None = None,
    charge_pending: bool = False,
) -> OrderOut:
    """Build the API view of one order.

    `notes` (an administrator's internal remark) and `placed_by_email` (a
    staff address) are admin-only: a shopper's own order view carries
    neither, even though both fields stay in the response shape for every
    caller. Each line's `snapshot` is admin-only too, and is left out of a
    list (`with_snapshot=False`): it is the whole item as sold, and a page
    of orders would carry one per line. `GET /orders/{id}` carries it.
    `address` is the row `order.shipping_address_id` names, read by the caller.
    `paid_with` is what a captured payment was made with, None when the order
    has none, read by the caller (`paid_with_by_order`, once for a page).
    `attention` and `payments` (`payments_by_order`) are admin-only too: a
    shopper's view carries no note and no payment block.
    `payment_pending` (`pending_capture_order_ids`), `pay_by`
    (`buyer_offers.pay_by_order`) and `charge_pending`
    (`buyer_offers.charge_pending_orders`) are for everyone.
    """
    placed_by_email: str | None = None
    if for_admin and order.placed_by:
        placed_by_email = order.placed_by.email
    return OrderOut(
        id=order.id,
        customer_id=order.customer_id,
        customer_name=order.customer.display_name,
        customer_email=order.customer.email,
        sales_venue_code=order.sales_venue.code,
        sales_venue_name=order.sales_venue.name,
        status=status_code,
        total_amount=order.total_amount,
        subtotal_amount=order.subtotal_amount,
        shipping_amount=order.shipping_amount,
        insurance_amount=order.insurance_amount,
        tax_amount=order.tax_amount,
        shipping_address=None if address is None else ship_to_out(db, address),
        placed_at=order.placed_at,
        items=[
            {
                "id": line.id,
                "listing_id": line.listing_id,
                "title": _sold_as(line),
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "snapshot": line.item_snapshot if for_admin and with_snapshot else None,
                "listing_ended": line.listing is not None
                and line.listing.status is ListingStatus.ended,
            }
            for line in order.items
        ],
        version=order.version,
        notes=order.notes if for_admin else None,
        placed_by_email=placed_by_email,
        payment_adjustment_due=payment_adjustment_due(status_code, order.changes),
        paid_by_paypal=paid_with is not None,
        paid_with=paid_with,
        attention=order.attention if for_admin else None,
        payments=payments if for_admin and payments else [],
        payment_pending=payment_pending,
        pay_by=pay_by,
        charge_pending=charge_pending,
    )


def payments_by_order(
    db: Session, order_ids: Sequence[int]
) -> dict[int, list[PaymentOut]]:
    """Each order's captured, denied or pending payments with refunds and disputes.

    One query for the page. A payment only made out, or voided, never
    reached the buyer's money and is left out; one made out whose capture
    PayPal holds as PENDING (`capture_pending_at`) is in, `pending`.
    """
    if not order_ids:
        return {}
    rows = db.scalars(
        select(Payment)
        .where(
            Payment.sales_order_id.in_(list(order_ids)),
            or_(
                Payment.status.in_([PaymentStatus.captured, PaymentStatus.denied]),
                and_(
                    Payment.status == PaymentStatus.created,
                    Payment.capture_pending_at.is_not(None),
                ),
            ),
        )
        .options(selectinload(Payment.refunds), selectinload(Payment.disputes))
        .order_by(Payment.id)
    ).all()
    found: dict[int, list[PaymentOut]] = {}
    for payment in rows:
        found.setdefault(payment.sales_order_id, []).append(
            PaymentOut(
                method=payment.method.value if payment.method else None,
                display_hint=payment.display_hint,
                amount=payment.amount,
                status=payment.status.value,
                captured_at=payment.captured_at,
                refunds=[
                    PaymentRefundOut(
                        amount=r.amount,
                        source=r.source.value,
                        refunded_at=r.refunded_at,
                    )
                    for r in payment.refunds
                ],
                disputes=[
                    PaymentDisputeOut(
                        reason=d.reason,
                        status=d.status,
                        opened_at=d.opened_at,
                        resolved_at=d.resolved_at,
                    )
                    for d in payment.disputes
                ],
                refundable=payment.refundable,
                pending=payment.status == PaymentStatus.created,
            )
        )
    return found


#: What `_order_out` reads, loaded up front: a page of orders would otherwise
#: cost a query per order for its customer and two per line for its title.
_ORDER_DETAIL = (
    selectinload(SalesOrder.customer),
    selectinload(SalesOrder.sales_venue),
    selectinload(SalesOrder.items)
    .selectinload(SalesOrderItem.listing)
    .selectinload(Listing.inventory_item),
    # A lot line is titled by its lot (`_sold_as`).
    selectinload(SalesOrder.items)
    .selectinload(SalesOrderItem.listing)
    .selectinload(Listing.sales_lot),
    selectinload(SalesOrder.placed_by),
    selectinload(SalesOrder.changes),
)


def _status_code(db: Session, order: SalesOrder) -> str:
    """The code of the order's status."""
    # `get_one`: a status id naming no row is a broken database, not `pending`.
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def _load(db: Session, order_id: int) -> SalesOrder | None:
    """The order with everything its detail view shows loaded, or None."""
    return db.scalar(
        select(SalesOrder).where(SalesOrder.id == order_id).options(*_ORDER_DETAIL)
    )


def _addresses(db: Session, orders: Sequence[SalesOrder]) -> dict[int, Address]:
    """The shipping addresses these orders were priced for, by address id."""
    ids = {o.shipping_address_id for o in orders if o.shipping_address_id is not None}
    if not ids:
        return {}
    return {
        a.id: a for a in db.scalars(select(Address).where(Address.id.in_(sorted(ids))))
    }


def _shipped_to(order: SalesOrder, addresses: dict[int, Address]) -> Address | None:
    """The address `order` was priced for, from `_addresses`' answer."""
    if order.shipping_address_id is None:
        return None
    address = addresses.get(order.shipping_address_id)
    # Only the order's own customer's address: whatever the row says, an
    # order never shows another customer's.
    if address is None or address.customer_id != order.customer_id:
        return None
    return address


def order_out(db: Session, order_id: int, *, for_admin: bool) -> OrderOut:
    """One order, freshly loaded, as the API returns it."""
    db.expire_all()
    order = _load(db, order_id)
    order = found_or_404(order, _ORDER_NOT_FOUND)
    return _order_out(
        db,
        order,
        _status_code(db, order),
        for_admin=for_admin,
        address=_shipped_to(order, _addresses(db, [order])),
        paid_with=paid_with_by_order(db, [order.id]).get(order.id),
        payments=payments_by_order(db, [order.id]).get(order.id) if for_admin else None,
        payment_pending=bool(pending_capture_order_ids(db, [order.id])),
        pay_by=pay_by_order(db, [order.id]).get(order.id),
        charge_pending=bool(charge_pending_orders(db, [order.id])),
    )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=OrderOut)
def create_order(
    payload: OrderCreate,
    db: DbSession,
    user: CurrentUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> OrderOut | JSONResponse:
    """Place an order, decrementing availability atomically.

    Routes through `order_writes.place_order`, which locks listings with
    SELECT ... FOR UPDATE and takes them in a stable id order, so two
    concurrent buyers can neither oversell the same listing nor deadlock
    against each other. This is verified by tests that drive the handler from
    real threads -- a test that serializes its requests would pass even with
    the lock removed.

    A customer already holding `order_writes.MAX_PENDING_ORDERS` unpaid
    orders is refused another, 409. Only here: an order a manager places on
    a customer's behalf (`routers.customers`) is not capped.

    A line's `expected_price`, when sent, is the price the buyer was shown;
    a listing repriced since is refused, 409, rather than charged unseen.
    The same holds for the order's `expected_total`.

    The item's other listings drop to quantity 0 with the store's, and are
    sent to their marketplaces once the answer has gone
    (`app.marketplaces.sync.push_for_orders_later`): the buyer never waits
    on one, and it never fails the order.
    """
    # With payments on, a shopper pays through PayPal (`routers.payments`); an
    # unpaid order is only for a manager placing one in the console.
    if settings.payments_on and user.role is not UserRole.manager:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Pay at checkout with PayPal"
        )
    try:
        order = place_checkout_order(db, user, payload.items, payload.expected_total)
    except CheckoutIncomplete as incomplete:
        return incomplete_response(incomplete)
    db.commit()
    sync.push_for_orders_later(background, db, [order.id], client_for=clients)
    return order_out(db, order.id, for_admin=user.role is UserRole.manager)


@router.post("/quote")
def quote(payload: OrderCreate, db: DbSession, user: CurrentUser) -> QuoteOut:
    """What this cart would cost the signed-in buyer, and what their account lacks.

    Priced as checkout prices it -- the same `order_writes.totals_for`, the
    buyer's own US address, the listings' prices in effect today -- but
    nothing is locked or written. With no address yet, shipping is shown and
    tax is not.
    """
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    ship_to = us_ship_to(db, customer) if customer is not None else None
    ids = {line.listing_id for line in payload.items}
    listings = {
        row.id: row for row in db.scalars(select(Listing).where(Listing.id.in_(ids)))
    }
    unknown = sorted(ids - set(listings))
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown listing id(s): {unknown}",
        )
    # The refusals checkout makes, in its order, so a quote cannot be used to
    # read the price of a listing the shop would not sell.
    today = local_today()
    for line in sorted(payload.items, key=lambda line: line.listing_id):
        refuse_unplaceable_in_shop(
            db,
            listings[line.listing_id],
            Line(line.listing_id, line.quantity, expected_price=line.expected_price),
            today=today,
        )
    totals = totals_for(
        db,
        [
            (
                listings[line.listing_id],
                price_in_effect(listings[line.listing_id], today) * line.quantity,
            )
            for line in payload.items
        ],
        None if ship_to is None else ship_to.region,
    )
    if too_large := too_large_to_cover(totals.subtotal):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=too_large)
    return QuoteOut(
        subtotal=totals.subtotal,
        shipping=totals.shipping,
        insurance=totals.insurance,
        tax=totals.tax,
        total=totals.total,
        missing=cast("list", missing_for_checkout(db, user)),
    )


def _status_id(db: Session, code: str) -> int:
    """The id of an order status, for a filter. An unknown code is a 422.

    A retired status is still found: filtering by one is how its old orders
    are read, which choosing it for an order would not be.
    """
    found = db.scalar(select(SalesOrderStatus.id).where(SalesOrderStatus.code == code))
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown status: {code!r}",
        )
    return found


@router.get("")
def list_orders(
    db: DbSession,
    user: CurrentUser,
    response: Response,
    mine: bool = False,
    wanted_status: Annotated[
        str | None, Query(alias="status", description="One order status code")
    ] = None,
    limit: Limit = DEFAULT_LIMIT,
    offset: Offset = 0,
    attention: Annotated[
        bool, Query(description="Only orders carrying an attention note")
    ] = False,
) -> list[OrderOut]:
    """Customers see their own orders; administrators see every order.

    `mine=true` is the caller's own orders whatever their role. The shop's
    "Your orders" page asks for it: an administrator browsing the shop is a
    customer there, and everyone's orders belong in the console.

    Newest first, one page at a time (`limit`, `offset`), with how many
    match in the `X-Total-Count` header; `status` narrows to one status, and
    `attention=true` to the orders carrying an attention note (an
    administrator's filter; a buyer's list ignores it, so it cannot reveal
    whether an order carries one).
    Lines carry no `snapshot` here -- `GET /orders/{id}` does.
    """
    is_admin = user.role is UserRole.manager
    stmt = select(SalesOrder)
    if attention and is_admin:
        stmt = stmt.where(SalesOrder.attention.is_not(None))
    if wanted_status is not None:
        stmt = stmt.where(
            SalesOrder.sales_order_status_id == _status_id(db, wanted_status)
        )
    if mine or not is_admin:
        customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
        if customer is None:
            response.headers[TOTAL_HEADER] = "0"
            return []
        stmt = stmt.where(SalesOrder.customer_id == customer.id)

    paged = page(db, stmt, response, limit=limit, offset=offset)
    orders = list(
        db.scalars(paged.options(*_ORDER_DETAIL).order_by(SalesOrder.id.desc())).all()
    )
    addresses = _addresses(db, orders)
    paid_with = paid_with_by_order(db, [o.id for o in orders])
    payments = payments_by_order(db, [o.id for o in orders]) if is_admin else {}
    pending = pending_capture_order_ids(db, [o.id for o in orders])
    pay_by = pay_by_order(db, [o.id for o in orders])
    charge_pending = charge_pending_orders(db, [o.id for o in orders])
    return [
        _order_out(
            db,
            order,
            _status_code(db, order),
            for_admin=is_admin,
            with_snapshot=False,
            address=_shipped_to(order, addresses),
            paid_with=paid_with.get(order.id),
            payments=payments.get(order.id),
            payment_pending=order.id in pending,
            pay_by=pay_by.get(order.id),
            charge_pending=order.id in charge_pending,
        )
        for order in orders
    ]


def _visible_or_404(db: Session, order_id: int, user: User) -> SalesOrder:
    """The order, if this user may see it: a manager any, a customer their own.

    An order that is someone else's answers 404, the same as one that does
    not exist.
    """
    order = _load(db, order_id)
    order = found_or_404(order, _ORDER_NOT_FOUND)
    if user.role is not UserRole.manager:
        customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
        # 404 rather than 403 so ids of other customers' orders do not leak.
        if customer is None or order.customer_id != customer.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=_ORDER_NOT_FOUND
            )
    return order


@router.get("/{order_id}")
def get_order(order_id: int, db: DbSession, user: CurrentUser) -> OrderOut:
    """One order. A customer sees only their own; an administrator sees any."""
    order = _visible_or_404(db, order_id, user)
    return _order_out(
        db,
        order,
        _status_code(db, order),
        for_admin=user.role is UserRole.manager,
        address=_shipped_to(order, _addresses(db, [order])),
        paid_with=paid_with_by_order(db, [order.id]).get(order.id),
        payments=(
            payments_by_order(db, [order.id]).get(order.id)
            if user.role is UserRole.manager
            else None
        ),
        payment_pending=bool(pending_capture_order_ids(db, [order.id])),
        pay_by=pay_by_order(db, [order.id]).get(order.id),
        charge_pending=bool(charge_pending_orders(db, [order.id])),
    )


@router.get("/{order_id}/changes")
def list_order_changes(
    order_id: int, db: DbSession, _admin: AdminUser
) -> list[OrderChangeOut]:
    """An order's history, newest first."""
    get_or_404(db, SalesOrder, order_id, _ORDER_NOT_FOUND)
    rows = db.scalars(
        select(SalesOrderChange)
        .where(SalesOrderChange.sales_order_id == order_id)
        .options(
            selectinload(SalesOrderChange.changed_by),
            selectinload(SalesOrderChange.listing).selectinload(Listing.inventory_item),
            selectinload(SalesOrderChange.listing).selectinload(Listing.sales_lot),
        )
        .order_by(SalesOrderChange.id.desc())
    ).all()
    return [
        OrderChangeOut(
            id=row.id,
            changed_at=row.changed_at,
            changed_by_email=row.changed_by.email if row.changed_by else None,
            change=row.change.value,
            listing_id=row.listing_id,
            listing_title=_listing_title(row.listing),
            from_value=row.from_value,
            to_value=row.to_value,
        )
        for row in rows
    ]


@router.patch("/{order_id}")
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: DbSession,
    admin: AdminUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> OrderOut:
    """Advance an order. Canceling or refunding an unshipped one returns its stock.

    An **unshipped** order whose listing has already ended cannot be
    canceled or refunded -- a sale recorded from an outside platform, or a
    lot bought in the shop -- because there is nothing to return the stock to
    (`_no_stock_to_return`). Once it has shipped, either returns no stock and
    so strands nothing -- and "has shipped" is read from its history
    (`order_writes.ever_shipped`), so setting the status back does not change the
    answer. An order refunded before it shipped, like a canceled
    one, cannot be moved on: its stock is back on sale.

    Locks and re-reads the `sales_order` row -- order first, listings second
    (inside `return_stock`), the same sequence `revise_order` uses -- so the
    two routes can never deadlock waiting on each other's locks. The
    `version` sent must be the locked row's, or the change is a 409.

    Stock returned brings the item's other listings back to 1, sent to
    their marketplaces once the answer has gone
    (`sync.push_for_orders_later`).
    """
    change_status(db, order_id, payload.status, admin, version=payload.version)
    sync.push_for_orders_later(background, db, [order_id], client_for=clients)
    return order_out(db, order_id, for_admin=True)


@router.patch("/{order_id}/attention")
def mark_attention_handled(
    order_id: int, payload: AttentionClear, db: DbSession, admin: AdminUser
) -> OrderOut:
    """Mark an order's attention note handled, with an `attention` history row.

    The row is read locked, so the `version` sent is judged on the order as it
    stands: a mismatch is a 409. An order with no note is a 422, nothing to
    clear. The history row runs from the old text to none.
    """
    order = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if order is None:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=_ORDER_NOT_FOUND)
    if payload.version != order.version:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order #{order_id} was changed by someone else (you have "
            f"version {payload.version}, current is {order.version}). Reload "
            "and try again.",
        )
    if order.attention is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Order #{order_id} has nothing to mark handled",
        )
    clear_attention(db, order, admin)
    commit(db, f"Order #{order_id} was changed while saving. Reload and retry.")
    return order_out(db, order_id, for_admin=True)


@router.put("/{order_id}")
def revise(
    order_id: int,
    payload: OrderRevision,
    db: DbSession,
    admin: AdminUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> OrderOut:
    """Replace an order's lines, prices, customer and notes, all or nothing.

    Stock the revision takes or returns moves the item's other listings with
    it; they are sent to their marketplaces once the answer has gone, for
    the lines before and after (`sync.push_for_orders_later`).
    """
    order = _load(db, order_id)
    order = found_or_404(order, _ORDER_NOT_FOUND)
    customer = get_or_422(db, Customer, payload.customer_id, "No such customer")
    if customer.erased_at is not None and customer.id != order.customer_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This customer's data was deleted.",
        )
    earlier = sync.order_listing_ids(db, [order_id])
    revise_order(
        db,
        order,
        customer=customer,
        lines=[Line(i.listing_id, i.quantity, i.unit_price) for i in payload.items],
        notes=payload.notes,
        version=payload.version,
        by=admin,
    )
    commit(db, f"Order #{order_id} was changed while saving. Reload and retry.")
    sync.push_for_orders_later(
        background, db, [order_id], client_for=clients, also=earlier
    )
    return order_out(db, order_id, for_admin=True)


def _refundable_payment(
    db: Session, order_id: int, version: int, wanted: Decimal | None
) -> tuple[int, str, Decimal, int]:
    """Judge a refund on the locked order and payment, then let the locks go.

    Returns the payment id, the capture id, the amount and the attempt index
    its request id carries (`paypal_events.refund_request_id`). The order row,
    then the
    payment row, are locked; `version` is the order's, or a 409. The locks
    are released before returning, whatever the outcome, so PayPal is never
    asked while they are held.
    """
    payment_id = db.scalar(
        select(Payment.id)
        .where(
            Payment.sales_order_id == order_id,
            Payment.status == PaymentStatus.captured,
        )
        .order_by(Payment.id.desc())
        .limit(1)
    )
    if payment_id is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has no PayPal payment to refund",
        )
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    try:
        if version != order.version:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Order #{order_id} was changed by someone else (you have "
                f"version {version}, current is {order.version}). Reload and "
                "refund again.",
            )
        capture_id = payment.capture_id
        if payment.status != PaymentStatus.captured or capture_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This order has no PayPal payment to refund",
            )
        left = refundable(db, payment)
        amount = left if wanted is None else wanted
        if amount <= 0 or amount > left:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"A refund must be more than 0.00 and at most "
                f"{money(left)}, what is left to refund",
            )
        attempt = payment.refund_attempts
    finally:
        db.rollback()
    return payment_id, capture_id, amount, attempt


@router.post("/{order_id}/refund")
def refund_order(
    order_id: int,
    payload: RefundIn,
    db: DbSession,
    admin: AdminUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> RefundOut:
    """Give money back to the buyer through PayPal, against the order's capture.

    `amount` None refunds all that is left. Judged on the order and payment
    rows as locked (`_refundable_payment`), then PayPal is asked with the
    locks released, under a request id that moves on only once PayPal has
    answered for certain. A call without a certain answer -- no answer, a
    5xx, a 4xx other than a definite refusal (`_definite_refusal`), or a
    success naming no refund or no amount -- is a 502 saying the refund may
    have been made, with nothing recorded or counted; its retry sends the
    same id, so PayPal answers with that refund rather than making a second.
    A certain answer -- made, pending, refused -- moves the counter past the
    index sent.

    What PayPal made is recorded at the amount PayPal reports
    (`paypal_events.record_refund`), with a note when that is not the
    amount asked; the answer carries both. A refund leaving nothing to
    refund marks the order `refunded`, returning an unshipped order's
    stock; a canceled order (paid on PayPal after its cancel) stays
    canceled, its late-capture note cleared. A refund already
    recorded -- by PayPal's webhook, or by another console that sent
    the same id -- adds nothing, and the answer's note says so. A refund
    PayPal refuses for certain (`FAILED`, `CANCELLED`, a definite 4xx) is
    a 502 with nothing recorded.
    """
    found_or_404(db.get(SalesOrder, order_id), _ORDER_NOT_FOUND)
    payment_id, capture_id, asked, attempt = _refundable_payment(
        db, order_id, payload.version, payload.amount
    )
    request_id = refund_request_id(payment_id, attempt)
    try:
        result = paypal.client().refund_capture(
            capture_id, amount=asked, request_id=request_id, custom_id=request_id
        )
    except PayPalError as error:
        _log.warning(
            "PayPal refund %s of order %s failed: %s (debug id %s)",
            request_id,
            order_id,
            error,
            error.debug_id,
        )
        if not _definite_refusal(error):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=_REFUND_UNKNOWN
            ) from None
        count_refund_attempt(db, order_id, payment_id, attempt)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_REFUND_NOT_MADE
        ) from None
    refund_id = result.get("id")
    outcome = result.get("status")
    if outcome in _REFUND_REFUSED:
        _log.warning("PayPal refused refund %s of order %s", request_id, order_id)
        count_refund_attempt(db, order_id, payment_id, attempt)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_REFUND_NOT_MADE
        )
    # An answer naming no refund or no amount is not a certain one: nothing
    # is recorded or counted, and PayPal's webhook, which carries both,
    # records the refund if it was made.
    refunded = paypal_amount(result)
    if (
        not isinstance(refund_id, str)
        or not refund_id
        or outcome not in _REFUND_MADE
        or refunded is None
    ):
        _log.warning(
            "PayPal answered refund %s of order %s unusably: %s",
            request_id,
            order_id,
            outcome,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=_REFUND_UNKNOWN
        )
    recorded = record_refund(
        db,
        order_id=order_id,
        payment_id=payment_id,
        refund_id=refund_id,
        amount=refunded,
        source=PaymentRefundSource.console,
        by=admin,
        pending=outcome == "PENDING",
        asked=asked,
        attempt=attempt,
    )
    # A refund that returned the stock brought the item back on sale
    # elsewhere too.
    sync.push_for_orders_later(background, db, [order_id], client_for=clients)
    if not recorded:
        note: str | None = _earlier_refund(refunded)
    elif refunded != asked:
        note = refund_differs(refunded, asked)
    else:
        note = None
    order = order_out(db, order_id, for_admin=True)
    return RefundOut(
        **order.model_dump(),
        refunded_amount=refunded,
        asked_amount=asked,
        refund_note=note,
    )
