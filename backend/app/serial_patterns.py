# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Derive note designations from the serial number itself.

PMG and PCGS give special pedigree designations to particular serial numbers --
radars and super radars, repeaters and super repeaters, bookends, flippers
and rotators, binaries, solids, ladders, runs of one digit (a Quad, 5 to 7
in a row), one digit five or six times (5 / 6 of a Kind), low serials, and
star
(replacement) notes -- and a grading submission asks the sender to declare
them. They carry real premiums, so a note whose designation is unrecorded is a
note sold too cheaply.

Every one of these is a property of the serial, so it is derived rather than
typed. `star` is the exception in mechanism only: it comes from the asterisk
that is part of the serial rather than from the digits.

**The eight-digit rule matters more than it looks.** A US small-size serial has
exactly eight digits. A shorter one is an incomplete transcription, and
reading patterns out of it produces confident nonsense: "59" has two distinct
digits, so a naive binary test calls it a binary note. It is not a note at
all, it is a truncated field. Pattern designations therefore require a
full-length serial, and a short one is reported as incomplete instead.

Duplicate Serial is derived beside them (`designations`): it is a property of
the serial too, but only within a note's class -- type, face and series.

ZIP Code is derived beside them too, and is no grading designation: five
digits at either end of the serial that are a US ZIP code (`app.zip_codes`).
Collectors look for a home town's, a birthplace's; it is common, so it is
not a digit pattern and does not make a serial fancy.

District ZIP needs the note's Federal Reserve district too (`designations`):
a ZIP code at either end that lies in the district of the Bank that issued
the note, as the note names it. Far rarer than ZIP Code, it is named in the
item's description, which ZIP Code is not (`item_descriptions`).

Every save of an item derives its designations (`derive`, called from
`classifier_defaults.refresh_items`), in the save's own transaction, so the
editor, bulk edit and item creation all keep them current. It takes back what
it derived and the note no longer earns: a serial corrected from a radar to
an ordinary number loses the radar this module gave it, and a series
corrected out of a printed-twice range loses Duplicate Serial. A designation
a person set is theirs, and one a person removed stays removed. The pass
below (`run`) applies the same rules to every note at once.

`consecutive` is deliberately never derived. It describes a *run* of notes --
three sequential serials bought together -- which no single serial can show.

    python -m app.serial_patterns            report
    python -m app.serial_patterns --commit   apply the designations
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import pairwise

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import SessionLocal
from .duplicate_serials import is_duplicate
from .models import (
    CurrencyDetail,
    Denomination,
    FedDistrict,
    InventoryItem,
    ItemAttribute,
    ItemAttributeLink,
    NoteType,
    ProvenanceSource,
)
from .zip_codes import ZipPlace, is_zip_code, place_of

#: US small-size serials carry exactly this many digits. Patterns are only
#: meaningful against a complete one.
SERIAL_DIGITS = 8

#: `item_attribute_link.derived_by` for the links this module adds.
RULE = "serial_pattern"

#: Small-size notes begin here. Before 1928 US currency was large-size and
#: obsolete/broken-bank issues earlier still, and neither follows the
#: letters-at-the-ends convention -- an 1852 note may legitimately carry a
#: serial that a modern shape check would reject.
SMALL_SIZE_FROM = 1928

#: A low serial is one padded with at least this many leading zeros, and a
#: high serial is one whose first digit is this. Both are the owner's
#: definitions, which are positional: comparing the numeric value against a
#: ceiling is a different question.
LOW_SERIAL_ZEROS = 4
HIGH_SERIAL_FIRST_DIGIT = "9"

#: The run designations, by the length of the run they name: one digit
#: repeated that many times in a row, A12555578B being a Quad and
#: A12222256B 5 in a row. A run is named only when it is the serial's
#: longest and exactly this long, so a note earns one of them at most -- a
#: run of 6 is not also 5 in a row. A run of 8 is a Solid Serial, and a
#: Double Quad is not also a Quad. The owner's rule.
RUN_DESIGNATIONS: dict[int, str] = {
    4: "quad",
    5: "5_in_a_row",
    6: "6_in_a_row",
    7: "7_in_a_row",
}

#: The of-a-kind designations, by how many times one digit appears: exactly
#: that many, and not all of them in a row (that is a run, above), so
#: A31323334B is 5 of a Kind. They stack with the runs: K24744441A is a
#: Quad and 5 of a Kind both. The owner's rule.
KIND_DESIGNATIONS: dict[int, str] = {
    5: "5_of_a_kind",
    6: "6_of_a_kind",
}

