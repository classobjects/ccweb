# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The order check: sales found on a marketplace, recorded in ccweb.

The spec's *The order check* and *A sale found on a marketplace*
(`docs/specs/marketplace-listings-design.md`). One pass for one connection
(`check_once`):

1. send up to `PUSH_LIMIT` of its pending or failed listings, oldest
   first, passing over an ended one never on the marketplace (`sync.push`);
2. read the paid orders changed since `orders_checked_until`
   (`MarketplaceClient.orders_since`, oldest first);
3. handle each order in its own transaction, then advance
   `orders_checked_until` to the newest one handled.

Each order that names a listing ccweb made is kept once in
`marketplace_order`, however often it is read; an order for listings the
owner made by hand on the marketplace is not stored at all.
A paid one for a listing ccweb made is recorded through
`sales_writes.record_sale`, as the marketplace's undisclosed buyer and as
no one (`recorded_by` None, the system, as `payment_sweep` acts): the item
price, the shipping charged, and the platform's fees -- or, when it reports
none (Etsy never does; eBay does), the estimate from the platform's rates, so marked in
the fee note. The tax the marketplace collected is kept on the
`marketplace_order` row only: the marketplace collects and remits it, so it
never enters ccweb's own sales tax. The sale ends the item's other listings,
which are then sent (`sync.push`) so each marketplace marks them sold.

An order is not recorded, and goes to **Needs attention** with the owner
mailed once, when its item already sold (the listing ended, or at quantity
0 under a store sale), when `record_sale` refuses it (a store order came
first), or when it names more than one listing ccweb made. An order
cancelled or fully refunded before ccweb recorded it is kept and never
recorded; one cancelled after ccweb recorded it goes to Needs attention,
for the owner to record by hand -- ccweb never reverses a sale itself.

No marketplace call is made while a row lock is held: each order's
transaction holds only database work, and its sends follow its commit. A
pass for one connection never runs beside another: each holds a PostgreSQL
advisory lock on the connection id (`CHECK_LOCK`) on a connection of its
own; a pass that finds it held raises `CheckRunning`.

A pass asked for while another runs is not lost: `check_soon` (Etsy's
order events) marks the connection before it tries the lock, and whichever
`check_once` holds the lock runs one more pass after releasing it. The mark
lives in this process's memory: the API runs as one process.

The marketplace's buyer -- name, address, email -- is never read into
ccweb: `RemoteOrder` carries none of it, and notes, mails, `last_error` and
log lines hold only order and listing numbers and a marketplace's safe
error text, never a token.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import Connection, Engine, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ..config import settings
from ..mail import queue_mail, shop_link
from ..media_check import startup_session
from ..models import (
    Listing,
    ListingEndReason,
    ListingStatus,
    ListingStatusHistory,
    ListingSyncState,
    MarketplaceConnection,
    MarketplaceOrder,
    SalesVenue,
    utcnow,
)
from ..sales_writes import FeeLine, SaleHeldByStoreOrder, SaleRefused, record_sale
from . import sync
from .base import MarketplaceClient, MarketplaceError, RemoteOrder, SignedOut

__all__ = [
    "CANCELLED_AFTER_RECORDED",
    "CHECK_LOCK",
    "PUSH_LIMIT",
    "CheckResult",
    "CheckRunning",
    "DbFactory",
    "check_once",
    "check_soon",
    "estimated_fees",
    "run_checker",
]

_log = logging.getLogger(__name__)

#: The advisory lock space for a connection's order check, keyed by its id.
CHECK_LOCK = 2026122102
#: Pending or failed listings a pass sends, at most.
PUSH_LIMIT = 20
#: The note on a recorded order the marketplace cancelled afterwards.
CANCELLED_AFTER_RECORDED = "cancelled on the marketplace after it was recorded"

#: A session to work in, opened and closed by the caller's context.
DbFactory = Callable[[], AbstractContextManager[Session]]

_CENT = Decimal("0.01")
_THROUGH = re.compile(r"ended: sold through listing #(\d+)")
_TO_SEND = (ListingSyncState.pending, ListingSyncState.failed)
_UNEXPECTED = "the order check failed unexpectedly; see the server log"

#: Connections a pass was asked for while another held the lock.
_asked: set[int] = set()
_asked_lock = threading.Lock()


