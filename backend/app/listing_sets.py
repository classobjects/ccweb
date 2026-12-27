# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A listing set: the store and its connected platforms, at one price.

An item, or a sales lot, may be active on the web store and on each
*connected* platform at once (spec, *Several platforms at once*,
`docs/specs/marketplace-listings-design.md`). The listings of one item, or
of one lot, that are active together are its **set**; nothing names the set,
it is simply the item's or the lot's active listings.
Every listing in a set has the same price (*One price*), and a sale on any of
them ends the rest as sold through it (*Sold everywhere, pages kept*) -- that
half lives in `offering_writes.end_offer`, because it is an ending, and
endings are that module's.

This module adds the set's own reads and writes: whether a platform is
connected, which listings make up a set, a price change across it, and the
owner's End everywhere. Every write goes through `offering_writes` for the
rows it is the single writer of (`listing.status`, the claims), and takes its
locks through `offering_writes.lock_for_sale`, the one owner of the
acquisition order. Nothing here calls a marketplace: a change one must hear
about is marked `sync_state = pending` (`mark_pending`), and the send runs
after the commit.

Functions never commit; the caller's request owns the transaction.
"""

from __future__ import annotations

from collections.abc import Collection
from decimal import Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from . import offering_writes
from .listing_prices import ListingPricesRefused, refuse_bad_prices
from .models import (
    Listing,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    SalesVenue,
    User,
)

__all__ = [
    "END_EVERYWHERE_NOTE",
    "end_everywhere",
    "is_connected",
    "mark_pending",
    "set_of",
    "set_price",
    "set_prices",
]

#: What the status history records for a listing ended by End everywhere.
END_EVERYWHERE_NOTE = "withdrawn everywhere"


def is_connected(db: Session, venue_id: int) -> bool:
    """Whether ccweb manages this platform: a connection, enabled, signed in.

    A platform without one is *hand-managed*, and keeps today's rules: an
    offer there pauses the store listing, and the item may be active nowhere
    else.
    """
    found = db.scalar(
        select(MarketplaceConnection.id).where(
            MarketplaceConnection.sales_venue_id == venue_id,
            MarketplaceConnection.is_enabled.is_(True),
            MarketplaceConnection.signed_out.is_(False),
        )
    )
    return found is not None


def set_prices(
    db: Session, item_ids: Collection[int]
) -> dict[int, tuple[Decimal, list[str]]]:
    """Each item's active set: the price it shares, and its platforms by name.

    The set an offer on the store or a connected platform joins, and whose
    price it takes (`offering_writes._joining_set`, *One price*): the item's
    active listings in the store and on connected platforms. An item in no
    such set is absent. One query for every item, for the Offer dialog.
    """
    if not item_ids:
        return {}
    rows = db.execute(
        select(Listing.inventory_item_id, Listing.price, SalesVenue.name)
        .join(SalesVenue, SalesVenue.id == Listing.sales_venue_id)
        .outerjoin(
            MarketplaceConnection,
            MarketplaceConnection.sales_venue_id == SalesVenue.id,
        )
        .where(
            Listing.inventory_item_id.in_(item_ids),
            Listing.status == ListingStatus.active,
            or_(
                SalesVenue.is_own_store.is_(True),
                and_(
                    MarketplaceConnection.is_enabled.is_(True),
                    MarketplaceConnection.signed_out.is_(False),
                ),
            ),
        )
        .order_by(Listing.id)
    ).all()
    found: dict[int, tuple[Decimal, list[str]]] = {}
    for item_id, price, name in rows:
        if item_id is None:
            continue
        if item_id in found:
            found[item_id][1].append(name)
        else:
            found[item_id] = (price, [name])
    return found


def mark_pending(db: Session, listing: Listing) -> None:
    """Mark a listing as having a change its marketplace has not heard yet.

    Only a listing ccweb sends: one already sent (`sync_state` set), or one
    on a platform connected now. A store listing, or one entered by hand on
    a hand-managed platform, has no marketplace to tell and stays null.
    Asking both halves matters for an ending: a listing ccweb sent to a
    platform since signed out must still be told when it signs back in.
    """
    if _sent_to_marketplace(db, listing):
        listing.sync_state = ListingSyncState.pending


def _sent_to_marketplace(db: Session, listing: Listing) -> bool:
    """Whether ccweb sends this listing to a marketplace (`mark_pending`)."""
    return listing.sync_state is not None or is_connected(db, listing.sales_venue_id)


def set_of(db: Session, listing: Listing) -> list[Listing]:
    """The item's or lot's active listings, this one included, in id order.

    The set of a listing that is not active is itself -- paused for a
    hand-managed offer, or ended -- because it belongs to no set: the active
    listings are some other offer's, and a price edit or an End everywhere
    on this row must never reach them. (`lock_for_sale` derives no items
    from such a row, so it would not even hold them.)
    """
    if listing.status is not ListingStatus.active:
        return [listing]
    same_subject = (
        Listing.sales_lot_id == listing.sales_lot_id
        if listing.sales_lot_id is not None
        else Listing.inventory_item_id == listing.inventory_item_id
    )
    return list(
        db.scalars(
            select(Listing)
            .where(
                same_subject,
                Listing.status == ListingStatus.active,
            )
            .order_by(Listing.id)
        ).all()
    )


def _refuse_price_on(listing: Listing, price: Decimal) -> None:
    """Raise `ListingPricesRefused` if this listing cannot take `price`.

    Its other prices stay as they are, so a store listing's minimum offer or
    discount still has to sit below the set's new price. The message names
    the listing, because it is not the one the owner edited.
    """
    venue = listing.sales_venue
    try:
        refuse_bad_prices(
            listing_format=listing.format,
            price=price,
            buy_now_price=listing.buy_now_price,
            minimum_offer=listing.minimum_offer,
            venue_name=venue.name,
            supports_buy_now=venue.supports_buy_now,
            discount_price=listing.discount_price,
            discount_starts=listing.discount_starts,
            discount_ends=listing.discount_ends,
            own_store=venue.is_own_store,
        )
    except ListingPricesRefused as bad:
        raise ListingPricesRefused(f"listing #{listing.id}: {bad}") from bad


def set_price(db: Session, listing: Listing, price: Decimal) -> list[Listing]:
    """Set `price` on every listing in the set; return the ones that changed.

    Each changed listing ccweb sends to a marketplace is marked pending
    (`mark_pending`); the store keeps the new price whatever a marketplace
    later answers.

    The set's rows are taken through `offering_writes.lock_for_sale` and
    re-read before anything is decided, so a sale or an ending that won the
    race is seen. Every *other* listing in the set is judged against the new
    price first (`ListingPricesRefused`, naming it), and nothing is written
    if one refuses. Not flushed: the caller's commit writes it, so an edit
    that changes the price and other fields of one listing is one UPDATE
    and one version step. The listing handed in is the caller's to judge, because
    the caller may be changing its other prices in the same edit:
    `routers.offers.update_listing` judges it with every field the edit sets.
    """
    locked = offering_writes.lock_for_sale(db, listing_ids=[listing.id])
    listing = locked.listings[listing.id]
    rows = set_of(db, listing)
    changed = [row for row in rows if row.price != price]
    for row in changed:
        if row.id != listing.id:
            _refuse_price_on(row, price)
    # Every read before the first write: a query after one would autoflush
    # it, and the caller's own edit of this listing would then be a second
    # UPDATE and a second version step.
    sent = {row.id: _sent_to_marketplace(db, row) for row in changed}
    for row in changed:
        row.price = price
        if sent[row.id]:
            row.sync_state = ListingSyncState.pending
    return changed


def end_everywhere(db: Session, listing: Listing, *, by: User) -> list[Listing]:
    """End the listing's whole set, withdrawn; return the listings it ended.

    The owner's End everywhere (spec, *The owner's own ending*): every
    active listing of the item, each through `offering_writes.end_offer`
    with `sold=False`, so each gets `end_reason = withdrawn`, each connected
    one is marked pending to be taken down on its marketplace, and the item
    goes back to `held` once nothing offers it. A lot dissolves with the
    last of its listings.

    `by` is the administrator who asked; the route passes the signed-in
    user. Nothing records it yet: the status history has no column for a
    person, and the other ending paths record none either.

    The rows are taken in one `lock_for_sale` pass first -- the item, then
    every listing holding it, in the canonical order -- so each `end_offer`
    below re-locks rows already held. A listing already ended is left alone
    and not returned.
    """
    locked = offering_writes.lock_for_sale(
        db, listing_ids=[listing.id], including_paused=True
    )
    listing = locked.listings[listing.id]
    ended: list[Listing] = []
    for row in set_of(db, listing):
        if row.status is ListingStatus.ended:
            continue
        offering_writes.end_offer(db, row, note=END_EVERYWHERE_NOTE)
        ended.append(row)
    return ended
