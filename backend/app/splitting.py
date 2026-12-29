# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Breaking a lot into the pieces it is made of.

A tube of twenty rounds, a roll of cents, a mint set: bought as one thing,
often sold as many. Splitting creates one item per piece and divides the lot's
cost between them, so each piece carries a cost basis that traces to the
purchase it actually came from.

**Two ways to divide the money, and the choice is not cosmetic.**

`equal` gives every piece the same share. Right when the pieces are
interchangeable -- twenty identical one-ounce rounds.

`relative` divides in proportion to a value supplied per piece. Right when they
are not. A 1964 mint set contains a cent and a half dollar; charging them the
same cost basis would make the cent look like a catastrophic loss and the half
a windfall, and both figures would be wrong on a return.

The relative basis is the caller's to choose -- face value, melt value, a
catalog price. This module takes the numbers and does not opine on where they
came from, except to record them. It is worth being explicit that proportional
value is a convention, not a measurement: it does not know that one coin in the
set is the key date and the rest are common. It is a defensible way to divide a
cost, not a valuation.

**The parent is kept, never deleted.** It holds the purchase order, the price
actually paid and the item code a receipt refers to. It is marked `split_at`
and must then be excluded from anything that counts inventory or money --
otherwise the lot and its pieces are both counted, and the collection appears
to have cost twice what it did.

**A split can be undone** (`undo_split`) while its pieces are still only
pieces: the lot becomes an item again and the pieces are deleted. Once one
of them has been offered, or has left the collection, it cannot.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import field_changes, item_kinds, lot_writes, offering_writes, sale_state
from .allocation import allocate
from .lifecycle_writes import record_initial_status, set_location
from .models import (
    CoinDetail,
    CurrencyDetail,
    Disposition,
    InventoryItem,
    ItemFieldChange,
    ItemImage,
    ItemStatusHistory,
    Listing,
    ListingStatus,
    LocationHistory,
    ProvenanceSource,
    SalesLotStatus,
    SalesOrderItem,
)

__all__ = [
    "EQUAL",
    "RELATIVE",
    "SplitError",
    "SplitPiece",
    "UndoPiece",
    "split_item",
    "take_out",
    "undo_pieces",
    "undo_split",
]

EQUAL = "equal"
RELATIVE = "relative"
MODES = (EQUAL, RELATIVE)
#: How a take-out divides the cost, as a piece's `split_mode` records it:
#: per piece, like `EQUAL`, between the pieces taken and those left.
TAKEN_OUT = "taken_out"

#: Columns a piece inherits from the lot unless the caller overrides them.
#: Weight is per piece already, so it carries over unchanged -- each round out
#: of a tube of one-ounce rounds still weighs an ounce.
INHERITED = (
    "item_kind_id",
    "denomination_id",
    "bullion_form_id",
    "set_form_id",
    "country_id",
    "year_start",
    "year_end",
    "no_date",
    "strike_type_id",
    "grade_id",
    "grade_designation_id",
    "grading_service_id",
    "authenticity_id",
    "status_id",
    "valuation_basis_id",
    "composition_id",
    "metal_id",
    "fineness",
    "gross_weight_ozt",
    "fine_weight_ozt",
    "weight_note",
    "purchase_order_id",
    # The listing the lot was bought from is every piece's listing: eBay's
    # item id is how a piece is traced back to it (app.ebay_orders).
    "listing_url",
    "sellers_item_id",
    "tax_rate",
    "tax_includes_shipping",
    "description",
)


class SplitError(ValueError):
    """The lot cannot be split as asked."""


@dataclass
class SplitPiece:
    """One piece to create."""

    source_title: str
    piece_count: int = 1
    #: The value of ONE piece, on whatever basis the caller chose. Only used
    #: in `relative` mode.
    relative_value: Decimal | None = None
    #: Resolved column values overriding what the piece would inherit.
    overrides: dict[str, Any] = field(default_factory=dict)