#: The designations that say what the digits spell (`_pattern_designations`):
#: the ones `fancy_serial` sums up.
DIGIT_PATTERNS: frozenset[str] = (
    frozenset(RUN_DESIGNATIONS.values())
    | frozenset(KIND_DESIGNATIONS.values())
    | frozenset(
        {
            "solid_serial",
            "binary",
            "trinary",
            "radar",
            "super_radar",
            "repeater",
            "super_repeater",
            "bookends",
            "flipper",
            "rotator",
            "double_quad",
            "ladder",
            "7_digit_ladder",
            "scattered_ladder",
            "7_digit_scattered_ladder",
            "partial_ladder",
            "birthday",
        }
    )
)


#: Every designation `designations` can return: the codes whose links this
#: module judges as its own, and the only ones it does.
DESIGNATIONS: frozenset[str] = DIGIT_PATTERNS | {
    "low_serial",
    "high_serial",
    "star",
    "fancy_serial",
    "duplicate_serial",
    "zip_code",
    "district_zip",
}


def digits_of(serial: str) -> str:
    """The numeric part, with the prefix/suffix letters and star removed."""
    return re.sub(r"\D", "", serial or "")


def is_incomplete(serial: str) -> bool:
    """True when the serial is too short to have been fully transcribed."""
    return len(digits_of(serial)) < SERIAL_DIGITS


#: The note types whose small-size serials carry `SERIAL_DIGITS` digits. A
#: 1929 National Bank Note's serial has six, and a note with no Federal type
#: -- a Goldback, a foreign note, an obsolete -- has its own; neither is
#: reported short.
EIGHT_DIGIT_NOTE_TYPES = frozenset(
    {"frn", "frbn", "silver_certificate", "us_note", "gold_certificate"}
)


def _owes_eight_digits(note_type: str | None, series_year: int | None) -> bool:
    """Whether a note of this type and series prints an eight-digit serial."""
    return (
        note_type in EIGHT_DIGIT_NOTE_TYPES
        and series_year is not None
        and series_year >= SMALL_SIZE_FROM
    )


def _positional_designations(d: str) -> set[str]:
    """Designations earned by where the serial sits in the print run.

    Positional rather than about what the digits spell, so these stack with
    the pattern designations rather than replacing them -- a note can be low
    *and* a double quad, and 00003333 is.
    """
    found: set[str] = set()
    if d.startswith("0" * LOW_SERIAL_ZEROS):
        found.add("low_serial")
    if d.startswith(HIGH_SERIAL_FIRST_DIGIT):
        found.add("high_serial")
    return found


#: A stretch of this many positions stepping one way makes a Partial Ladder.
PARTIAL_LADDER_RUN = 5
#: ... and this many a 7 Digit Ladder; this many consecutive digits present,
#: in any order, a 7 Digit Scattered Ladder.
SEVEN_DIGIT_RUN = 7


def _steps_one_way(d: str, run: int = PARTIAL_LADDER_RUN) -> bool:
    """True when a stretch of `run` positions steps by one.

    Every step in the stretch is +1 mod 10, or every step is -1 mod 10; a
    run past 9 to 0 or past 0 to 9 counts.
    """
    for start in range(len(d) - run + 1):
        window = [int(c) for c in d[start : start + run]]
        steps = {(b - a) % 10 for a, b in pairwise(window)}
        if steps in ({1}, {9}):
            return True
    return False


def _consecutive_mod10(digits: set[int]) -> bool:
    """True when the digits are consecutive, running past 9 to 0 allowed."""
    return any(
        {(first + i) % 10 for i in range(len(digits))} == digits for first in digits
    )


def _four_pairs_in_sequence(d: str) -> bool:
    """True for `aabbccdd` whose four distinct digits are consecutive."""
    pairs = [d[i : i + 2] for i in range(0, SERIAL_DIGITS, 2)]
    if any(p[0] != p[1] for p in pairs):
        return False
    digits = {int(p[0]) for p in pairs}
    return len(digits) == len(pairs) and _consecutive_mod10(digits)


def _has_consecutive(digits: set[int], count: int) -> bool:
    """True when `count` consecutive digits (9 to 0 allowed) are all present."""
    return any(
        {(first + i) % 10 for i in range(count)} <= digits for first in range(10)
    )


