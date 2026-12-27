# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Sending listings to their marketplaces, after ccweb's own commit.

ccweb never calls a marketplace inside the transaction that changes a
listing: the change marks the listing `sync_state = pending`
(`listing_sets.mark_pending`), the request commits, and then `push` sends it
(spec, *Sending a listing*, `docs/specs/marketplace-listings-design.md`).
The Listings page's Retry and the order check's pass call `push` too, for
`pending` and `failed` listings alike.

**What is sent is the listing as it stands when it is sent**, never the
change that marked it: `push` reads each listing afresh and sends its whole
current state, so a price whose send failed and was then changed again goes
out at the newer price (the plan's Review Focus 2).

- active, not yet on the marketplace: `create` (with stock; with none --
  sold in the store before the first send -- nothing is sent until the
  stock comes back);
- active and on it: `set_price`, then `set_quantity` (0 or 1);
- ended `sold`: `set_quantity(0)`, which keeps the marketplace's page;
- ended `withdrawn`, or paused: `withdraw`. Never a price or quantity, either
  of which could put it back on sale there.

**Each listing has its own short transactions and no row lock is held
during a call** (the `payment_sweep` rule). The listing is read and the
transaction ended; the marketplace is asked; then the row is locked alone --
one row, nothing else held, so it cannot take part in a deadlock -- and the
result written only if its `version` has not moved meanwhile. If it has,
whatever moved it marked it pending again, and the next send carries that.
A create's new listing id is written either way, so no second create
follows.

Two senders never send one listing at once: each holds a PostgreSQL
advisory lock on the listing id (`SEND_LOCK`) for the length of its send, on
a connection of its own, which is not a row lock and is released when that
connection closes. A listing another sender holds is skipped and stays as
it is.

A create the marketplace refuses (the client raises `Refused`: the
listing's own content, or a 4xx answer to a listing call) ends that
listing `withdrawn` through `offering_writes.end_offer`, the refusal kept
in `sync_error`; the rest of its set stands. The ended listing is settled
(`ok`), not `failed`: nothing is on the marketplace to send to, so it must
never hold a place among the retries. A listing with nothing to send (not
on the marketplace, and not on sale) is settled the same way. Any other failure -- keys,
sealed tokens, a refused token renewal, 401/403, 5xx, no answer -- marks
the listing failed and leaves it active for a retry. A create that leaves
an unpublished draft behind names the draft in `sync_error` on every path:
the client cannot continue a draft, so the next create would make a new
one. A signed-out connection or a rate limit stops sending to that
connection for this pass and leaves its listings as they are (a draft left
behind is still named); a marketplace that does not answer marks the
listing failed and stops the connection too, so a request waits on one
timeout, not one per listing.

Errors are a `MarketplaceError`'s safe text: never a token.
"""

from __future__ import annotations

import enum
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import Connection, Engine, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from .. import lot_writes, offering_writes
from ..models import (
    Composition,
    DerivativeKind,
    ImageDerivative,
    InventoryItem,
    ItemCertification,
    ItemImage,
    Listing,
    ListingEndReason,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    Mint,
    SalesLot,
    SalesLotImage,
    SalesOrderItem,
    utcnow,
)
from ..models.valuation import TOKEN_FINENESS
from ..storage import get_storage
from ..store_text import item_heading
from .base import (
    ItemFacts,
    ListingPayload,
    MarketplaceClient,
    MarketplaceError,
    RateLimited,
    Refused,
    RemoteListing,
    SignedOut,
    Unreachable,
)
from .categories import chosen_category, finer_code, lot_group
from .providers import client_for as provider_client
from .providers import provider_of
from .text import plain_text

__all__ = [
    "SEND_LOCK",
    "ClientFor",
    "PushResult",
    "cannot_take",
    "cannot_take_lot",
    "clients_over",
    "not_ready",
    "order_listing_ids",
    "pending_beside",
    "push",
    "push_for_orders",
    "push_for_orders_later",
]

_log = logging.getLogger(__name__)

#: Builds the client that talks to one connection's marketplace.
ClientFor = Callable[[MarketplaceConnection], MarketplaceClient]

#: The advisory lock space for sending a listing, keyed by the listing id.
SEND_LOCK = 2026122101

#: The spec's limit on photographs sent with a listing.
_PHOTOS = 10
#: The listings `push` sends; `ok` ones have nothing waiting.
_TO_SEND = (ListingSyncState.pending, ListingSyncState.failed)

#: The grading service that is the owner's own opinion.
_SELF = "SELF"

#: The letters before a Sheldon number, by the lowest number each covers.
_PREFIXES = (
    (60, "MS"),
    (50, "AU"),
    (40, "XF"),
    (20, "VF"),
    (12, "F"),
    (8, "VG"),
    (4, "G"),
    (3, "AG"),
    (2, "FR"),
    (1, "PO"),
)

_BUSY = "being sent by another request; it is sent again on the next pass"
_MOVED = "changed while it was being sent; the change is sent next"
_FAILED_TO_RECORD = "the result could not be recorded; it is sent again"


@dataclass(frozen=True)
class PushResult:
    """How sending one listing went: `error` is safe to show, None when sent."""

    listing_id: int
    ok: bool
    error: str | None = None


class _Send(enum.Enum):
    """What a listing's current state asks of its marketplace."""

    create = "create"
    update = "update"
    sold_out = "sold_out"
    withdraw = "withdraw"
    nothing = "nothing"


def clients_over(transport: httpx.BaseTransport | None) -> ClientFor:
    """Clients for each connection's provider, over `transport` (None: the network)."""

    def client_for(connection: MarketplaceConnection) -> MarketplaceClient:
        """The client for this connection's provider."""
        return provider_client(connection, transport)

    return client_for


def push(
    db: Session, listing_ids: Sequence[int], *, client_for: ClientFor
) -> list[PushResult]:
    """Send each pending or failed listing's current state to its marketplace.

    Call after the commit that changed them. Listings not waiting to be sent
    (null or `ok`) are passed over and have no result. Never raises for one
    listing's failure: each is reported in its `PushResult`, and an
    unexpected error is logged, rolled back and reported the same way.
    """
    waiting = (
        set(
            db.scalars(
                select(Listing.id).where(
                    Listing.id.in_(listing_ids), Listing.sync_state.in_(_TO_SEND)
                )
            ).all()
        )
        if listing_ids
        else set()
    )
    if not waiting:
        return []
    sender = _Sender(db, client_for)
    results: list[PushResult] = []
    try:
        for listing_id in [
            each for each in dict.fromkeys(listing_ids) if each in waiting
        ]:
            result = sender.send(listing_id)
            if result is not None:
                results.append(result)
    finally:
        sender.close()
    return results


def order_listing_ids(db: Session, order_ids: Sequence[int]) -> list[int]:
    """The listings these orders' lines are on."""
    return list(
        db.scalars(
            select(SalesOrderItem.listing_id)
            .where(SalesOrderItem.sales_order_id.in_(order_ids))
            .distinct()
        ).all()
    )


def pending_beside(db: Session, listing_ids: Sequence[int]) -> list[int]:
    """The pending listings that share an item with these listings.

    Or a lot. A store order or its cancellation moves the stock of the item's
    whole set (`order_writes._carry_set_with_store`), and one that buys a lot
    ends the lot's; these are the listings it marked to be told.
    """
    items = select(Listing.inventory_item_id).where(
        Listing.id.in_(listing_ids), Listing.inventory_item_id.is_not(None)
    )
    lots = select(Listing.sales_lot_id).where(
        Listing.id.in_(listing_ids), Listing.sales_lot_id.is_not(None)
    )
    return list(
        db.scalars(
            select(Listing.id)
            .where(
                or_(
                    Listing.inventory_item_id.in_(items),
                    Listing.sales_lot_id.in_(lots),
                ),
                Listing.sync_state == ListingSyncState.pending,
            )
            .order_by(Listing.id)
        ).all()
    )


def push_for_orders(
    db: Session,
    order_ids: Sequence[int],
    *,
    client_for: ClientFor,
    also: Sequence[int] = (),
) -> None:
    """Send what these committed orders changed on the marketplaces.

    The listings beside the orders' lines, and beside `also` -- the lines a
    revision replaced. For the order routes, a buyer's among them: the
    answer never carries the results, and nothing here fails the request --
    an error is logged and the listings stay pending for the next pass.
    """
    try:
        lines = [*order_listing_ids(db, order_ids), *also]
        push(db, pending_beside(db, lines), client_for=client_for)
    except Exception:
        _log.exception("Sending orders %s to the marketplaces failed", order_ids)
        db.rollback()


def push_for_orders_later(
    background: BackgroundTasks,
    db: Session,
    order_ids: Sequence[int],
    *,
    client_for: ClientFor,
    also: Sequence[int] = (),
) -> None:
    """Send what these committed orders changed once the answer has gone.

    The order routes' way: a buyer never waits on a marketplace. The send
    runs as a background task in a session of its own on the request's
    database (`push_for_orders`), with `push`'s short transactions and its
    re-read before each result is written.
    """
    background.add_task(
        _push_for_orders_detached,
        db.get_bind(),
        list(order_ids),
        client_for,
        list(also),
    )


def _push_for_orders_detached(
    bind: Engine | Connection,
    order_ids: list[int],
    client_for: ClientFor,
    also: list[int],
) -> None:
    """`push_for_orders` in a session of its own, after the response."""
    with Session(
        bind=bind,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    ) as db:
        push_for_orders(db, order_ids, client_for=client_for, also=also)


def not_ready(db: Session, venue_id: int) -> str | None:
    """Why a listing cannot be sent to this connected platform yet, or None.

    Its connection needs a shop signed in and its marketplace's choices made on
    the Marketplaces page (the category is per item kind: `cannot_take`). Asked
    before an offer writes anything, so an offer is refused rather than made and
    then ended.
    """
    connection = db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.sales_venue_id == venue_id
        )
    )
    if connection is None:
        return None
    name = connection.sales_venue.name
    if not connection.shop_id:
        return f"Connect {name} to its shop on the Marketplaces page first"
    chosen = connection.settings or {}
    missing = [
        choice.phrase
        for choice in provider_of(connection).choices
        if not chosen.get(choice.key)
    ]
    if not missing:
        return None
    named = (
        missing[0]
        if len(missing) == 1
        else f"{', '.join(missing[:-1])} and {missing[-1]}"
    )
    return f"Choose {named} for {name} on the Marketplaces page first"


