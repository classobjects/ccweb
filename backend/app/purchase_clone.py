# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Cloning a purchase: a repeat order from the same seller.

docs/specs/entry-panels-design.md, *Cloning a purchase*. The copy is the
purchase and every live item on it, with everything but what belongs to one
physical piece: a note's serial and what was read from it, and the grading
certificates. Each copy is a new item -- its own code, `ordered`, `held`,
with no labels, listings or history but its opening rows.

Columns are copied by leaving out the ones named here rather than by listing
the ones to copy, so a column added to an item later comes across too.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from . import image_links
from .classifier_defaults import refresh_items
from .field_sources import SERIAL_DISTRICT
from .item_descriptions import suggested_description
from .lifecycle_writes import record_initial_status, set_location
from .live import live_item
from .models import (
    Base,
    CoinDetail,
    CurrencyDetail,
    Disposition,
    Image,
    ImageRole,
    InventoryItem,
    ItemAttributeLink,
    ItemError,
    ItemFieldSource,
    ItemImage,
    ItemStatus,
    PurchaseOrder,
)
from .references import require_code

__all__ = ["clone_purchase"]

#: Item columns a copy does not take from its original: who it is, where it
#: stands in its own life, and what is written from the rest.
_ITEM_OWN = frozenset(
    {
        "id",
        "item_code",
        "purchase_order_id",
        "status_id",
        "disposition_id",
        "storage_location_id",
        "parent_item_id",
        "split_at",
        "deleted_at",
        "label_applied_at",
        "label_text",
        "label_stale",
        "label_waiting_at",
        "label_waiting_text",
        "in_label_batch",
        # Whether this piece goes for grading is decided on the piece in hand.
        "grading_flag",
        "description",
        # A repeat order is bought from a listing of its own: the old one's
        # address and item id would match it to the wrong order
        # (`app.ebay_orders`).
        "listing_url",
        "sellers_item_id",
        "version",
        "created_at",
        "updated_at",
    }
)

#: Detail columns of one physical piece: a note's serial, and what was typed
#: from looking that serial up.
_DETAIL_OWN = frozenset(
    {"inventory_item_id", "serial_number", "coolness_index", "star_run_size"}
)


def _copied(row: Base, own: frozenset[str]) -> dict[str, Any]:
    """The column values of `row` a copy takes: not its own, not computed."""
    table = type(row).__table__
    # Declared as a FromClause; every mapped class here is mapped to a Table.
    assert isinstance(table, Table)
    return {
        c.key: getattr(row, c.key)
        for c in table.columns
        if c.key not in own and c.computed is None
    }


def _clone_item(
    db: Session, source: InventoryItem, order_id: int, user_id: int
) -> InventoryItem:
    """A new item on `order_id` copied from `source`; flushed."""
    from_serial = set(
        db.scalars(
            select(ItemFieldSource.field_name).where(
                ItemFieldSource.inventory_item_id == source.id,
                ItemFieldSource.derived_by == SERIAL_DISTRICT,
            )
        )
    )
    values = _copied(source, _ITEM_OWN)
    values.update(
        purchase_order_id=order_id,
        status_id=require_code(db, ItemStatus, "ordered", "status"),
        disposition_id=require_code(db, Disposition, "held", "disposition"),
        description="",
    )
    item = InventoryItem(**values)
    db.add(item)
    db.flush()

    for model in (CoinDetail, CurrencyDetail):
        detail = db.get(model, source.id)
        if detail is not None:
            fields = _copied(detail, _DETAIL_OWN)
            for name in from_serial & fields.keys():
                fields[name] = None
            db.add(model(inventory_item_id=item.id, **fields))

    for field in db.scalars(
        select(ItemFieldSource).where(ItemFieldSource.inventory_item_id == source.id)
    ):
        if field.field_name not in from_serial:
            db.add(
                ItemFieldSource(
                    inventory_item_id=item.id,
                    field_name=field.field_name,
                    derived_by=field.derived_by,
                )
            )

    for error in db.scalars(
        select(ItemError).where(ItemError.inventory_item_id == source.id)
    ):
        db.add(
            ItemError(
                inventory_item_id=item.id,
                error_type_id=error.error_type_id,
                details=error.details,
                source=error.source,
                noted_by_id=user_id,
            )
        )

    # A person's links, and a person's removals; what a rule derived, it
    # derives again from the copy's own facts below -- without the serial.
    for link in db.scalars(
        select(ItemAttributeLink).where(
            ItemAttributeLink.inventory_item_id == source.id
        )
    ):
        if link.derived_by is None or link.removed_at is not None:
            db.add(
                ItemAttributeLink(
                    inventory_item_id=item.id,
                    item_attribute_id=link.item_attribute_id,
                    source=link.source,
                    derived_by=link.derived_by,
                    noted_by_id=user_id,
                    removed_at=link.removed_at,
                )
            )
    db.flush()

    photos = db.scalars(
        select(ItemImage)
        .where(ItemImage.inventory_item_id == source.id)
        .order_by(ItemImage.sort_order, ItemImage.id)
    )
    for photo in photos:
        image = db.get(Image, photo.image_id)
        role = db.get(ImageRole, photo.image_role_id) if photo.image_role_id else None
        if image is not None:
            image_links.attach(
                db,
                image=image,
                item=item,
                role=role.code if role else None,
                is_primary=photo.is_primary,
                sort_order=photo.sort_order,
            )

    if source.storage_location_id is not None:
        set_location(
            db,
            item,
            source.storage_location_id,
            user_id=user_id,
            note="cloned purchase",
        )
        db.flush()
    record_initial_status(
        db, item, user_id=user_id, note=f"cloned from {source.item_code}"
    )
    return item


def clone_purchase(
    db: Session,
    order: PurchaseOrder,
    *,
    order_number: str,
    ordered_on: date | None,
    user_id: int,
) -> PurchaseOrder:
    """A copy of `order` and its live items under `order_number`; not committed.

    The caller has checked the number is free for the vendor.
    """
    clone = PurchaseOrder(
        vendor_id=order.vendor_id,
        order_number=order_number,
        ordered_on=ordered_on,
        source_url=order.source_url,
        seller_id=order.seller_id,
        notes=order.notes,
    )
    db.add(clone)
    db.flush()

    sources = db.scalars(
        select(InventoryItem)
        .where(InventoryItem.purchase_order_id == order.id, live_item())
        .order_by(InventoryItem.id)
    ).all()
    items = [_clone_item(db, source, clone.id, user_id) for source in sources]

    refresh_items(db, [item.id for item in items])
    # The description reads the links just derived; production's session
    # does not autoflush.
    db.flush()
    for item in items:
        db.refresh(item)
        item.description = suggested_description(db, item) or ""
    db.flush()
    return clone
