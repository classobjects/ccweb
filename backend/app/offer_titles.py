# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A public title for an item, composed from what the record says it is.

`source_title` is the *seller's* wording from the purchase, which would go
onto eBay unedited if the operator did not stop to rewrite it. That wording
is often not a name at all: thousands of items are titled only by their
denomination -- "1", "0.25" or "$1 Bill" -- and a Whatnot purchase carries
lines such as "ITEM SEEN ON SCREEN ASK QUESTIONS NO CANCELLATIONS".

`suggested_title` starts from the owner's own wording -- the item's store
title, else its description -- and for an item with neither builds the title
from its classified facts, the way a collector would write it:

- a coin: ``1921-S Morgan Dollar PCGS MS64`` -- year (or span) and mint mark,
  then the set form, series or denomination, the variety, the grading
  service and the grade; a coin of another country names it after the
  year, ``1964 Canada Half Dollar``;
- a note: ``Series 1935A $1 Silver Certificate PMG 64`` -- series, face
  value and note type, then service and grade.

It is a **default**, shown in an editable field; the operator still owns the
wording. `source_title` remains the fallback only when the record holds no
fact worth naming -- a year and a country alone are not one -- so an
unclassified item still opens with the seller's wording.

Facts, not a catalog's arrangement: every part is a label from this
database's own vocabularies (see `docs/reference-data.md`).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import grades
from .models import (
    InventoryItem,
    Mint,
    NoteType,
    Series,
)
from .years import is_single

#: The grading service code meaning the owner graded it: not a service a
#: buyer would recognize, so it is left out of a public title.
_SELF_GRADED = "SELF"

#: The item kind whose title is written as a note rather than a coin.
_CURRENCY_KIND = "currency"

#: The countries a title does not name: the one the collection is kept in,
#: whose coins are the unmarked case, and the row that stands for not knowing.
_UNNAMED_COUNTRIES = frozenset({"US", "XX"})


def foreign_country(item: InventoryItem) -> str | None:
    """``Canada``: the country of a piece from abroad, or None."""
    country = item.country
    if country is None or country.code in _UNNAMED_COUNTRIES:
        return None
    return country.label


def _years(item: InventoryItem) -> str | None:
    """``1921``, or ``1878-1904`` for a span, or None when undated."""
    start, end = item.year_start, item.year_end
    if start is None:
        return None
    if end is not None and end != start:
        return f"{start}-{end}"
    return str(start)


def named_service(item: InventoryItem) -> str | None:
    """``PCGS``: the grading service a buyer would recognize, or None.

    Not the owner's own grading (`_SELF_GRADED`), which no buyer looks up.
    """
    service = item.grading_service
    if service is None or service.code == _SELF_GRADED:
        return None
    return service.code


def _graded(item: InventoryItem) -> list[str]:
    """``["PMG", "64 EPQ"]``: service, then grade with its designation.

    The designation is printed with the grade -- on a note's holder "64 EPQ"
    is the grade, and a title without the EPQ undersells it
    (`grades.display_designated`).
    """
    parts: list[str] = []
    if (service := named_service(item)) is not None:
        parts.append(service)
    grade = grades.display_designated(item)
    if grade:
        parts.append(grade)
    return parts


def _series_label(db: Session, item: InventoryItem) -> str | None:
    """The series' label, e.g. ``Morgan Dollar``, or None."""
    if item.series_id is None:
        return None
    series = db.get(Series, item.series_id)
    return series.label if series is not None else None