@dataclass
class UndoPiece:
    """One piece an undone split would delete, and what would go with it."""

    item: InventoryItem
    #: The fields changed on it since the split, by their names in the
    #: change log; `status` and `storage_location_id` for its moves.
    changed: list[str]
    photographs: int


def _weights(pieces: list[SplitPiece], mode: str) -> list[Decimal]:
    """How much of the cost each piece should carry.

    Weight is per-piece value times the number of pieces, so a child holding
    three coins carries three coins' worth. In `equal` mode every piece is
    worth 1, which reduces the weight to simply the count -- so an equal split
    is per *piece*, not per *row*.
    """
    if mode == EQUAL:
        return [Decimal(piece.piece_count) for piece in pieces]

    missing = [p.source_title for p in pieces if p.relative_value is None]
    if missing:
        raise SplitError(
            "relative mode needs a relative_value for every piece; missing "
            f"for: {missing}"
        )
    if any(p.relative_value is not None and p.relative_value < 0 for p in pieces):
        raise SplitError("relative_value cannot be negative")

    weights: list[Decimal] = []
    for piece in pieces:
        relative = piece.relative_value
        # Guaranteed by the `missing` check above; asserted so the type
        # checker sees it and so a future edit that drops that check fails
        # loudly rather than multiplying by None.
        assert relative is not None
        weights.append(Decimal(relative) * piece.piece_count)
    if not any(weights):
        # Every piece worth nothing leaves no proportion to follow. The split
        # is then an equal one, per piece as `equal` mode's is: left to
        # `allocate`'s own fallback it would be per row, and a child holding
        # three coins would carry one coin's share.
        return _weights(pieces, EQUAL)
    return weights


def _refuse_lot_or_pieces(parent: InventoryItem, pieces: list[SplitPiece]) -> None:
    """Raise `SplitError` for a lot, as locked, or pieces no split can go ahead with."""
    if parent.deleted_at is not None:
        # A deleted row is one that should never have existed; its pieces
        # would come out live, and every view that excludes it would count
        # them.
        raise SplitError(f"{parent.item_code} has been deleted and cannot be split")
    if parent.split_at is not None:
        raise SplitError(f"{parent.item_code} has already been split")
    if parent.parent_item_id is not None:
        # Allowing this would make cost basis a tree to walk rather than a
        # single hop, for no case that has come up.
        raise SplitError(
            f"{parent.item_code} is itself a piece of a lot; split the lot"
        )
    if any(count < 1 for count in (p.piece_count for p in pieces)):
        raise SplitError("every piece must hold at least one item")