def cannot_take(
    db: Session, venue_id: int, venue_name: str, item: InventoryItem, title: str
) -> str | None:
    """Why the marketplace would refuse this item, or None; asked before an offer.

    What the provider's client refuses unsent: no category chosen for the
    item's kind or group in it, a title over its length, no year where it needs one, no
    photograph.
    """
    connection = db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.sales_venue_id == venue_id
        )
    )
    if connection is None:
        return None
    provider = provider_of(connection)
    if not chosen_category(
        connection.settings, item.item_kind.code, finer_code(db, item)
    ):
        return (
            f"Choose an {venue_name} category for {item.item_kind.label} "
            "on the Marketplaces page"
        )
    title = title or item_heading(item)
    if len(title) > provider.title_max:
        return (
            f"its title has {len(title)} characters; "
            f"{venue_name} allows {provider.title_max}"
        )
    if provider.needs_year and _year(item) is None:
        return f"it has no year, which {venue_name} needs"
    photographed = db.scalar(
        select(ImageDerivative.id)
        .join(ItemImage, ItemImage.image_id == ImageDerivative.image_id)
        .where(
            ItemImage.inventory_item_id == item.id,
            ImageDerivative.kind == DerivativeKind.web,
        )
        .limit(1)
    )
    if photographed is None:
        return f"it has no photograph, which {venue_name} needs"
    return None