def _ladder_family(d: str) -> set[str]:
    """The ladders short of a Ladder, for a serial that is not one.

    Two families, and a note may earn one of each. By the digits' places:
    7 Digit Ladder (seven in a row step one way), else Partial Ladder (five
    do, or four consecutive pairs). By the digits present, in any order:
    Scattered Ladder (all eight distinct and consecutive), else 7 Digit
    Scattered Ladder (seven consecutive). Within a family only the most a
    serial earns is recorded, and a 7 Digit Ladder is not also a 7 Digit
    Scattered Ladder: its seven say that already (the owner's rule, as
    for District ZIP and ZIP Code).
    """
    found: set[str] = set()
    digits = {int(c) for c in d}
    seven_in_a_row = _steps_one_way(d, SEVEN_DIGIT_RUN)
    if seven_in_a_row:
        found.add("7_digit_ladder")
    elif _steps_one_way(d) or _four_pairs_in_sequence(d):
        found.add("partial_ladder")
    if len(digits) == SERIAL_DIGITS and _consecutive_mod10(digits):
        found.add("scattered_ladder")
    elif not seven_in_a_row and _has_consecutive(digits, SEVEN_DIGIT_RUN):
        found.add("7_digit_scattered_ladder")
    return found


def _longest_run(d: str, digit: str = r"\d") -> int:
    """The length of the longest stretch of one digit repeated.

    Of any digit, or of `digit` alone; 0 when `digit` is not in `d`.
    """
    return max((len(m.group()) for m in re.finditer(rf"({digit})\1*", d)), default=0)


def _of_a_kind(d: str) -> set[str]:
    """The of-a-kind designations: a digit's count, when not all in a row."""
    return {
        KIND_DESIGNATIONS[count]
        for digit, count in Counter(d).items()
        if count in KIND_DESIGNATIONS and _longest_run(d, digit) < count
    }


def _is_double_quad(d: str) -> bool:
    """Four of one digit then four of another -- 00005555."""
    half = SERIAL_DIGITS // 2
    return len(set(d[:half])) == 1 and len(set(d[half:])) == 1 and d[0] != d[half]


#: Bookend: the first and last this many digits match (123xx123). The
#: owner's rule; collectors also use two, which one note in a hundred meets.
BOOKEND_DIGITS = 3

#: The digits that still read as digits upside down, and what each becomes.
UPSIDE_DOWN: dict[str, str] = {"0": "0", "1": "1", "6": "9", "8": "8", "9": "6"}


def _is_super_radar(d: str) -> bool:
    """A radar whose six middle digits are one digit, not the ends' -- 27777772."""
    middle = set(d[1:-1])
    return d == d[::-1] and len(middle) == 1 and d[0] not in middle