def _refuse_sold_or_offered_in_lot(db: Session, parent: InventoryItem) -> None:
    """Raise `SplitError` for an item in an order, or in a lot on offer.

    Both a split and a take-out divide the item's cost, so both are refused
    for the reasons below.
    """
    sold = db.scalar(
        select(SalesOrderItem.id)
        .join(Listing, Listing.id == SalesOrderItem.listing_id)
        .where(sale_state.sold_this_item(parent.id))
        .limit(1)
    )
    if sold is not None:
        # Order history points at the lot. Splitting it now would leave a sold
        # line referring to something that no longer exists as sold.
        #
        # `sale_state.sold_this_item`, not `listing.inventory_item_id` on its
        # own: that column is NULL on a lot listing, so it would miss a lot
        # sale and let a coin sold inside a lot be split. The line's share
        # still credits the whole cost to this parent while `allocate` below
        # hands that same cost to the children, so the realized gain and the
        # cost basis would both double-count. No other guard covers it --
        # `routers.inventory.split` narrows `sale_state.guard` to
        # `kinds={"listing"}` precisely because this check is the
        # unconditional one, and after a lot sale the claims are released and
        # the listing ended, so the listing half finds nothing either.
        raise SplitError(f"{parent.item_code} appears in an order and cannot be split")

    # The sibling of the check above, one step earlier in the lifecycle: that
    # one refuses a coin already **sold** inside a lot, this one a coin still
    # **offered** inside one. `listing.inventory_item_id` is NULL on a lot
    # listing, so a lot is invisible to any predicate built on it. The listing
    # loop at the end of this function asks that column, deliberately: its
    # job is to end an item's *own* listings, and a lot listing is not one.
    # So nothing there ends the lot's offer.
    #
    # `sale_state.guard` does not stop it either: it warns, because
    # `sale_state._offering` reads claims and so is lot-aware, but an
    # acknowledged split passes. Without this refusal the coin would be split
    # while the lot went on offering it: listing `active`, lot `offered`,
    # membership open, claim `active`, and `offered_items` still naming a
    # parent with `split_at` set. A buyer would be looking at a group
    # containing a coin that no longer exists as a whole item -- while
    # `offering_writes._refuse_unofferable` refuses to offer a split item and
    # `lot_writes._refuse_unofferable` refuses to put one into a lot.
    #
    # Unconditional, like the order check above and unlike
    # `sale_state.guard`: `acknowledge_for_sale` is for changes a buyer
    # should be told about, not for ones that leave the offer describing
    # something untrue. Only `offered` refuses, exactly as
    # `offering_writes._refuse_grouped` scopes the same rule -- an
    # `assembling` lot has been shown to nobody, and offering it afterwards
    # refuses the split member by name.
    #
    # `lot_writes.lot_holding` rather than a query of its own, so "already in
    # a lot" keeps the one definition `_refuse_grouped` and
    # `routers.inventory.delete_item` also use.
    holding_lot = lot_writes.lot_holding(db, parent.id)
    if holding_lot is not None and holding_lot.status is SalesLotStatus.offered:
        raise SplitError(
            f"{parent.item_code} is in lot #{holding_lot.id}, which is offered: "
            "end or dissolve the lot before splitting it"
        )


def _make_piece(
    db: Session,
    parent: InventoryItem,
    piece: SplitPiece,
    cost: Decimal,
    ship: Decimal,
    *,
    lot_id: int,
    mode: str,
    held: int,
    currency_kind_id: int | None,
    user_id: int | None,
    note: str,
) -> InventoryItem:
    """One new piece of `parent`, carrying `cost` and `ship`, with its rows.

    `lot_id` is the piece's `parent_item_id`: `parent` itself for a split,
    and for a take-out the lot `parent` came from, if it came from one, so
    every piece is one step from its lot (`take_out`). `note` opens the
    piece's status and location history.
    """
    values = {column: getattr(parent, column) for column in INHERITED}
    # Packaging is copied from the lot here, and overridden a line later
    # if the caller asked. `storage_form_id` is deliberately absent from
    # INHERITED so that this copy is the only thing that sets it, which
    # is what leaves `piece.overrides` free to replace it --
    # `routers.inventory._to_piece` sends "single" for exactly that
    # reason, since pieces come out of a tube or a set individually.
    values["storage_form_id"] = parent.storage_form_id
    values.update(piece.overrides)

    child = InventoryItem(
        **values,
        parent_item_id=lot_id,
        source_title=piece.source_title,
        piece_count=piece.piece_count,
        disposition_id=held,
        item_cost=cost,
        shipping_cost=ship,
        source=ProvenanceSource.derived,
        attributes={
            **(parent.attributes or {}),
            "split_from": parent.item_code,
            "split_mode": mode,
            # The number the allocation actually used, kept so the
            # division can be re-checked later without guessing at what
            # basis someone had in mind.
            **(
                {"split_relative_value": str(piece.relative_value)}
                if piece.relative_value is not None
                else {}
            ),
        },
    )
    db.add(child)
    db.flush()

    # Every item in the collection has exactly one detail row, and a piece
    # is an item. Created empty rather than copied from the parent's: a
    # lot's detail row describes the lot, so copying it would write the
    # seller's guess into exactly the fields someone is about to fill in
    # by examining this piece.
    detail_model = (
        CurrencyDetail if child.item_kind_id == currency_kind_id else CoinDetail
    )
    db.add(detail_model(inventory_item_id=child.id))

    # This writes the OPENING row for a newly created item, not a
    # transition -- `from_status_id=None` is how the schema says so.
    # `lifecycle_writes.set_status` is for changes to a status that
    # already exists; a status change from here on must go through it.
    record_initial_status(db, child, user_id=user_id, note=note)
    # A piece starts where its lot was kept. Through `set_location`, not
    # as an inherited column, so the piece's location history opens with
    # the row that says so; a lot kept nowhere moves nothing.
    set_location(
        db,
        child,
        parent.storage_location_id,
        user_id=user_id,
        note=note,
    )
    return child


