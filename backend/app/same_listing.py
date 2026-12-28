# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Items already recorded from the listing an item is being entered from.

One purchase entered twice reads as two of the thing. While an item is being
entered the console asks this, and says what is already there; it never
refuses, since several are often bought from one listing.
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .live import live_item
from .models import InventoryItem, PurchaseOrder

__all__ = ["same_listing"]


def same_listing(
    db: Session, item: InventoryItem, sellers_item_id: str, *, limit: int = 3
) -> tuple[int, list[InventoryItem]]:
    """How many other live items came from this listing, and the first few.

    The listing is the seller's id for it with the item's own vendor, on any
    purchase: an order recorded twice has its items on two. This purchase's
    items come first. The pieces of the item's own lot are not others.
    """
    listing = sellers_item_id.strip()
    if not listing or item.purchase_order_id is None:
        return 0, []
    vendor = (
        select(PurchaseOrder.vendor_id)
        .where(PurchaseOrder.id == item.purchase_order_id)
        .scalar_subquery()
    )
    own_lot = item.parent_item_id or item.id
    where = (
        live_item(),
        InventoryItem.id != item.id,
        InventoryItem.id != own_lot,
        or_(
            InventoryItem.parent_item_id.is_(None),
            InventoryItem.parent_item_id != own_lot,
        ),
        InventoryItem.sellers_item_id == listing,
        InventoryItem.purchase_order_id.in_(
            select(PurchaseOrder.id).where(PurchaseOrder.vendor_id == vendor)
        ),
    )
    total = db.scalar(select(func.count()).select_from(InventoryItem).where(*where))
    items = db.scalars(
        select(InventoryItem)
        .where(*where)
        .order_by(
            InventoryItem.purchase_order_id != item.purchase_order_id,
            InventoryItem.item_code,
        )
        .limit(limit)
    )
    return total or 0, list(items)