def _coin_title(db: Session, item: InventoryItem) -> tuple[list[str], bool]:
    """A coin's title parts without the grade, and whether any part names it.

    A year and a mint mark ("1921-S") date a coin but do not say what it is;
    only a set form, series, denomination or variety does. Another country's
    coin carries the country after its year: it places the coin and names
    nothing either.
    """
    # Through the relationship, not a query by id: a caller describing an
    # edit not yet committed holds the detail the item now points at.
    detail = item.coin_detail
    parts: list[str] = []
    if (dated := _coin_date(db, item)) is not None:
        parts.append(dated)
    if (country := foreign_country(item)) is not None:
        parts.append(country)
    named = False
    if (name := _coin_name(db, item)) is not None:
        parts.append(name)
        named = True
    # A variety in the name's own words ("Egyptian Eye of Ra" as both series
    # and variety) says nothing more, and is not said twice.
    if (
        detail is not None
        and detail.variety
        and not (name is not None and _plain(detail.variety) in _plain(name))
    ):
        # A round's or bar's variety is its design, which is what it is known
        # by: "F-15 Eagle Air Force Copper Round". A coin's follows its name.
        if name is not None and _is_shape(item):
            parts.insert(-1, detail.variety)
        else:
            parts.append(detail.variety)
        named = True
    return parts, named


def _coin_date(db: Session, item: InventoryItem) -> str | None:
    """The coin's year or years, with its mint mark on a single year."""
    years = _years(item)
    if years is None:
        return None
    detail = item.coin_detail
    mint = (
        db.get(Mint, detail.mint_id)
        if detail is not None and detail.mint_id is not None
        else None
    )
    # A mint mark belongs to one year's coin; on a span it would claim every
    # year came from that mint.
    if mint is not None and mint.mark and is_single((item.year_start, item.year_end)):
        return f"{years}-{mint.mark}"
    return years


#: The set form of coins the owner grouped, not a mint's packaged set.
_COIN_SET = "coin_set"


def _coin_name(db: Session, item: InventoryItem) -> str | None:
    """What says which coin it is: its set form, else series, else face value.

    A mint's own set is a product, known by its form alone: ``Proof Set``. A
    Coin Set is the owner's grouping, so it says which coin it holds where a
    series or face value is recorded: ``Kennedy Half Dollar Coin Set``.
    """
    form = item.set_form
    if form is not None and form.code != _COIN_SET:
        return form.label
    name = _piece_name(db, item)
    if form is None:
        return name
    return form.label if name is None else f"{name} {form.label}"


def _piece_name(db: Session, item: InventoryItem) -> str | None:
    """The name of the piece itself: its series, else its face value.

    Bullion is named by its form where nothing else names it -- ``Copper
    Round``, ``Silver Eagle``. A round or bar carrying a coin's design as its
    series is still a round or bar, so that form follows the series:
    ``Walking Liberty Half Dollar Copper Round``.
    """
    name = _series_label(db, item)
    if name is None and item.denomination is not None:
        name = item.denomination.label
    elif name is not None and item.denomination is not None:
        name = _with_face_amount(name, item.denomination.label)
    return _with_bullion_form(item, name)


#: A face value's amount when it is a number: "½", "1", "2.5" -- not "Half"
#: or "$25", which a coin's own name already says ("Walking Liberty Half
#: Dollar", "American Gold Eagle").
_AMOUNT = re.compile(r"[0-9¼½¾/.]+")


def _with_face_amount(series: str, face: str) -> str:
    """The series with the face value's amount, where the series is named for its unit.

    "½ Goldback" of the Florida Goldback is a ``½ Florida Goldback``; a
    series that is only the unit, "Goldback", is the face value itself.
    """
    amount, _, unit = face.partition(" ")
    if not unit or not _AMOUNT.fullmatch(amount):
        return series
    if not _plain(series).endswith(_plain(unit)):
        return series
    return f"{amount} {series}"


#: The last word of a bullion form that is a shape, not a product: a piece of
#: this form is not the coin whose design it carries.
_SHAPES = frozenset({"Round", "Bar"})


def _is_shape(item: InventoryItem) -> bool:
    """Whether the item is a round or bar: a shape, not a product."""
    form = item.bullion_form
    return form is not None and form.label.split()[-1] in _SHAPES


