# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An item's catalog numbers: Criswell NC-125, Pick 123a, KM 112.

Several per item, each a catalog from the `catalog` vocabulary and a number
typed as that catalog prints it. Nothing reads a meaning out of the number:
it is kept, shown, searched and logged. A note's Friedberg number is not one
of these; it has its own field, linked to the note catalog
(docs/specs/catalog-numbers-design.md).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Catalog, InventoryItem, ItemCatalogNumber
from .references import code_to_id
from .schemas import CatalogNumber

__all__ = ["held", "replace"]

#: The field an unknown or retired catalog is refused under.
FIELD = "catalog_numbers"


def held(db: Session, item_id: int) -> list[CatalogNumber]:
    """The item's catalog numbers, in the order they were recorded."""
    rows = db.execute(
        select(Catalog.code, ItemCatalogNumber.number)
        .join(Catalog, Catalog.id == ItemCatalogNumber.catalog_id)
        .where(ItemCatalogNumber.inventory_item_id == item_id)
        .order_by(ItemCatalogNumber.id)
    ).tuples()
    return [CatalogNumber(catalog=code, number=number) for code, number in rows]


def replace(db: Session, item: InventoryItem, numbers: list[CatalogNumber]) -> bool:
    """Make the item's catalog numbers exactly `numbers`; whether anything changed.

    A number already held keeps its row. One no longer listed is deleted, a
    new one added after those kept. An unknown catalog is refused (422), and
    so is a retired one, unless the item already holds a number in it: a
    form showing an old record sends it back unchanged.
    """
    rows = list(
        db.scalars(
            select(ItemCatalogNumber).where(
                ItemCatalogNumber.inventory_item_id == item.id
            )
        )
    )
    held_catalogs = {row.catalog_id for row in rows}
    wanted: list[tuple[int, str]] = []
    for entry in numbers:
        found = db.scalar(select(Catalog.id).where(Catalog.code == entry.catalog))
        keep = found if found in held_catalogs else None
        catalog_id = code_to_id(db, Catalog, entry.catalog, FIELD, keep=keep)
        assert catalog_id is not None  # a CatalogNumber's catalog is never blank
        wanted.append((catalog_id, entry.number))
    held_keys = {(row.catalog_id, row.number): row for row in rows}
    changed = False
    for key, row in held_keys.items():
        if key not in wanted:
            db.delete(row)
            changed = True
    for catalog_id, number in wanted:
        if (catalog_id, number) not in held_keys:
            db.add(
                ItemCatalogNumber(
                    inventory_item_id=item.id, catalog_id=catalog_id, number=number
                )
            )
            changed = True
    return changed