def cannot_take_lot(
    db: Session, venue_id: int, venue_name: str, lot: SalesLot, title: str
) -> str | None:
    """Why the marketplace would refuse this sales lot, or None: `cannot_take`."""
    connection = _connection_of(db, venue_id)
    if connection is None:
        return None
    provider = provider_of(connection)
    items = [row.item for row in lot_writes.open_members(db, lot)]
    if not items:
        # Refused by the offer itself, which names the empty lot.
        return None
    kind, finer = lot_group(db, connection.settings, items)
    if not chosen_category(connection.settings, kind, finer):
        return (
            f"choose an {venue_name} category for Sales lots on the Marketplaces page"
        )
    if not title.strip():
        return f"it has no title, which {venue_name} needs"
    if len(title) > provider.title_max:
        return (
            f"its title has {len(title)} characters; "
            f"{venue_name} allows {provider.title_max}"
        )
    if provider.needs_year and _lot_year(lot, items) is None:
        return (
            f"{venue_name} needs the year its pieces were made; "
            "fill in Year made on the Lots page"
        )
    if not _lot_photo_keys(db, lot):
        return (
            f"it has no photograph, which {venue_name} needs; "
            "choose some on the Lots page"
        )
    return None


def _connection_of(db: Session, venue_id: int) -> MarketplaceConnection | None:
    """The platform's marketplace connection, if it has one."""
    return db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.sales_venue_id == venue_id
        )
    )