class CheckRunning(Exception):
    """A check of this connection is already under way."""


@dataclass(frozen=True)
class CheckResult:
    """How one pass went: sales recorded, orders newly flagged, listings sent.

    `error` is safe to show, and None when the pass ran through.
    """

    recorded: int = 0
    attention: int = 0
    retried: int = 0
    error: str | None = None


class _Outcome(enum.Enum):
    """What handling one order did."""

    recorded = "recorded"
    attention = "attention"
    nothing = "nothing"


def check_once(
    db_factory: DbFactory,
    connection_id: int,
    *,
    client_for: sync.ClientFor,
    now: datetime,
) -> CheckResult:
    """One pass of the order check for one connection; see the module docstring.

    Raises `CheckRunning` when another pass holds this connection's lock.
    Anything else is contained: a marketplace's refusal, or an unexpected
    error (logged), is stored in `last_error` and returned in the result.

    A pass `check_soon` asked for while this one ran follows it, at the
    time it starts, before this returns; the result is the last pass's.
    """
    result = _locked_pass(db_factory, connection_id, client_for=client_for, now=now)
    while _was_asked(connection_id):
        try:
            result = _locked_pass(
                db_factory, connection_id, client_for=client_for, now=utcnow()
            )
        except CheckRunning:
            # Another pass took the lock after the ask; it ran for it.
            break
    return result


def check_soon(
    db_factory: DbFactory, connection_id: int, *, client_for: sync.ClientFor
) -> CheckResult | None:
    """Check this connection now, or, if a pass is running, right after it.

    The connection is marked before the lock is tried, so the pass holding
    it sees the mark when it releases the lock (`check_once`). None when
    that pass will run it.
    """
    with _asked_lock:
        _asked.add(connection_id)
    try:
        return check_once(
            db_factory, connection_id, client_for=client_for, now=utcnow()
        )
    except CheckRunning:
        _log.info("Order check of connection %s runs again when done", connection_id)
        return None


def _was_asked(connection_id: int) -> bool:
    """Whether a pass of the connection was asked for and none has started."""
    with _asked_lock:
        return connection_id in _asked


def _locked_pass(
    db_factory: DbFactory,
    connection_id: int,
    *,
    client_for: sync.ClientFor,
    now: datetime,
) -> CheckResult:
    """One pass under the connection's lock; `CheckRunning` when it is held."""
    with db_factory() as db:
        locks = _engine(db).connect()
        try:
            held = locks.scalar(
                select(func.pg_try_advisory_lock(CHECK_LOCK, connection_id))
            )
            locks.commit()
            if not held:
                raise CheckRunning("A check is already running")
            with _asked_lock:
                # This pass starts after any ask so far: it answers them.
                _asked.discard(connection_id)
            try:
                return _Check(db, connection_id, client_for, now).run()
            except Exception:
                db.rollback()
                _log.exception("Order check of connection %s failed", connection_id)
                return _store_unexpected(db, connection_id, now)
            finally:
                locks.execute(
                    select(func.pg_advisory_unlock(CHECK_LOCK, connection_id))
                )
                locks.commit()
        finally:
            locks.close()


def estimated_fees(venue: SalesVenue, price: Decimal) -> list[FeeLine]:
    """The platform's fees on a sale at `price`, from its recorded rates.

    The commission, the payment processing (rate and fixed part) and the
    listing fee, as the Offer dialog estimates them (`platform-rates.js`),
    each to the cent and noted as an estimate. A rate nobody recorded, or a
    fee that comes to nothing, gives no line.
    """
    note = f"estimate from {venue.name}'s rates"
    lines: list[FeeLine] = []
    if venue.commission_rate is not None:
        lines.append(FeeLine("commission", _cents(price * venue.commission_rate), note))
    if venue.processing_rate is not None or venue.processing_fixed is not None:
        processing = _cents(price * (venue.processing_rate or 0)) + (
            venue.processing_fixed or Decimal(0)
        )
        lines.append(FeeLine("processing", processing, note))
    if venue.listing_fee is not None:
        lines.append(FeeLine("listing", venue.listing_fee, note))
    return [line for line in lines if line.amount > 0]


