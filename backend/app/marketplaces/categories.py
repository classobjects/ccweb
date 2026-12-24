# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Which of the owner's marketplace categories an item is filed under.

`MarketplaceConnection.settings["categories"]` holds the category ids the
owner chose, by key: an item kind's code (``coin``) for everything of that
Type, or a kind and a finer code (``coin/morgan_dollar``) for one group in
it. The finer code is a coin's series, a note's type or a bullion item's
metal (`FINER`); it wins over the Type's own.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from ..models import Composition, InventoryItem, Metal, NoteType, Series

__all__ = ["FINER", "chosen_category", "finer_code"]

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


def chosen_category(
    settings: Mapping[str, Any] | None, kind: str | None, finer: str | None
) -> int | None:
    """The category chosen for the item's group, else for its Type, else None."""
    categories = (settings or {}).get("categories") or {}
    if not kind:
        return None
    found = categories.get(f"{kind}/{finer}") if finer else None
    return found or categories.get(kind)
