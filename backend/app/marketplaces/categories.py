# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Which of the owner's marketplace categories an item is filed under.

`MarketplaceConnection.settings["categories"]` holds the category ids the
owner chose, by key: an item kind's code (``coin``) for everything of that
Type, or a kind and a finer code (``coin/morgan_dollar``) for one group in
it. The finer code is a coin's series, a note's type or a bullion item's
metal (`FINER`); it wins over the Type's own. `sales_lot` (`SALES_LOT`)
is the category of a sales lot that no group fits (`lot_group`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from ..models import Composition, InventoryItem, Metal, NoteType, Series

__all__ = ["FINER", "SALES_LOT", "chosen_category", "finer_code", "lot_group"]

#: The key of the category for sales lots.
SALES_LOT = "sales_lot"

#: The kinds whose category can be chosen by group, and the vocabulary of it.
FINER: dict[str, type[Series] | type[NoteType] | type[Metal]] = {
    "coin": Series,
    "currency": NoteType,
    "bullion": Metal,
}


def finer_code(db: Session, item: InventoryItem) -> str | None:
    """The item's series, note type or metal code, by its kind; None for none."""
    kind = item.item_kind.code
    if kind == "coin" and item.series_id is not None:
        return db.get_one(Series, item.series_id).code
    if kind == "currency":
        detail = item.currency_detail
        if detail is not None and detail.note_type_id is not None:
            return db.get_one(NoteType, detail.note_type_id).code
    if kind == "bullion":
        # The item's own metal, else what its composition is made of.
        if item.metal is not None:
            return item.metal.code
        if item.composition_id is not None:
            return db.get_one(Composition, item.composition_id).metal.code
    return None


def lot_group(
    db: Session, settings: Mapping[str, Any] | None, items: Sequence[InventoryItem]
) -> tuple[str | None, str | None]:
    """The kind and finer code a lot of these items is filed by.

    The group every piece is in, where that group has a category of its own;
    else the sales-lot category; else the Type every piece has. A coin or a
    note is filed by its group only when the pieces share one grade as well,
    since the marketplace asks for it there. (None, None) is a mixed lot with
    no sales-lot category chosen.
    """
    categories = (settings or {}).get("categories") or {}
    kinds = {item.item_kind.code for item in items}
    kind = kinds.pop() if len(kinds) == 1 else None
    codes = {finer_code(db, item) for item in items} if kind else set()
    finer = codes.pop() if len(codes) == 1 else None
    alike = kind == "bullion" or len({item.grade_id for item in items}) == 1
    if kind and finer and alike and categories.get(f"{kind}/{finer}"):
        return kind, finer
    if categories.get(SALES_LOT):
        return SALES_LOT, None
    return kind, None


def chosen_category(
    settings: Mapping[str, Any] | None, kind: str | None, finer: str | None
) -> int | None:
    """The category chosen for the item's group, else for its Type, else None."""
    categories = (settings or {}).get("categories") or {}
    if not kind:
        return None
    found = categories.get(f"{kind}/{finer}") if finer else None
    return found or categories.get(kind)