async def run_checker(provide: Callable[[], object]) -> None:
    """Check every enabled, signed-in connection every `MARKET_CHECK_MINUTES`.

    Started by `main._lifespan` when marketplaces are on; stops when
    cancelled. One connection's failure is logged and never ends the loop.
    """
    while True:
        try:
            await asyncio.to_thread(_pass, provide)
        except Exception:
            _log.exception("Marketplace order check pass failed")
        await asyncio.sleep(settings.market_check_minutes * 60)


def _pass(provide: Callable[[], object]) -> None:
    """One check of each enabled, signed-in connection, each on its own session."""
    with startup_session(provide) as db:
        ids = list(
            db.scalars(
                select(MarketplaceConnection.id)
                .where(
                    MarketplaceConnection.is_enabled.is_(True),
                    MarketplaceConnection.signed_out.is_(False),
                )
                .order_by(MarketplaceConnection.id)
            ).all()
        )
        db.commit()
    client_for = sync.clients_over(None)

    @contextmanager
    def session() -> Iterator[Session]:
        """A session of the application's own for one connection's pass."""
        with startup_session(provide) as db:
            yield db

    for connection_id in ids:
        try:
            check_once(session, connection_id, client_for=client_for, now=utcnow())
        except CheckRunning:
            _log.info("Order check of connection %s already running", connection_id)
        except Exception:
            _log.exception("Order check of connection %s failed", connection_id)


def _engine(db: Session) -> Engine:
    """The engine behind the session, for a connection of the lock's own."""
    bind = db.get_bind()
    return bind.engine if isinstance(bind, Connection) else bind


def _cents(amount: Decimal) -> Decimal:
    """`amount` to the cent, halves up."""
    return amount.quantize(_CENT, rounding=ROUND_HALF_UP)


def _store_unexpected(db: Session, connection_id: int, now: datetime) -> CheckResult:
    """Keep the safe word of an unexpected failure on the connection."""
    try:
        connection = db.get(MarketplaceConnection, connection_id)
        if connection is not None:
            connection.last_error = _UNEXPECTED
            connection.last_checked_at = now
        db.commit()
    except Exception:
        db.rollback()
        _log.exception("Order check of connection %s: error not stored", connection_id)
    return CheckResult(error=_UNEXPECTED)