def _is_super_repeater(d: str) -> bool:
    """A block of two different digits four times -- 45454545."""
    return d[0] != d[1] and d == d[:2] * (SERIAL_DIGITS // 2)


def _is_bookend(d: str) -> bool:
    """The first `BOOKEND_DIGITS` digits again at the end, the serial no Repeater.

    A Repeater's first four are its last four, which says more: it is not
    also a Bookend.
    """
    half = SERIAL_DIGITS // 2
    return d[:BOOKEND_DIGITS] == d[-BOOKEND_DIGITS:] and d[:half] != d[half:]


def _upside_down(d: str) -> str | None:
    """The serial turned 180 degrees, or None when a digit cannot be turned."""
    if not set(d) <= UPSIDE_DOWN.keys():
        return None
    return "".join(UPSIDE_DOWN[c] for c in reversed(d))


def _turned(d: str) -> set[str]:
    """Flipper (reads as a number upside down) and Rotator (the same number).

    A Rotator is always a Flipper too; both are recorded.
    """
    turned = _upside_down(d)
    if turned is None:
        return set()
    return {"flipper", "rotator"} if turned == d else {"flipper"}


def _pattern_designations(d: str) -> set[str]:
    """Designations earned by what the digits spell."""
    found: set[str] = set()

    # A Double Quad's two runs of 4 are what it is named for: it is not
    # also a Quad.
    run = RUN_DESIGNATIONS.get(_longest_run(d))
    if run is not None and not (run == "quad" and _is_double_quad(d)):
        found.add(run)
    found |= _of_a_kind(d)

    distinct = len(set(d))
    if distinct == 1:
        found.add("solid_serial")
    elif distinct == 2:
        found.add("binary")
    elif distinct == 3:
        found.add("trinary")

    if d == d[::-1]:
        found.add("radar")
    if d.startswith(d[SERIAL_DIGITS // 2 :]):
        found.add("repeater")

    # The "super" forms stack with the plain ones (a Super Radar is a Radar
    # too); a Solid Serial earns neither, its own name saying more.
    if _is_super_radar(d):
        found.add("super_radar")
    if _is_super_repeater(d):
        found.add("super_repeater")
    if _is_bookend(d):
        found.add("bookends")
    found |= _turned(d)

    # Named separately from `binary` because collectors and grading forms
    # treat the arrangement as the point, not merely the count of distinct
    # digits.
    if _is_double_quad(d):
        found.add("double_quad")

    ascending = "".join(str((int(d[0]) + i) % 10) for i in range(SERIAL_DIGITS))
    descending = "".join(str((int(d[0]) - i) % 10) for i in range(SERIAL_DIGITS))
    if d in (ascending, descending):
        found.add("ladder")
    else:
        found |= _ladder_family(d)

    month, day, year = d[:2], d[2:4], d[4:]
    if 1 <= int(month) <= 12 and 1 <= int(day) <= 31 and 1850 <= int(year) <= 2030:
        found.add("birthday")

    return found


def analyze(serial: str) -> set[str]:
    """Every designation this serial earns, as `item_attribute` codes."""
    found: set[str] = set()
    if not serial:
        return found

    # The star is part of the serial, not of its digits. It is looked for
    # anywhere in the text: a replacement note carries it at the start or
    # the end.
    if "*" in serial:
        found.add("star")

    d = digits_of(serial)
    if len(d) != SERIAL_DIGITS:
        return found  # incomplete: say nothing rather than something wrong

    found |= _positional_designations(d)
    found |= _pattern_designations(d)

    # `fancy_serial` is the umbrella over *digit patterns* only. A star note is
    # a replacement note, which is a different question on a grading form and
    # a different suffix on the catalog number: a star alone says nothing of
    # the digits, so it does not make a serial fancy.
    if found & DIGIT_PATTERNS:
        found.add("fancy_serial")

    # Five digits at either end that are a US ZIP code. About a third of all
    # five-digit numbers are one, so more than half of all serials earn it:
    # it is a place a note can be tied to, not a rare pattern, and so it is
    # no digit pattern and does not make a serial fancy.
    if is_zip_code(d[:5]) or is_zip_code(d[-5:]):
        found.add("zip_code")
    return found


def serial_zip_codes(serial: str | None) -> list[ZipPlace]:
    """The ZIP codes at the start and the end of a full serial, in that order.

    One ZIP code read at both ends is listed once. A short serial has none:
    its ends are not known.
    """
    d = digits_of(serial or "")
    if len(d) != SERIAL_DIGITS:
        return []
    found = [place for place in (place_of(d[:5]), place_of(d[-5:])) if place]
    return list(dict.fromkeys(found))


def designations(
    serial: str | None,
    *,
    note_type: str | None,
    face: Decimal | None,
    series_year: int | None,
    district: str | None = None,
) -> set[str]:
    """`analyze(serial)` plus what needs more of the note than its serial.

    Duplicate Serial needs the note's class. District ZIP needs `district`,
    the letter of the Reserve Bank that issued it: a ZIP code at either end
    lying in that district. Neither is a digit pattern, so neither adds
    Fancy Serial. District ZIP says all that ZIP Code says, and more, so a
    note that earns it no longer earns ZIP Code too (the owner's ruling).
    """
    if not serial:
        return set()
    found = analyze(serial)
    if is_duplicate(note_type, face, series_year, serial):
        found.add("duplicate_serial")
    if district and any(district in z.districts for z in serial_zip_codes(serial)):
        found.add("district_zip")
        found.discard("zip_code")
    return found


#: A small-size US serial: one or two prefix letters, eight digits, one suffix
#: letter, with a star replacing either letter on a replacement note.
WELL_FORMED = re.compile(r"^(?:\*|[A-Z]{1,2})\d{8}[*A-Z]$")


def _attributes(db: Session) -> tuple[dict[str, int], set[str]]:
    """Every attribute's id by code, and the codes of those retired."""
    attribute_ids: dict[str, int] = {}
    retired: set[str] = set()
    for ident, code, active in db.execute(
        select(ItemAttribute.id, ItemAttribute.code, ItemAttribute.is_active)
    ):
        attribute_ids[code] = ident
        if not active:
            retired.add(code)
    return attribute_ids, retired


def _links_in_force_from_this_rule(
    db: Session, item_ids: Collection[int] | None
) -> dict[int, set[int]]:
    """The links in force this module added, by item: the only ones it may take back.

    `item_ids` of None means every item.
    """
    query = select(
        ItemAttributeLink.inventory_item_id,
        ItemAttributeLink.item_attribute_id,
    ).where(
        ItemAttributeLink.derived_by == RULE,
        ItemAttributeLink.removed_at.is_(None),
    )
    if item_ids is not None:
        query = query.where(ItemAttributeLink.inventory_item_id.in_(item_ids))
    mine: dict[int, set[int]] = {}
    for item_id, derived_id in db.execute(query).tuples():
        mine.setdefault(item_id, set()).add(derived_id)
    return mine


def _every_link(db: Session, item_ids: Collection[int] | None) -> set[tuple[int, int]]:
    """Every (item, attribute) link, removed ones included.

    A designation a person took away keeps its row, marked removed, so it
    is found here and not put back. `item_ids` of None means every item.
    """
    query = select(
        ItemAttributeLink.inventory_item_id,
        ItemAttributeLink.item_attribute_id,
    )
    if item_ids is not None:
        query = query.where(ItemAttributeLink.inventory_item_id.in_(item_ids))
    return set(db.execute(query).tuples().all())


def _notes(
    db: Session, item_ids: Collection[int] | None
) -> list[
    tuple[int, str, str | None, str | None, Decimal | None, int | None, str | None]
]:
    """Each unsplit note's id, code, serial, type, face, series and district.

    The district is the issuing Bank's letter. One query. An item without a
    currency detail row is not a note and is not returned. `item_ids` of
    None means every note.
    """
    query = (
        select(
            InventoryItem.id,
            InventoryItem.item_code,
            CurrencyDetail.serial_number,
            NoteType.code,
            Denomination.face_value,
            CurrencyDetail.series_year,
            FedDistrict.letter,
        )
        .join(CurrencyDetail, CurrencyDetail.inventory_item_id == InventoryItem.id)
        .outerjoin(NoteType, NoteType.id == CurrencyDetail.note_type_id)
        .outerjoin(FedDistrict, FedDistrict.id == CurrencyDetail.fed_district_id)
        .outerjoin(Denomination, Denomination.id == InventoryItem.denomination_id)
        .where(InventoryItem.split_at.is_(None))
    )
    if item_ids is not None:
        query = query.where(InventoryItem.id.in_(item_ids))
    return list(db.execute(query).tuples())


@dataclass
class _Plan:
    """What a pass would write, and what it found on the way."""

    stats: Counter = field(default_factory=Counter)
    incomplete: list[tuple[str, str]] = field(default_factory=list)
    to_add: list[ItemAttributeLink] = field(default_factory=list)
    to_remove: list[tuple[int, int]] = field(default_factory=list)


def _plan(db: Session, item_ids: Collection[int] | None) -> _Plan:
    """Work out the links to add and take back for these notes, writing nothing.

    A designation this module added, still in force, that the note no longer
    earns -- its serial or series was corrected -- is taken back. One a
    person set, or removed, is never touched. A retired designation is not
    added anywhere, and the links it already has are left as they are.
    """
    attribute_ids, retired = _attributes(db)
    codes = {ident: code for code, ident in attribute_ids.items()}
    mine = _links_in_force_from_this_rule(db, item_ids)
    existing = _every_link(db, item_ids)
    plan = _Plan()

    for item_id, item_code, serial, note_type, face, series_year, district in _notes(
        db, item_ids
    ):
        earned = designations(
            serial,
            note_type=note_type,
            face=face,
            series_year=series_year,
            district=district,
        )
        earned_ids = {attribute_ids[c] for c in earned if c in attribute_ids}
        for stale_id in sorted(mine.get(item_id, set()) - earned_ids):
            plan.stats[f"stale:{codes[stale_id]}"] += 1
            plan.to_remove.append((item_id, stale_id))
        if not serial:
            continue
        if is_incomplete(serial) and _owes_eight_digits(note_type, series_year):
            plan.stats["incomplete_serial"] += 1
            plan.incomplete.append((item_code, serial))
        plan.to_add += _missing_links(
            item_id, earned - retired, attribute_ids, existing, plan.stats
        )
        for code in sorted(earned & retired):
            # Retired: no new use of it, but the links it has stay as they are.
            plan.stats[f"retired_attribute:{code}"] += 1
    return plan


def derive(db: Session, item_ids: Collection[int]) -> Counter:
    """Bring these notes' serial designations up to date, without committing.

    Called on every save (`classifier_defaults.refresh_items`), inside the
    caller's transaction. Adds what each note's serial and class earn and it
    lacks, and takes back what this module added that they no longer earn,
    under the rules of `_plan`. Items that are not notes are passed over.
    """
    if not item_ids:
        return Counter()
    plan = _plan(db, item_ids)
    _stage(db, plan)
    return plan.stats


def run(db: Session, *, commit: bool) -> tuple[Counter, list[tuple[str, str]]]:
    """Report, and optionally record, the designations every note earns.

    `derive` over every unsplit note, with the report: the same rules as a
    save. Nothing is written unless `commit` is true.
    """
    plan = _plan(db, None)
    if commit and (plan.to_add or plan.to_remove):
        _stage(db, plan)
        db.commit()
    return plan.stats, plan.incomplete


def _missing_links(
    item_id: int,
    earned: set[str],
    attribute_ids: dict[str, int],
    existing: set[tuple[int, int]],
    stats: Counter,
) -> list[ItemAttributeLink]:
    """The links to add for the designations an item earns and lacks.

    Each designation is counted in `stats`: unknown to the vocabulary,
    already linked (a removed link included), or missing.
    """
    links: list[ItemAttributeLink] = []
    for code in earned:
        attribute_id = attribute_ids.get(code)
        if attribute_id is None:
            stats[f"unknown_attribute:{code}"] += 1
            continue
        if (item_id, attribute_id) in existing:
            stats[f"already:{code}"] += 1
            continue
        stats[f"missing:{code}"] += 1
        links.append(
            ItemAttributeLink(
                inventory_item_id=item_id,
                item_attribute_id=attribute_id,
                source=ProvenanceSource.derived,
                derived_by=RULE,
            )
        )
    return links


def _stage(db: Session, plan: _Plan) -> None:
    """Delete the stale links and add the missing ones, and count both.

    Staged in the session only: the caller commits.
    """
    for key in plan.to_remove:
        stale = db.get(ItemAttributeLink, key)
        if stale is not None:
            db.delete(stale)
    db.add_all(plan.to_add)
    if plan.to_add:
        plan.stats["written"] = len(plan.to_add)
    if plan.to_remove:
        plan.stats["taken_back"] = len(plan.to_remove)


def main(argv: list[str] | None = None) -> int:
    """Report or apply the derived designations."""
    parser = argparse.ArgumentParser(prog="serial_patterns", description=__doc__)
    parser.add_argument("--commit", action="store_true", help="record them")
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        stats, incomplete = run(db, commit=args.commit)

    missing = {
        k[len("missing:") :]: v for k, v in stats.items() if k.startswith("missing:")
    }
    if missing:
        print("designations the data does not carry:")
        for code, count in sorted(missing.items(), key=lambda kv: -kv[1]):
            print(f"  {code:<16}{count:>5}")
    stale = {k[len("stale:") :]: v for k, v in stats.items() if k.startswith("stale:")}
    if stale:
        print("\ndesignations derived here that the serial no longer earns:")
        for code, count in sorted(stale.items(), key=lambda kv: -kv[1]):
            print(f"  {code:<16}{count:>5}")
    if stats.get("incomplete_serial"):
        print(
            f"\nincomplete serials (small-size Federal notes with fewer than "
            f"{SERIAL_DIGITS} digits): "
            f"{stats['incomplete_serial']}"
        )
        for code, serial in incomplete[:8]:
            print(f"  {code}  {serial!r}")
    if stats.get("written"):
        print(f"\nrecorded {stats['written']} designations")
    if stats.get("taken_back"):
        print(f"\ntook back {stats['taken_back']} designations")
    if not args.commit:
        print("\n(dry run -- nothing written; pass --commit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
