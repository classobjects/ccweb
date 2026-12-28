# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A description for an item, composed from what its record says.

The item editor's **Suggest** button. Most
descriptions are the seller's words -- "Item As Seen On Our Ebay Live
Stream", "#7" -- and rewriting several thousand by hand starts from a blank
box. `suggested_description` writes one from the item's classified facts,
in the owner's own style: the grade and what makes the piece special first,
then what it is, with no field labels:

    Superb Gem Unc 67 EPQ Radar 1999 $1 S/N F12344321R. Federal Reserve
    Note Green Seal.

    MS64 First Strike 1921-S Morgan Dollar. Silver, 0.7734 ozt fine.

    2017 $1. Federal Reserve Note Green Seal. Strap of 100.

The last sentence is how the pieces are packed, by storage form and count:
"Roll of 50", "Strap of 100"; "12 pieces" where they are loose, and nothing
for one piece kept singly or in an album.

A coin of another country names it after the year -- "1882 Spain Peseta" --
and where no series or face value is recorded, the year and country are
what it is: "MS62 1913 Denmark. Gold, 0.1296 ozt fine." -- at home the
year alone, since a description never loses the year. Bullion is named by
its form: "Copper Round. Copper, 0.999 ozt fine. Tube of 20.", with the
design -- the variety -- of a round or bar first: "F-15 Eagle Air Force Copper
Round."

A graded piece names its grading service right after the grade, and its
certificate number in a sentence of its own before the packaging, the way
a buyer looks it up: "PR70 DCAM PCGS 1975-S Roosevelt Dime. Copper-Nickel
Clad. Cert #44012345." The owner's own grading is no service and is not
named.