class _Check:
    """One pass for one connection."""

    def __init__(
        self, db: Session, connection_id: int, client_for: sync.ClientFor, now: datetime
    ) -> None:
        """Check connection `connection_id` through `db` at `now`."""
        self._db = db
        self._id = connection_id
        self._client_for = client_for
        self._now = now

    def run(self) -> CheckResult:
        """Send the waiting listings, then read and handle the orders."""
        db = self._db
        connection = self._connection()
        if connection is None:
            db.commit()
            return CheckResult(error="No such marketplace connection")
        name = connection.sales_venue.name
        if not connection.is_enabled:
            db.commit()
            return CheckResult(error=f"{name} is turned off")
        if connection.signed_out:
            db.commit()
            return CheckResult(error=f"{name} is signed out; connect it again")
        venue_id = connection.sales_venue_id
        # Oldest first. An ended listing never on the marketplace has nothing
        # to send, so it never takes one of the places, whatever its state.
        waiting = list(
            db.scalars(
                select(Listing.id)
                .where(
                    Listing.sales_venue_id == venue_id,
                    Listing.sync_state.in_(_TO_SEND),
                    or_(
                        Listing.status != ListingStatus.ended,
                        Listing.external_id.is_not(None),
                    ),
                )
                .order_by(Listing.id)
                .limit(PUSH_LIMIT)
            ).all()
        )
        db.commit()
        retried = len(sync.push(db, waiting, client_for=self._client_for))

        connection = self._connection()
        if connection is None:
            db.commit()
            return CheckResult(retried=retried, error="No such marketplace connection")
        if connection.signed_out:
            # The send found the sign-in refused and said so on the connection.
            stopped = connection.last_error or f"{name} is signed out; connect it again"
            db.commit()
            return CheckResult(retried=retried, error=stopped)
        try:
            orders = self._orders(connection)
        except MarketplaceError as exc:
            # A rate limit, a refused sign-in or no answer ends this pass.
            connection = self._connection()
            if connection is not None:
                if isinstance(exc, SignedOut):
                    connection.signed_out = True
                self._finish(connection, str(exc))
            return CheckResult(retried=retried, error=str(exc))

        recorded = attention = 0
        until = connection.orders_checked_until
        stuck = False
        error: str | None = None
        for order in orders:
            try:
                outcome = self._handle(venue_id, name, order)
            except Exception:
                db.rollback()
                _log.exception(
                    "Order check: %s order %s could not be handled",
                    name,
                    order.external_order_id,
                )
                stuck = True
                error = (
                    f"{name} order {order.external_order_id} could not be handled; "
                    "it is read again on the next check"
                )
                continue
            if outcome is _Outcome.recorded:
                recorded += 1
            elif outcome is _Outcome.attention:
                attention += 1
            if not stuck and (until is None or order.updated_at > until):
                until = order.updated_at

        connection = self._connection()
        if connection is not None:
            connection.orders_checked_until = until
            self._finish(connection, error)
        return CheckResult(recorded, attention, retried, error)

    # --- the connection ----------------------------------------------------

    def _connection(self) -> MarketplaceConnection | None:
        """The connection as the database holds it now."""
        return self._db.scalar(
            select(MarketplaceConnection)
            .where(MarketplaceConnection.id == self._id)
            .execution_options(populate_existing=True)
        )

    def _orders(self, connection: MarketplaceConnection) -> list[RemoteOrder]:
        """The orders changed since the last check; renewed tokens are kept."""
        client: MarketplaceClient | None = None
        try:
            client = self._client_for(connection)
            orders = client.orders_since(connection.orders_checked_until)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()
            self._keep_tokens()
        return orders

    def _keep_tokens(self) -> None:
        """Commit what the client changed on the connection: renewed tokens.

        A connection another request renewed meanwhile keeps that request's
        tokens; this one's are dropped.
        """
        try:
            self._db.commit()
        except StaleDataError:
            self._db.rollback()
            _log.warning("Marketplace tokens renewed twice at once; kept the other")

    def _finish(self, connection: MarketplaceConnection, error: str | None) -> None:
        """Record when the check ran and how it ended."""
        connection.last_checked_at = self._now
        connection.last_error = error
        try:
            self._db.commit()
        except StaleDataError:
            # The owner changed the connection meanwhile; the next pass writes.
            self._db.rollback()

    # --- one order ---------------------------------------------------------

    def _handle(self, venue_id: int, venue_name: str, order: RemoteOrder) -> _Outcome:
        """Keep the order and act on it, in its own transaction."""
        db = self._db
        ours = (
            list(
                db.scalars(
                    select(Listing)
                    .where(
                        Listing.sales_venue_id == venue_id,
                        Listing.sync_state.is_not(None),
                        Listing.external_id.in_(order.listing_ids),
                    )
                    .order_by(Listing.id)
                ).all()
            )
            if order.listing_ids
            else []
        )
        if not ours:
            # Not ccweb's listing: nothing to act on, and nothing is kept.
            db.commit()
            return _Outcome.nothing
        seen = self._kept(order)
        if seen.sales_order_id is not None:
            if order.cancelled:
                return self._attention(seen, venue_name, CANCELLED_AFTER_RECORDED)
            db.commit()
            return _Outcome.nothing
        if seen.needs_attention or order.cancelled or not order.paid:
            db.commit()
            return _Outcome.nothing
        if len(ours) > 1:
            seen.listing_id = ours[0].id
            named = ", ".join(f"#{row.id}" for row in ours)
            return self._attention(
                seen,
                venue_name,
                f"it names listings {named} together; record it by hand",
            )
        listing = ours[0]
        listing_id = listing.id
        seen.listing_id = listing_id
        sold_away = _sold_away(db, listing)
        if sold_away is not None:
            return self._attention(seen, venue_name, sold_away)
        try:
            sale = record_sale(
                db,
                listing,
                price=order.item_total,
                shipping=order.shipping,
                buyer_username=None,
                external_order_id=order.external_order_id,
                fees=_fees(listing.sales_venue, order),
                recorded_by=None,
            )
        except (SaleRefused, HTTPException) as refusal:
            db.rollback()
            note = _refusal_note(db, listing_id, refusal)
            seen = self._kept(order)
            seen.listing_id = listing_id
            return self._attention(seen, venue_name, note)
        seen.sales_order_id = sale.id
        db.commit()
        # The sale ended the item's other listings; their marketplaces hear it.
        sync.push(
            db, sync.pending_beside(db, [listing_id]), client_for=self._client_for
        )
        return _Outcome.recorded

    def _kept(self, order: RemoteOrder) -> MarketplaceOrder:
        """The order's `marketplace_order` row, locked, made if new, kept current."""
        db = self._db
        seen = db.scalar(
            select(MarketplaceOrder)
            .where(
                MarketplaceOrder.connection_id == self._id,
                MarketplaceOrder.external_order_id == order.external_order_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if seen is None:
            seen = MarketplaceOrder(
                connection_id=self._id,
                external_order_id=order.external_order_id,
                external_status=order.status[:32],
            )
            db.add(seen)
        seen.external_status = order.status[:32]
        seen.tax_amount = _cents(order.tax)
        db.flush()
        return seen

    def _attention(
        self, seen: MarketplaceOrder, venue_name: str, note: str
    ) -> _Outcome:
        """Flag the order for the owner and mail them, once per order."""
        db = self._db
        if seen.needs_attention:
            db.commit()
            return _Outcome.nothing
        seen.needs_attention = True
        seen.note = note
        if settings.shop_owner_email:
            queue_mail(
                db,
                settings.shop_owner_email,
                f"{venue_name} order {seen.external_order_id} needs attention",
                f"{venue_name} order {seen.external_order_id}: {note}.\n\n"
                "Unless the note says to record it by hand, an order ccweb "
                f"did not record is cancelled on {venue_name}; a recorded one "
                "cancelled there is recorded in ccweb by hand. "
                "Then dismiss it under Needs attention on the Marketplaces page:\n"
                f"{shop_link('/management/marketplaces')}\n",
            )
        db.commit()
        return _Outcome.attention


def _fees(venue: SalesVenue, order: RemoteOrder) -> list[FeeLine]:
    """The order's fees as the platform reported them, else its estimate."""
    if order.fees is None:
        return estimated_fees(venue, order.item_total)
    if order.fees <= 0:
        return []
    return [FeeLine("other", _cents(order.fees), f"{venue.name}'s fees on the order")]


def _sold_away(db: Session, listing: Listing) -> str | None:
    """Why the listing's item cannot be sold by this order, or None if it can."""
    if listing.status is ListingStatus.active:
        if listing.quantity_available > 0:
            return None
        store = _store_listing_at_zero(db, listing.inventory_item_id)
        if store is not None:
            return f"already sold through listing #{store}"
        return f"listing #{listing.id} has none left in ccweb"
    note = db.scalar(
        select(ListingStatusHistory.note)
        .where(ListingStatusHistory.listing_id == listing.id)
        .order_by(
            ListingStatusHistory.changed_at.desc(), ListingStatusHistory.id.desc()
        )
        .limit(1)
    )
    through = _THROUGH.match(note or "")
    if through:
        return f"already sold through listing #{through[1]}"
    if listing.end_reason is ListingEndReason.sold:
        return f"listing #{listing.id} already sold on another order"
    return f"listing #{listing.id} is {listing.status.value} in ccweb, not on offer"


def _store_listing_at_zero(db: Session, item_id: int | None) -> int | None:
    """The item's active web-store listing at quantity 0: the one that sold it."""
    if item_id is None:
        return None
    return db.scalar(
        select(Listing.id)
        .join(SalesVenue, SalesVenue.id == Listing.sales_venue_id)
        .where(
            Listing.inventory_item_id == item_id,
            Listing.status == ListingStatus.active,
            Listing.quantity_available == 0,
            SalesVenue.is_own_store.is_(True),
        )
        .order_by(Listing.id)
        .limit(1)
    )


def _refusal_note(
    db: Session, listing_id: int, refusal: SaleRefused | HTTPException
) -> str:
    """The plain note for a sale `record_sale` refused."""
    if isinstance(refusal, SaleHeldByStoreOrder):
        listing = db.get(Listing, listing_id)
        store = (
            _store_listing_at_zero(db, listing.inventory_item_id)
            if listing is not None
            else None
        )
        if store is not None:
            return f"already sold through listing #{store}"
    if isinstance(refusal, HTTPException):
        return str(refusal.detail)
    return str(refusal)