def _what_to_send(listing: Listing) -> _Send:
    """What the listing's current state asks of its marketplace."""
    if listing.external_id is None:
        on_sale = (
            listing.status is ListingStatus.active and listing.quantity_available > 0
        )
        return _Send.create if on_sale else _Send.nothing
    if listing.status is ListingStatus.active:
        return _Send.update
    if listing.end_reason is ListingEndReason.sold:
        return _Send.sold_out
    return _Send.withdraw


def _failure_text(exc: MarketplaceError, venue: str) -> str:
    """The error to keep, naming any draft a failed create left behind."""
    error = str(exc)
    if exc.draft_id:
        error += f"; {venue} draft {exc.draft_id} was left behind; delete it on {venue}"
    return error


def _year(item: InventoryItem) -> int | None:
    """The item's year: a note's series year, else its first year, else its last."""
    detail = item.currency_detail
    if detail is not None and detail.series_year is not None:
        return detail.series_year
    return item.year_start if item.year_start is not None else item.year_end


def _photos(db: Session, item: InventoryItem) -> list[bytes]:
    """The bytes of the item's web renditions, primary first, at most ten.

    A rendition that cannot be read is left out and logged; the marketplace
    refuses a listing with none.
    """
    keys = db.scalars(
        select(ImageDerivative.storage_key)
        .join(ItemImage, ItemImage.image_id == ImageDerivative.image_id)
        .where(
            ItemImage.inventory_item_id == item.id,
            ImageDerivative.kind == DerivativeKind.web,
        )
        .order_by(ItemImage.is_primary.desc(), ItemImage.sort_order, ItemImage.id)
        .limit(_PHOTOS)
    ).all()
    return _read_photos(keys, f"item {item.id}")


def _lot_photo_keys(db: Session, lot: SalesLot) -> Sequence[str]:
    """Where the web renditions of the lot's photographs are, main one first."""
    return db.scalars(
        select(ImageDerivative.storage_key)
        .join(SalesLotImage, SalesLotImage.image_id == ImageDerivative.image_id)
        .where(
            SalesLotImage.sales_lot_id == lot.id,
            ImageDerivative.kind == DerivativeKind.web,
        )
        .order_by(SalesLotImage.sort_order, SalesLotImage.id)
        .limit(_PHOTOS)
    ).all()


def _read_photos(keys: Sequence[str], whose: str) -> list[bytes]:
    """The bytes behind the keys, leaving out and logging any unreadable one."""
    storage = get_storage()
    photos: list[bytes] = []
    for key in keys:
        try:
            photos.append(storage.get(key))
        except (OSError, ValueError):
            _log.warning("Photograph %s of %s could not be read", key, whose)
    return photos


