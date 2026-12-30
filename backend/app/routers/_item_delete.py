# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Deleting an item: the rules that refuse it, and what is written.

Shared by the two routes that delete one: the item's own, and a purchase's,
which deletes the items on it (`acquisitions.delete_purchase_order`).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import field_changes, lot_writes, sale_state
from ..models import InventoryItem, PurchaseOrder, Vendor


def purchase_label(db: Session, order: PurchaseOrder) -> str:
    """A purchase as an item's History names it: vendor and number, or its id.

    The id stands in for a number a purchase never had, so a move between
    two unnumbered purchases still says which two.
    """
    vendor = db.get(Vendor, order.vendor_id)
    named = order.order_number or f"#{order.id}"
    return f"{vendor.name} {named}" if vendor is not None else named


def refuse_delete(db: Session, item: InventoryItem) -> None:
    """409 for an item that must stay in the record.

    The caller holds the item's row, so nothing it asks about can change
    before the delete is written.

    Guarded three times, because every failure is silent. A lot with pieces
    holds the cost basis they were allocated from, and deleting it would
    leave four coins descended from nothing. An item that has ever been
    offered is referenced by the offer -- and through it by any order --
    which would then point at a row the reports exclude. An item in a sales
    lot is a coin the group still names, and deleting it would leave the lot
    offering something no view can find.

    The offer guard is permanent, not a "do this first": any offer refuses,
    ended ones included, and nothing removes a listing row (no endpoint deletes one, and
    `offer_claim` references the row `ON DELETE RESTRICT` anyway). That is the
    intended rule -- once a coin has been offered, the offer is part of the
    sales history -- so the message says so rather than naming a step that
    cannot clear it.

    It asks `sale_state.ever_offered`, not a query of its own:
    `Listing.inventory_item_id == item.id` can never match a lot listing,
    whose `inventory_item_id` is null, so a coin offered only inside a lot
    would be deleted silently. The shared predicate also covers the next
    shape of offer: the claim half it reads is written one row per member.

    The lot guard is the clearable one, and deliberately separate -- but
    `lot_holding` matches *any* lot with an open membership, `offered`
    included, not only `assembling`. A member of a lot that is currently
    offered therefore matches both guards, and the order below is
    load-bearing: the permanent guard has to run first, or that coin would be
    told "take it out of the lot first" -- a remedy `remove_member` refuses
    for exactly that lot state (`lot_writes._refuse_unless_assembling`),
    naming a step that cannot clear it. `tests/test_inventory_delete.py`'s
    `test_an_offered_lot_s_member_cannot_be_deleted` pins this order; swap
    the two blocks and it goes red while its
    `test_an_item_in_an_assembling_lot_cannot_be_deleted` -- whose lot never
    matches the permanent guard -- stays green.

    Only an `assembling` lot reaches the clearable message in practice: a
    coin whose lot has been offered, sold or dissolved is caught by the
    permanent guard above first, and `remove_member` itself refuses every
    lot state but `assembling`.
    """
    pieces = db.scalar(
        select(func.count())
        .select_from(InventoryItem)
        .where(InventoryItem.parent_item_id == item.id)
    )
    if pieces:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{item.item_code} has {pieces} piece(s) split from it and "
                f"cannot be deleted. Detach them first."
            ),
        )

    # Order is load-bearing: `lot_holding` below also matches an `offered`
    # lot's member, and its message names a remedy (`remove_member`) that
    # refuses every lot state but `assembling`. Asking the permanent guard
    # first is what keeps that member from being told a step that cannot
    # clear it. See the docstring above and
    # `test_an_offered_lot_s_member_cannot_be_deleted`.
    if item.id in sale_state.ever_offered(db, [item.id]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{item.item_code} has been offered and cannot be deleted. "
                f"An item that has ever been offered -- on its own or inside "
                f"a sales lot -- stays in the record permanently: ending the "
                f"listing takes it off sale but does not remove it, because "
                f"the offer is part of the business's sales history."
            ),
        )

    in_lot = lot_writes.lot_holding(db, item.id)
    if in_lot is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{item.item_code} is in sales lot #{in_lot.id} "
                f"({in_lot.title}) and cannot be deleted. Take it out of the "
                f"lot first."
            ),
        )


def mark_deleted(
    db: Session, item: InventoryItem, *, user_id: int, at: datetime
) -> None:
    """Soft delete the item, in its change log like an edit.

    So its History says who deleted it and when.
    """
    item.deleted_at = at
    field_changes.record(
        db,
        item.id,
        {"deleted_at": None},
        {"deleted_at": at.isoformat()},
        ["deleted_at"],
        user_id=user_id,
        at=at,
    )