A note's Friedberg number, where the owner has recorded one and it is
confirmed or proposed (the holder label's rule), is a sentence of its own
after the note type and seal: "Federal Reserve Note Green Seal. Fr
1921-L. Cert #8012345-001." Other catalogs' numbers follow it, on any
item, by catalog name: "Criswell NC-125, Pick 123a."

The district and signatures are left out -- they follow from the serial and
series, and a buyer does not search by them. Errors are promoted beside the
attributes, right after the grade: they are what an error note sells on --
"Error Note, Misaligned Print (Reverse) 1963A $1".

It is a suggestion only: nothing here writes, and the editor puts it in the
draft, where the owner's Save is what keeps it. The editor's Suggest reads
the item as the screen shows it, unsaved changes included: it sends what Save
would send, and `routers.inventory._dry_run_save` applies that, defaults
included, in a transaction that is rolled back. A new item is entered in
the same editor, so there is one way a description is suggested.

Facts, not a catalog's arrangement: every part is a label from this
database's own vocabularies or the item's own values -- a Friedberg number
included, which is only ever what the owner recorded for the note
(`docs/reference-data.md`).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import grades, item_attributes
from .models import (
    Catalog,
    CurrencyDetail,
    ErrorType,
    FriedbergNumber,
    InventoryItem,
    ItemCatalogNumber,
    ItemCertification,
    ItemError,
    NoteType,
    SealColor,
    Series,
    StorageForm,
)
from .offer_titles import foreign_country, name_of, named_service
from .serial_patterns import DIGIT_PATTERNS

__all__ = [
    "FANCY_SERIAL",
    "NOTE_TYPE_WORDS",
    "UNDESCRIBED_ATTRIBUTES",
    "Features",
    "fancy_is_redundant",
    "note_type_words",
    "saved_errors_of",
    "saved_features",
    "suggested_description",
]

#: The attribute that says only "some digit pattern": left out beside one.
FANCY_SERIAL = "fancy_serial"

#: Attributes a description never names. Gift is how the item was acquired,
#: a purchasing fact: a description is what customers read, on a listing
#: and on the holder's label. ZIP Code is on more than half of all notes:
#: kept to find and filter by, it would only crowd a description (the
#: owner's ruling).
UNDESCRIBED_ATTRIBUTES = frozenset({"gift", "zip_code"})


@dataclass(frozen=True)
class Features:
    """Attributes and errors as a form shows them, in place of the saved ones.

    `attributes` are labels in vocabulary order; `errors` are (label,
    details) pairs in vocabulary order.
    """

    attributes: list[str] = field(default_factory=list)
    errors: list[tuple[str, str | None]] = field(default_factory=list)


#: Words a note grade is written shorter in: "Superb Gem Unc 67".
_SHORT_GRADE_WORDS = ((re.compile(r"\bUncirculated\b"), "Unc"),)

#: Note types a description names as PMG's certified holders do, not by the
#: BEP class name the editor and pickers show: "FRBN Blue Seal" for a Federal
#: Reserve Bank Note, "Legal Tender Red Seal" for a United States Note. Any
#: other type is written by its label. Keyed by `note_type.code`.
NOTE_TYPE_WORDS: dict[str, str] = {"frbn": "FRBN", "us_note": "Legal Tender"}

#: The noun a digit pattern's label ends in ("Radar Serial"). A label ending
#: otherwise ("Solid Serial Number", "Star Note") is written whole.
_SERIAL_NOUN = "Serial"

#: The storage forms a description leaves unsaid, telling only a count: one
#: piece kept singly, and an album, which is where the owner keeps a coin, not
#: what it is sold in.
_UNSAID_FORMS = frozenset({"single", "album"})


def _without_serial(label: str) -> str:
    """An attribute's label less the noun every serial feature shares.

    A "Radar Serial" is written "Radar" beside the serial number itself. The
    noun goes only from the very end, and only after white space, all of
    which goes with it; a label ending in a line break keeps the break.
    """
    end = "\n" if label.endswith("\n") else ""
    body = label[: len(label) - len(end)]
    if not body.endswith(_SERIAL_NOUN):
        return label
    before = body[: -len(_SERIAL_NOUN)]
    kept = before.rstrip()
    if kept == before:
        return label
    return kept + end


def _grade(item: InventoryItem) -> str | None:
    """``Superb Gem Unc 67 EPQ``, ``MS64 DCAM``: the grade and designation.

    A designation naming the strike stands by the number in its place:
    ``PF (Proof) 68`` (`grades.display_designated`).
    """
    grade = grades.display_designated(item)
    if grade is None:
        return None
    for pattern, short in _SHORT_GRADE_WORDS:
        grade = pattern.sub(short, grade)
    return grade


def _graded(item: InventoryItem) -> list[str]:
    """``["PR70 DCAM", "PCGS"]``: the grade, then the service that gave it."""
    return [part for part in (_grade(item), named_service(item)) if part]


def _certificates(db: Session, item: InventoryItem) -> str | None:
    """``Cert #44012345``, ``Certs #1, #2``: the holders' numbers, or None.

    In the order they were recorded. Read from the table, so a dry run of
    the editor's changes (`routers.inventory._dry_run_save`) is read as it
    left them.
    """
    if item.id is None:
        return None
    numbers = list(
        db.scalars(
            select(ItemCertification.cert_number)
            .where(ItemCertification.inventory_item_id == item.id)
            .order_by(ItemCertification.id)
        )
    )
    if not numbers:
        return None
    noun = "Cert" if len(numbers) == 1 else "Certs"
    return f"{noun} " + ", ".join(f"#{n}" for n in numbers)


def _catalog_numbers(db: Session, item: InventoryItem) -> str | None:
    """``Criswell NC-125, Pick 123a``: the other catalogs' numbers, or None.

    In the order they were recorded, each by its catalog's name. Read
    from the table, as the certificates are, so a dry run is read as it
    left them.
    """
    if item.id is None:
        return None
    numbers = db.execute(
        select(Catalog.label, ItemCatalogNumber.number)
        .join(Catalog, Catalog.id == ItemCatalogNumber.catalog_id)
        .where(ItemCatalogNumber.inventory_item_id == item.id)
        .order_by(ItemCatalogNumber.id)
    ).tuples()
    said = ", ".join(f"{label} {number}" for label, number in numbers)
    return said or None


def saved_features(db: Session, item: InventoryItem) -> Features:
    """A saved item's attributes and errors, as `Features` holds a form's."""
    return Features(
        attributes=saved_attributes(db, item),
        errors=saved_errors_of(db, [item.id]).get(item.id, []),
    )


def saved_errors_of(
    db: Session, item_ids: Collection[int]
) -> dict[int, list[tuple[str, str | None]]]:
    """Saved items' errors as `Features.errors` holds them, keyed by item id.

    One statement for all of them; an item with no error is absent.
    """
    if not item_ids:
        return {}
    rows = db.execute(
        select(ItemError.inventory_item_id, ErrorType.label, ItemError.details)
        .join(ErrorType, ErrorType.id == ItemError.error_type_id)
        .where(ItemError.inventory_item_id.in_(item_ids))
        .order_by(ErrorType.sort_order, ErrorType.label)
    ).tuples()
    errors: dict[int, list[tuple[str, str | None]]] = {}
    for item_id, label, details in rows:
        errors.setdefault(item_id, []).append((label, details))
    return errors


def saved_attributes(db: Session, item: InventoryItem) -> list[str]:
    """A saved item's attribute labels, in the order a description lists them."""
    held = [
        h
        for h in item_attributes.held_attributes(db, item.id)
        if h.code not in UNDESCRIBED_ATTRIBUTES
    ]
    if fancy_is_redundant(h.code for h in held):
        held = [h for h in held if h.code != FANCY_SERIAL]
    return [h.label for h in held]


def fancy_is_redundant(codes: Iterable[str]) -> bool:
    """Whether "Fancy Serial" adds nothing to these attributes.

    It is the umbrella over the digit patterns: beside the pattern itself --
    Trinary, Radar -- it says nothing more. Beside a star, a low serial or
    No Motto, which say nothing of the digits, it is still the only word for
    the pattern.
    """
    return not DIGIT_PATTERNS.isdisjoint(codes)


def _features(db: Session, item: InventoryItem, given: Features | None) -> list[str]:
    """Attributes then errors, as one part: ``Radar, Misaligned Print (Reverse)``.

    Attributes short ("Radar", not "Radar Serial"); an error with its
    details in brackets. Comma-separated, so several do not run together.
    `given` stands in for the tables when the item is not saved.
    """
    features = given if given is not None else saved_features(db, item)
    attributes, errors = features.attributes, features.errors
    labels = [_without_serial(label) for label in attributes]
    labels += [
        f"{label} ({details})" if details else label for label, details in errors
    ]
    return [", ".join(labels)] if labels else []


def _note(db: Session, item: InventoryItem, given: Features | None) -> list[str]:
    """``[grade ... S/N serial, type seal, Fr, certs, packing]``: a note's sentences."""
    detail = item.currency_detail
    assert detail is not None
    first = _graded(item)
    first.extend(_features(db, item, given))
    designation = _designation(detail)
    year = designation or (
        str(item.year_start) if item.year_start is not None else None
    )
    if year:
        first.append(year)
    # A note from abroad names its country, as a coin does: 1970 Spain.
    if (country := foreign_country(item)) is not None:
        first.append(country)
    face = (
        item.denomination.label.removesuffix(" Bill")
        if item.denomination is not None
        else None
    )
    note_type = (
        db.get(NoteType, detail.note_type_id)
        if detail.note_type_id is not None
        else None
    )
    design = _design(db, item, designation, note_type)
    _add_face_and_design(first, face, design)
    if detail.serial_number:
        first.append(f"S/N {detail.serial_number}")

    second = _class_and_seal(db, detail, note_type)
    sentences = [" ".join(part) for part in (first, second) if part]
    sentences.extend(_bank(detail))
    if (fr := _friedberg(db, detail)) is not None:
        sentences.append(fr)
    if (catalogs := _catalog_numbers(db, item)) is not None:
        sentences.append(catalogs)
    if (certs := _certificates(db, item)) is not None:
        sentences.append(certs)
    if (packed := _packaging(db, item, sentences)) is not None:
        sentences.append(packed)
    return sentences


def _bank(detail: CurrencyDetail) -> list[str]:
    """``The First NB, Adairville, Kentucky``, ``Charter 1234``: a National's bank.

    Said on any note that records them, whatever its type says: the console
    asks for them on a National. A part not recorded is left out, and with
    none there is no sentence. The bank and its town make one sentence, the
    charter another; a bank typed with a closing period is not given two.
    """
    sentences: list[str] = []
    place = ", ".join(part for part in (detail.bank_name, detail.bank_town) if part)
    if place:
        sentences.append(place.removesuffix("."))
    if detail.charter_number is not None:
        sentences.append(f"Charter {detail.charter_number}")
    return sentences


#: The statuses under which a note's Friedberg number is said: the same as
#: the holder label's (`labels._note_lines`). An `unknown` or `conflicting`
#: number is not yet the note's.
_SAID_FRIEDBERG_STATUSES = frozenset({"confirmed", "proposed"})


def _friedberg(db: Session, detail: CurrencyDetail) -> str | None:
    """``Fr 1921-L``: the note's own recorded Friedberg number, when known."""
    if (
        detail.friedberg_id is None
        or detail.friedberg_status not in _SAID_FRIEDBERG_STATUSES
    ):
        return None
    number = db.get(FriedbergNumber, detail.friedberg_id)
    return f"Fr {number.fr_number}" if number is not None else None


def _designation(detail: CurrencyDetail) -> str | None:
    """A note's series as written: 1935A.

    `series_designation` is computed by the database; an unsaved note has
    none yet, so it is written the way the column writes it.
    """
    return detail.series_designation or (
        f"{detail.series_year}{detail.series_letter or ''}"
        if detail.series_year is not None
        else None
    )


def _add_face_and_design(
    first: list[str], face: str | None, design: str | None
) -> None:
    """Add a note's face value and its design's name to the words so far."""
    # A series named for the face value's own unit takes the unit's place:
    # "1/2 Goldback" of the Florida Goldback is a "1/2 Florida Goldback".
    amount, unit = _amount_and_unit(face)
    if design and unit and _plain(design).endswith(_plain(unit)):
        first.append(f"{amount} {design}" if amount else design)
        design = None
    elif face:
        first.append(face)
    # An attribute of the same name has said it already: a Limey.
    if design and _plain(design) not in {_plain(part) for part in first}:
        first.append(design)


def _class_and_seal(
    db: Session, detail: CurrencyDetail, note_type: NoteType | None
) -> list[str]:
    """A note's type and its seal's color, as far as they are known."""
    words: list[str] = []
    if note_type is not None:
        words.append(note_type_words(note_type))
    if detail.seal_color_id is not None:
        seal = db.get(SealColor, detail.seal_color_id)
        if seal is not None:
            words.append(seal.label)
    return words


def _design(
    db: Session,
    item: InventoryItem,
    designation: str | None,
    note_type: NoteType | None,
) -> str | None:
    """A note's design series by name -- Funnyback, Hawaii -- or None.

    Its series year is written already, and its class after it, so a name
    that only repeats them says nothing: "Series 1929 National Bank Note" on
    a 1929 National Bank Note, or "2017-A" on a 2017A note.
    """
    if item.series_id is None:
        return None
    series = db.get(Series, item.series_id)
    if series is None:
        return None
    name = series.label
    if designation:
        name = re.sub(
            rf"^Series\s+{re.escape(designation)}\b\s*", "", name, flags=re.IGNORECASE
        )
    repeats = {_plain(designation or "")}
    if note_type is not None:
        repeats |= {_plain(note_type.label), _plain(note_type_words(note_type))}
    return name if name and _plain(name) not in repeats else None


def note_type_words(note_type: NoteType) -> str:
    """How a description names a note's type: ``FRBN``, ``Silver Certificate``."""
    return NOTE_TYPE_WORDS.get(note_type.code, note_type.label)


def _amount_and_unit(face: str | None) -> tuple[str, str]:
    """A face value's amount and the unit word after it: ("1/2", "Goldback").

    A face written as a symbol and a number, "$1", has no unit word.
    """
    if not face:
        return "", ""
    amount, _, unit = face.partition(" ")
    if not re.search(r"[A-Za-z]", unit):
        return "", ""
    return amount, unit


def _plain(text: str) -> str:
    """Text as compared for repetition: letters and digits, one case."""
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _coin(db: Session, item: InventoryItem, given: Features | None) -> list[str]:
    """``[grade service attributes name, metal and fine weight, certs, packaging]``."""
    first = _graded(item)
    first.extend(_features(db, item, given))
    if (name := name_of(db, item, dated=True)) is not None:
        first.append(name)
    # Only bullion holds one (the item edit refuses it for another kind).
    if item.coin_detail is not None and item.coin_detail.serial_number:
        first.append(f"S/N {item.coin_detail.serial_number}")
    sentences = [" ".join(first)] if first else []
    if item.metal is not None:
        metal = item.metal.label
        fine = item.fine_weight_ozt
        if fine is not None and fine > 0:
            metal += f", {fine.normalize():f} ozt fine"
        sentences.append(metal)
    if (catalogs := _catalog_numbers(db, item)) is not None:
        sentences.append(catalogs)
    if (certs := _certificates(db, item)) is not None:
        sentences.append(certs)
    if (packed := _packaging(db, item, sentences)) is not None:
        sentences.append(packed)
    # The year is kept beside other facts, but alone it describes nothing.
    if sentences == [name] and name_of(db, item) is None and not foreign_country(item):
        return []
    return sentences


def _packaging(db: Session, item: InventoryItem, said: list[str]) -> str | None:
    """``Roll of 50``, ``Strap of 100``: how the pieces are packed, and how many.

    The storage form by its label, with the piece count after it; ``12
    pieces`` where they are loose or in an album. Nothing for one piece kept
    singly or in an album -- singly is every item that says nothing about it
    -- and nothing more than the count where the label is already said -- a
    Proof Set kept as a proof set.
    """
    count = item.piece_count or 1
    form = (
        db.get(StorageForm, item.storage_form_id)
        if item.storage_form_id is not None
        else None
    )
    if form is None or form.code in _UNSAID_FORMS:
        return f"{count} pieces" if count > 1 else None
    if _plain(form.label) in _plain(" ".join(said)):
        return f"{count} pieces" if count > 1 else None
    return f"{form.label} of {count}" if count > 1 else form.label


def suggested_description(
    db: Session, item: InventoryItem, features: Features | None = None
) -> str:
    """A description of the item from its record, in sentences.

    `features` gives the attributes and errors a form shows; a saved item's
    are read from their tables. Empty when the record holds nothing to say --
    the form then says so rather than replacing the description with nothing.
    """
    note = item.currency_detail is not None
    sentences = _note(db, item, features) if note else _coin(db, item, features)
    return " ".join(f"{s}." for s in sentences)