def _facts(db: Session, item: InventoryItem) -> ItemFacts:
    """What the item is, field by field, each as its label reads.

    Graded means by a grading service: the owner's own grade is not one. The
    letters before the number follow the strike, else the number itself.
    """
    number = item.grade.numeric_value if item.grade is not None else None
    strike = item.strike_type
    prefix = (strike.prefix if strike is not None else None) or (
        "" if number is None or item.currency_detail is not None else _prefix(number)
    )
    mint_id = item.coin_detail.mint_id if item.coin_detail is not None else None
    mint = db.get(Mint, mint_id) if mint_id is not None else None
    composition = (
        db.get(Composition, item.composition_id)
        if item.composition_id is not None
        else None
    )
    # The item's own metal, else what a coin of its kind is made of.
    metal, fineness = item.metal, item.fineness
    if composition is not None:
        metal = metal or composition.metal
        fineness = fineness or composition.fineness
    service = item.grading_service
    cert = db.scalar(
        select(ItemCertification.cert_number)
        .where(ItemCertification.inventory_item_id == item.id)
        .order_by(ItemCertification.id)
        .limit(1)
    )
    return ItemFacts(
        year=_year(item),
        grade_number=number,
        grade_plus=item.grade is not None and item.grade.is_plus,
        grade_prefix=prefix,
        grader=service.code if service is not None and service.code != _SELF else None,
        cert_number=cert,
        country=item.country.label if item.country else None,
        denomination=item.denomination.label if item.denomination else None,
        mint=mint.label if mint is not None else None,
        metal=metal.label if metal is not None else None,
        fineness=(
            f"{fineness.normalize():f}"
            if fineness and fineness > TOKEN_FINENESS
            else None
        ),
        strike=strike.label if strike is not None else None,
    )


def _prefix(number: int) -> str:
    """The letters a business strike's number takes: MS from 60, AU from 50, ..."""
    for low, letters in _PREFIXES:
        if number >= low:
            return letters
    return ""


def _lot_year(lot: SalesLot, items: Sequence[InventoryItem]) -> int | None:
    """The year the lot is said to be made: its own, else its newest piece's.

    None when the lot has none and a piece has none either: the newest of
    the others would be a guess.
    """
    if lot.year_made is not None:
        return lot.year_made
    years = [_year(item) for item in items]
    known = [year for year in years if year is not None]
    return max(known) if known and len(known) == len(years) else None


def _lot_facts(db: Session, items: Sequence[InventoryItem]) -> ItemFacts:
    """What is true of every piece of the lot; what differs is left out.

    A certificate names one piece, so a lot of several carries none.
    """
    each = [_facts(db, item) for item in items]
    first = each[0]
    if len(each) == 1:
        return first
    shared = {
        name: value
        for name, value in vars(first).items()
        if all(getattr(other, name) == value for other in each)
    }
    grading = ("grade_number", "grade_plus", "grade_prefix", "grader")
    alike = all(name in shared for name in grading)
    if not alike:
        for name in grading:
            shared.pop(name, None)
    return replace(ItemFacts(**shared), cert_number=None, mixed_grading=not alike)


def _lot_payload(db: Session, listing: Listing, lot: SalesLot) -> ListingPayload:
    """What a create sends for a sales lot: its own words and photographs."""
    items = [row.item for row in lot_writes.members_held(lot)]
    connection = _connection_of(db, listing.sales_venue_id)
    settings = connection.settings if connection is not None else None
    kind, finer = lot_group(db, settings, items)
    text = plain_text(lot.sales_description)
    return ListingPayload(
        title=listing.title,
        description=text or listing.description,
        price=listing.price,
        quantity=listing.quantity_available,
        year=_lot_year(lot, items),
        photos=_read_photos(_lot_photo_keys(db, lot), f"lot {lot.id}"),
        kind=kind,
        finer=finer,
        reference=str(listing.id),
        facts=_lot_facts(db, items),
        description_html=lot.sales_description if text else "",
    )


def _payload(db: Session, listing: Listing) -> ListingPayload:
    """What a create sends: the listing's wording, price, stock, year, photos.

    A sales lot's are its own (`_lot_payload`). Otherwise the year and
    photographs are the item's. The title is the listing's
    own, else the store's heading for the item. The description is the
    item's sales description as plain text, else the listing's
    description, else the item's.
    """
    if listing.sales_lot is not None:
        return _lot_payload(db, listing, listing.sales_lot)
    item = listing.inventory_item
    assert item is not None  # `ck_listing_item_xor_lot`
    description = plain_text(item.sales_description) if item.sales_description else ""
    return ListingPayload(
        title=listing.title or item_heading(item),
        description=description or listing.description or item.description,
        price=listing.price,
        quantity=listing.quantity_available,
        year=_year(item),
        photos=_photos(db, item),
        kind=item.item_kind.code,
        finer=finer_code(db, item),
        reference=str(listing.id),
        facts=_facts(db, item),
    )