def split_item(
    db: Session,
    parent: InventoryItem,
    pieces: list[SplitPiece],
    mode: str = EQUAL,
    *,
    user_id: int | None = None,
) -> list[InventoryItem]:
    """Break `parent` into `pieces`, dividing its cost between them.

    `user_id` is who split it: each piece's opening status and first move
    name them, and so does the lot's change-log row for `split_at`.

    Raises `SplitError` for an unknown mode, fewer than two pieces, a lot
    deleted, a lot already split, a lot that is itself a piece, a piece
    holding less than one item, a `relative` split with a value missing or
    negative, a lot that appears in an order -- sold on its own or inside a
    sales lot -- or **an open member of a sales lot that is currently
    offered**, and `AllocationError` from `allocate` if the cost cannot be
    divided. `routers.inventory` catches only the first, so an
    `AllocationError` here is a 500.

    The last two are a pair -- sold inside a lot, and offered inside one --
    and neither is negotiable by `acknowledge_for_sale`, unlike the listing
    warning `routers.inventory.split` raises before calling this. See each
    check for why.

    `mode` is `EQUAL` or `RELATIVE`; anything else is a `SplitError`. The
    API edge constrains it further (`SplitRequest.mode` carries a pattern),
    so the type here is weaker than the contract one layer out.
    """
    if mode not in MODES:
        raise SplitError(f"unknown mode {mode!r}; expected one of {MODES}")
    if len(pieces) < 2:
        raise SplitError("splitting into fewer than two pieces does nothing")

    # Lock the lot before deciding whether it can be split.
    #
    # Without this, two people splitting the same tube at the same moment both
    # read split_at as NULL, both pass the check, and the lot is broken up
    # twice -- eight pieces from four, and the cost basis allocated twice over.
    # This is a check-then-act on a single row, which is what SELECT ... FOR
    # UPDATE is for: the second caller waits, then sees the first one's work.
    #
    # Pessimistic here rather than optimistic because the whole operation is
    # one short transaction with nothing for a human to merge -- unlike an
    # edit form, which is held open for minutes.
    # refresh() rather than a fresh select(): a select returns the object
    # already in the identity map *without* re-reading its columns, so the
    # lock would be taken and then the decision made on the stale values this
    # session loaded before waiting for it -- which is precisely the race.
    db.refresh(parent, with_for_update=True)

    _refuse_lot_or_pieces(parent, pieces)

    _refuse_sold_or_offered_in_lot(db, parent)

    weights = _weights(pieces, mode)
    costs = allocate(parent.item_cost, weights)
    shipping = allocate(parent.shipping_cost, weights)

    now = datetime.now(UTC)
    # `.one()`: a vocabulary row that is not there fails the split loudly,
    # rather than leaving every piece with no disposition or a coin's detail.
    held = db.scalars(select(Disposition.id).where(Disposition.code == "held")).one()

    # Resolved once rather than per piece: a fifty-way split would otherwise
    # run fifty identical lookups.
    currency_kind_id = item_kinds.currency_kind_id(db)

    children = [
        _make_piece(
            db,
            parent,
            piece,
            cost,
            ship,
            lot_id=parent.id,
            mode=mode,
            held=held,
            currency_kind_id=currency_kind_id,
            user_id=user_id,
            note=f"split from {parent.item_code}",
        )
        for piece, cost, ship in zip(pieces, costs, shipping, strict=True)
    ]

    # The lot is no longer a thing anyone holds. Its listings end through
    # `offering_writes`, the only writer of listing status and claims, so the
    # claims that held the lot are released with them.
    parent.split_at = now
    # In the change log like an edit, so the lot's History says who split
    # it and when.
    field_changes.record(
        db,
        parent.id,
        {"split_at": None},
        {"split_at": now.isoformat()},
        ["split_at"],
        user_id=user_id,
        at=now,
    )
    # Flushed before the ending, not after. `end_offer` locks and re-reads the
    # items it affects with `populate_existing=True` (`offering_writes._lock_items`),
    # and the parent is one of them -- an assignment still sitting in the
    # session is overwritten by that re-read and lost. The lot would then
    # keep its pieces and still look unsplit.
    #
    # Nothing here flushes it implicitly: `SessionLocal` sets
    # `autoflush=False`. The test suite runs with autoflush on, so the query
    # below would flush it there and the fault never appears -- which is why
    # the regression test turns autoflush off by hand.
    db.flush()
    for listing in db.scalars(
        select(Listing).where(
            Listing.inventory_item_id == parent.id,
            Listing.status != ListingStatus.ended,
        )
    ).all():
        offering_writes.end_offer(db, listing, note="item split into pieces")

    db.flush()
    return children