def _with_bullion_form(item: InventoryItem, name: str | None) -> str | None:
    """The name with the item's bullion form where it says what the piece is."""
    form = item.bullion_form
    if form is None:
        return name
    label = form.label
    # The plain "Round" says nothing of the metal its piece is struck in.
    if label in _SHAPES and item.metal is not None:
        label = f"{item.metal.label} {label}"
    if name is None:
        return label
    if _is_shape(item) and _plain(label) not in _plain(name):
        return f"{name} {label}"
    return name


def _plain(text: str) -> str:
    """Text as compared for repetition: letters and digits, one case."""
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _note_title(db: Session, item: InventoryItem) -> tuple[list[str], bool]:
    """A note's title parts without the grade, and whether any part names it.

    A series or a year dates a note; its face value, type or series label
    say what it is.
    """
    detail = item.currency_detail
    note_type = (
        db.get(NoteType, detail.note_type_id)
        if detail is not None and detail.note_type_id is not None
        else None
    )
    parts: list[str] = []
    if detail is not None and detail.series_designation:
        parts.append(f"Series {detail.series_designation}")
    elif item.year_start is not None:
        parts.append(str(item.year_start))
    face = item.denomination.label if item.denomination is not None else None
    named = note_type is not None or face is not None
    if note_type is not None:
        # "$1 Bill" is the vocabulary's word for the face value alone; with
        # a note type beside it, "$1 Silver Certificate" is how it is said.
        if face is not None:
            parts.append(face.removesuffix(" Bill"))
        parts.append(note_type.label)
    elif face is not None:
        parts.append(face)
    else:
        name = _series_label(db, item)
        if name is not None:
            parts.append(name)
            named = True
    return parts, named


def name_of(db: Session, item: InventoryItem, *, dated: bool = False) -> str | None:
    """What the item is, without its grade; None when no fact names it.

    ``1921-S Morgan Dollar``, ``Series 1935A $1 Silver Certificate``.
    With `dated`, a coin-side piece that nothing else names is its year and
    country, ``2012`` or ``1912 Austria`` -- the year is not lost from a
    description, though alone it is no title a buyer searches by. A note is
    never named by its country.
    """
    if item.item_kind.code == _CURRENCY_KIND:
        described, named = _note_title(db, item)
    else:
        described, named = _coin_title(db, item)
        named = named or dated
    return " ".join(described) if named and described else None


def composed_title(db: Session, item: InventoryItem) -> str:
    """A title built from the item's classified facts.

    Falls back to `source_title` when nothing in them names the item -- a
    date, a mint mark, a country or a grade alone says nothing a buyer is
    looking for, and the seller's wording, however rough, is at least the
    operator's own record of what it is. Empty only when that is empty too.
    """
    name = name_of(db, item)
    if name is None:
        return item.source_title
    return " ".join([name, *_graded(item)])


def suggested_title(db: Session, item: InventoryItem) -> str:
    """The title a listing of this item should start from.

    The owner's own wording first: the item's store title, else its
    description, which is what the store's page heads the item with
    (`app.store_text.item_heading`), so a listing opens titled the way the
    store would show it. An item with neither gets `composed_title`; one
    with nothing at all gets an empty title for the operator to write.
    """
    for wording in (item.store_title, item.description):
        if wording.strip():
            return wording.strip()
    return composed_title(db, item)


def suggested_titles(
    db: Session, item_ids: Sequence[int]
) -> dict[int, tuple[str, str]]:
    """Each existing item's `suggested_title` and `composed_title`, by id."""
    items = db.scalars(
        select(InventoryItem)
        .where(InventoryItem.id.in_(item_ids))
        # A title reads each item's own detail row: one query each for the
        # set rather than one per item.
        .options(
            selectinload(InventoryItem.coin_detail),
            selectinload(InventoryItem.currency_detail),
        )
    ).all()
    return {
        item.id: (suggested_title(db, item), composed_title(db, item)) for item in items
    }