def _engine(db: Session) -> Engine:
    """The engine behind the session, for a connection of the sender's own."""
    bind = db.get_bind()
    return bind.engine if isinstance(bind, Connection) else bind


@dataclass(frozen=True)
class _Snapshot:
    """The listing as read before the call: what is sent, and its version."""

    version: int
    send: _Send
    external_id: str | None
    price: Decimal
    quantity: int
    payload: ListingPayload | None


class _Sender:
    """One `push`: its clients, the connections it stopped, its lock connection."""

    def __init__(self, db: Session, client_for: ClientFor) -> None:
        """Send through `db`, building clients with `client_for`."""
        self._db = db
        self._client_for = client_for
        self._clients: dict[int, MarketplaceClient] = {}
        self._stopped: dict[int, str] = {}
        self._locks = _engine(db).connect()

    def close(self) -> None:
        """Close the clients and the lock connection."""
        for client in self._clients.values():
            close = getattr(client, "close", None)
            if callable(close):
                close()
        self._locks.close()

    def send(self, listing_id: int) -> PushResult | None:
        """Send one listing while holding its send lock; None if not waiting."""
        held = self._locks.scalar(
            select(func.pg_try_advisory_lock(SEND_LOCK, listing_id))
        )
        self._locks.commit()
        if not held:
            return PushResult(listing_id, False, _BUSY)
        try:
            return self._send(listing_id)
        except Exception:
            _log.exception("Sending listing %s failed unexpectedly", listing_id)
            self._db.rollback()
            return PushResult(listing_id, False, _FAILED_TO_RECORD)
        finally:
            self._locks.execute(select(func.pg_advisory_unlock(SEND_LOCK, listing_id)))
            self._locks.commit()

    def _send(self, listing_id: int) -> PushResult | None:
        """Read, call, record: the three steps of one listing's send."""
        db = self._db
        listing = db.scalar(
            select(Listing)
            .where(Listing.id == listing_id)
            .execution_options(populate_existing=True)
        )
        if listing is None or listing.sync_state not in _TO_SEND:
            db.commit()
            return None
        connection = db.scalar(
            select(MarketplaceConnection).where(
                MarketplaceConnection.sales_venue_id == listing.sales_venue_id
            )
        )
        if connection is None or not connection.is_enabled or connection.signed_out:
            name = listing.sales_venue.name
            db.commit()
            return PushResult(
                listing_id, False, f"{name} is not connected; sent once it is"
            )
        stopped = self._stopped.get(connection.id)
        if stopped is not None:
            db.commit()
            return PushResult(listing_id, False, stopped)
        snapshot = self._snapshot(listing)
        if snapshot.send is _Send.nothing:
            # Nothing is on the marketplace and nothing need be: settled, so
            # it leaves the retry queue. A failed one keeps its reason (a
            # refusal, a draft left behind) for the owner to read.
            failed = listing.sync_state is ListingSyncState.failed
            db.commit()
            return self._settle(
                listing_id, snapshot.version, sent=False, keep_error=failed
            )
        db.commit()  # Ends the read: no lock, no transaction during the call.
        try:
            remote = self._call(self._client(connection), snapshot)
        except (SignedOut, RateLimited) as exc:
            venue = connection.sales_venue.name
            self._stop(connection, exc)
            if exc.draft_id:
                return self._name_draft(listing_id, _failure_text(exc, venue))
            return PushResult(listing_id, False, str(exc))
        except MarketplaceError as exc:
            if isinstance(exc, Unreachable):
                self._stop(connection, exc)
            else:
                self._keep_tokens()
            if snapshot.send is _Send.create and isinstance(exc, Refused):
                return self._end_refused(listing_id, exc)
            error = _failure_text(exc, connection.sales_venue.name)
            return self._settle(
                listing_id, snapshot.version, error=error, keep=exc.draft_id is not None
            )
        self._keep_tokens()
        return self._settle(listing_id, snapshot.version, remote=remote)

    def _snapshot(self, listing: Listing) -> _Snapshot:
        """What to send for the listing as it stands now."""
        send = _what_to_send(listing)
        return _Snapshot(
            version=listing.version,
            send=send,
            external_id=listing.external_id,
            price=listing.price,
            quantity=listing.quantity_available,
            payload=_payload(self._db, listing) if send is _Send.create else None,
        )

    def _client(self, connection: MarketplaceConnection) -> MarketplaceClient:
        """This pass's client for the connection, built once."""
        client = self._clients.get(connection.id)
        if client is None:
            client = self._client_for(connection)
            self._clients[connection.id] = client
        return client

    @staticmethod
    def _call(client: MarketplaceClient, snapshot: _Snapshot) -> RemoteListing | None:
        """Make the calls the snapshot asks for; the listing when it is a new one."""
        if snapshot.send is _Send.create:
            assert snapshot.payload is not None
            return client.create(snapshot.payload)
        external_id = snapshot.external_id
        assert external_id is not None
        if snapshot.send is _Send.update:
            client.set_price(external_id, snapshot.price)
            return client.set_quantity(external_id, snapshot.quantity)
        if snapshot.send is _Send.sold_out:
            return client.set_quantity(external_id, 0)
        client.withdraw(external_id)
        return None

    def _stop(self, connection: MarketplaceConnection, exc: MarketplaceError) -> None:
        """Send nothing more to this connection in this pass."""
        self._stopped[connection.id] = str(exc)
        if isinstance(exc, SignedOut):
            connection.signed_out = True
            connection.last_error = str(exc)
        self._keep_tokens()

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

    def _locked(self, listing_id: int) -> Listing | None:
        """The listing's row, locked alone and re-read."""
        return self._db.scalar(
            select(Listing)
            .where(Listing.id == listing_id)
            .with_for_update(of=Listing)
            .execution_options(populate_existing=True)
        )

    def _settle(
        self,
        listing_id: int,
        version: int,
        *,
        remote: RemoteListing | None = None,
        error: str | None = None,
        sent: bool = True,
        keep: bool = False,
        keep_error: bool = False,
    ) -> PushResult:
        """Record the outcome, unless the listing moved since it was read.

        With `keep`, the error is written even when the listing moved: it
        names something left on the marketplace for the owner to remove.
        With `keep_error`, a success leaves the earlier `sync_error` standing.
        """
        db = self._db
        listing = self._locked(listing_id)
        if listing is None:
            db.commit()
            return PushResult(listing_id, False, _MOVED)
        moved = listing.version != version
        if remote is not None:
            # Kept even when the listing moved: the next send must update
            # this marketplace listing, not create a second.
            listing.external_id = remote.external_id
            listing.external_url = remote.url or None
        if moved:
            if keep:
                listing.sync_error = error
            db.commit()
            return PushResult(listing_id, False, _MOVED)
        if error is None:
            listing.sync_state = ListingSyncState.ok
            if not keep_error:
                listing.sync_error = None
            if sent:
                listing.synced_at = utcnow()
        else:
            listing.sync_state = ListingSyncState.failed
            listing.sync_error = error
        db.commit()
        return PushResult(listing_id, error is None, error)

    def _name_draft(self, listing_id: int, error: str) -> PushResult:
        """Name a draft a failed create left, leaving the listing's state as it is."""
        db = self._db
        listing = self._locked(listing_id)
        if listing is not None:
            listing.sync_error = error
        db.commit()
        return PushResult(listing_id, False, error)

    def _end_refused(self, listing_id: int, exc: MarketplaceError) -> PushResult:
        """End a listing whose create was refused, withdrawn, the refusal kept.

        Settled (`ok`): nothing is on the marketplace and nothing will be
        sent, so it never takes a place in the retry queue. The refusal stays
        in `sync_error` for the owner to read.
        """
        db = self._db
        listing = db.get_one(Listing, listing_id)
        venue = listing.sales_venue.name
        error = _failure_text(exc, venue)
        offering_writes.end_offer(
            db, listing, note=f"withdrawn: {venue} refused the listing"
        )
        if listing.sales_lot is not None:
            # Never shown to a buyer: it can be put right and offered again.
            offering_writes.reopen_refused_lot(db, listing.sales_lot)
        listing.sync_state = ListingSyncState.ok
        listing.sync_error = error
        db.commit()
        return PushResult(listing_id, False, error)