def take_out(
    db: Session,
    item: InventoryItem,
    count: int,
    *,
    single_form_id: int,
    user_id: int | None = None,
) -> InventoryItem:
    """Take `count` pieces out of `item` as an item of their own; `item` stays.

    A roll used a round at a time. Splitting would end the roll as an item
    and give every round a code at once; this leaves the roll as it is --
    its code, its label, its place -- holding `count` fewer pieces, and the
    pieces taken out become one new item of `count` pieces, packaged as
    single pieces. Taken out one at a time, each round becomes an item as it
    is used, and whatever is left can still be split into pieces.

    The roll's cost and shipping are divided per piece, as an equal split
    divides them: the new item carries `count` pieces' share and the roll
    keeps the rest, so the two always add up to what the roll carried. The
    roll's History records its new piece count, cost and shipping.

    **Every piece is one step from its lot.** The new item's
    `parent_item_id` is the roll; or, for a roll that is itself a piece of a
    lot, that lot. The reports that look one step up -- a piece's receipt,
    a lot's pieces -- then find it as they find any other piece.

    Raises `SplitError` for an item deleted or split, a count that is not
    at least one and fewer than the pieces it holds, an item in an order,
    or one in a lot that is on offer.
    """
    # Locked and re-read, as `split_item` does: two take-outs at once would
    # otherwise both divide the same cost.
    db.refresh(item, with_for_update=True)
    if item.deleted_at is not None:
        raise SplitError(f"{item.item_code} has been deleted")
    if item.split_at is not None:
        raise SplitError(f"{item.item_code} has been split into pieces")
    if count < 1 or count >= item.piece_count:
        raise SplitError(
            f"{item.item_code} holds {item.piece_count}: take out at least 1 "
            f"and fewer than {item.piece_count}"
        )
    _refuse_sold_or_offered_in_lot(db, item)

    rest = item.piece_count - count
    weights = [Decimal(count), Decimal(rest)]
    taken_cost, kept_cost = allocate(item.item_cost, weights)
    taken_ship, kept_ship = allocate(item.shipping_cost, weights)

    held = db.scalars(select(Disposition.id).where(Disposition.code == "held")).one()
    piece = SplitPiece(
        source_title=item.source_title,
        piece_count=count,
        overrides={"storage_form_id": single_form_id},
    )
    child = _make_piece(
        db,
        item,
        piece,
        taken_cost,
        taken_ship,
        lot_id=item.parent_item_id or item.id,
        mode=TAKEN_OUT,
        held=held,
        currency_kind_id=item_kinds.currency_kind_id(db),
        user_id=user_id,
        note=f"taken out of {item.item_code}",
    )

    now = datetime.now(UTC)
    before = {
        "piece_count": item.piece_count,
        "item_cost": str(item.item_cost),
        "shipping_cost": str(item.shipping_cost),
    }
    item.piece_count = rest
    item.item_cost = kept_cost
    item.shipping_cost = kept_ship
    field_changes.record(
        db,
        item.id,
        before,
        {
            "piece_count": rest,
            "item_cost": str(kept_cost),
            "shipping_cost": str(kept_ship),
        },
        list(before),
        user_id=user_id,
        at=now,
    )
    db.flush()
    return child


#: How the opening rows of a piece's location history are noted
#: (`_make_piece`); any other row is a move somebody made.
_OPENING_NOTES = ("split from ", "taken out of ")

#: Logged on a piece without being an edit of it: a lot moves to another
#: purchase whole, its pieces with it.
_NOT_ENTERED = frozenset({"deleted_at", "parent_item_id", "purchase_order_id"})


def _split_children(db: Session, lot: InventoryItem) -> list[InventoryItem]:
    """The undeleted items `lot`'s split made, oldest first.

    A piece taken out of the lot *before* it was split has the lot as its
    parent too, but its share of the cost left the lot then: it is an item
    of its own and stays one. A piece taken out of one of the split's pieces
    carries part of that piece's cost, so it goes with them.
    """
    children = db.scalars(
        select(InventoryItem)
        .where(
            InventoryItem.parent_item_id == lot.id,
            InventoryItem.deleted_at.is_(None),
        )
        .order_by(InventoryItem.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return [
        child
        for child in children
        if not (
            (child.attributes or {}).get("split_mode") == TAKEN_OUT
            and (child.attributes or {}).get("split_from") == lot.item_code
        )
    ]


def _refuse_undo(db: Session, lot: InventoryItem, pieces: list[InventoryItem]) -> None:
    """Raise `SplitError` when the lot's pieces can no longer become the lot."""
    detached = db.scalars(
        select(InventoryItem.item_code)
        .where(
            InventoryItem.attributes["split_from"].astext == lot.item_code,
            InventoryItem.attributes["split_mode"].astext.in_(MODES),
            InventoryItem.parent_item_id.is_(None),
            InventoryItem.deleted_at.is_(None),
        )
        .order_by(InventoryItem.id)
    ).all()
    if detached:
        # It would stay an item and the lot would carry its cost as well.
        raise SplitError(
            f"{', '.join(detached)} was detached from {lot.item_code}, so the "
            "split cannot be undone"
        )
    ever = sale_state.ever_offered(db, [piece.id for piece in pieces])
    offered = [piece.item_code for piece in pieces if piece.id in ever]
    if offered:
        # The same rule as a delete: an offer is sales history, and the item
        # it names has to stay.
        raise SplitError(
            f"{', '.join(offered)} has been offered for sale, so the split "
            "cannot be undone"
        )
    held = db.scalars(select(Disposition.id).where(Disposition.code == "held")).one()
    gone = [piece.item_code for piece in pieces if piece.disposition_id != held]
    if gone:
        raise SplitError(
            f"{', '.join(gone)} is no longer in the collection, so the split "
            "cannot be undone"
        )
    for piece in pieces:
        holding = lot_writes.lot_holding(db, piece.id)
        if holding is not None:
            raise SplitError(
                f"{piece.item_code} is in sales lot #{holding.id} "
                f"({holding.title}): take it out of the lot first"
            )


def undo_pieces(db: Session, lot: InventoryItem) -> list[UndoPiece]:
    """What undoing `lot`'s split would delete, with what was entered since.

    Locks the lot and its pieces, so what it reports holds until the caller
    commits. Raises `SplitError` for a lot deleted or not split, or when a
    piece was detached, was ever offered, has left the collection or is in a
    sales lot.
    """
    db.refresh(lot, with_for_update=True)
    if lot.deleted_at is not None:
        raise SplitError(f"{lot.item_code} has been deleted")
    if lot.split_at is None:
        raise SplitError(f"{lot.item_code} is not split")
    pieces = _split_children(db, lot)
    _refuse_undo(db, lot, pieces)
    ids = [piece.id for piece in pieces]

    changed: dict[int, set[str]] = {item_id: set() for item_id in ids}
    for item_id, name in db.execute(
        select(ItemFieldChange.inventory_item_id, ItemFieldChange.field_name)
        .where(
            ItemFieldChange.inventory_item_id.in_(ids),
            ItemFieldChange.field_name.not_in(_NOT_ENTERED),
        )
        .distinct()
    ).tuples():
        changed[item_id].add(name)
    for item_id in db.scalars(
        select(ItemStatusHistory.inventory_item_id).where(
            ItemStatusHistory.inventory_item_id.in_(ids),
            ItemStatusHistory.from_status_id.is_not(None),
        )
    ):
        changed[item_id].add("status")
    for item_id, note in db.execute(
        select(LocationHistory.inventory_item_id, LocationHistory.note).where(
            LocationHistory.inventory_item_id.in_(ids)
        )
    ).tuples():
        if not (note or "").startswith(_OPENING_NOTES):
            changed[item_id].add("storage_location_id")
    photographs = dict(
        db.execute(
            select(ItemImage.inventory_item_id, func.count())
            .where(ItemImage.inventory_item_id.in_(ids))
            .group_by(ItemImage.inventory_item_id)
        )
        .tuples()
        .all()
    )
    return [
        UndoPiece(
            item=piece,
            changed=sorted(changed[piece.id]),
            photographs=photographs.get(piece.id, 0),
        )
        for piece in pieces
    ]


def undo_split(
    db: Session,
    lot: InventoryItem,
    *,
    discard_changes: bool = False,
    user_id: int | None = None,
) -> list[UndoPiece]:
    """Make a split lot one item again and delete its pieces; returns them.

    The lot comes back as it was when it was split: its cost was never
    divided on its own record, only copied out in shares, so nothing is
    added back up. An offer the split ended stays ended. The pieces are
    detached and soft deleted, each with its History, so the lot can be
    split again and can itself be deleted.

    Raises `SplitError` for whatever `undo_pieces` refuses, and, unless
    `discard_changes`, when anything was entered on a piece since the split:
    deleting the piece takes it out of sight.
    """
    pieces = undo_pieces(db, lot)
    entered = [p.item.item_code for p in pieces if p.changed or p.photographs]
    if entered and not discard_changes:
        raise SplitError(
            f"{', '.join(entered)} has been changed or photographed since the "
            "split, and undoing it would discard that"
        )
    now = datetime.now(UTC)
    field_changes.record(
        db,
        lot.id,
        {"split_at": lot.split_at.isoformat() if lot.split_at else None},
        {"split_at": None},
        ["split_at"],
        user_id=user_id,
        at=now,
    )
    lot.split_at = None
    for piece in pieces:
        field_changes.record(
            db,
            piece.item.id,
            {"parent_item_id": lot.item_code, "deleted_at": None},
            {"parent_item_id": None, "deleted_at": now.isoformat()},
            ["parent_item_id", "deleted_at"],
            user_id=user_id,
            at=now,
        )
        piece.item.parent_item_id = None
        piece.item.deleted_at = now
    db.flush()
    return pieces
