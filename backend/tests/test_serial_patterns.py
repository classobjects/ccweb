# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Fancy-serial designations derived from the serial number.

These are what a PMG or PCGS submission asks the sender to declare, and they
carry real premiums, so the risk runs both ways: a missed designation sells a
note too cheaply, and a wrong one is a claim the note cannot support.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from app.labels import label_lines, label_text
from app.models import (
    CurrencyDetail,
    Denomination,
    InventoryItem,
    ItemAttribute,
    ItemAttributeLink,
    NoteType,
    utcnow,
)
from app.serial_patterns import (
    DESIGNATIONS,
    analyze,
    designations,
    is_incomplete,
    run,
    serial_zip_codes,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import ItemFactory, build_purchase_order, code_id

#: A star and nothing else: no ladder, repeater or fancy digits.
STAR_SERIAL = "A38164927*"


@pytest.mark.parametrize(
    ("serial", "expected"),
    [
        ("A12344321B", {"radar", "fancy_serial"}),
        ("A12341234B", {"repeater", "fancy_serial"}),
        ("A11112222B", {"binary", "double_quad", "fancy_serial"}),
        ("A12345678B", {"ladder", "fancy_serial"}),
        # Low and high are positional -- where the note sits in the print
        # run -- so they stack with the pattern designations rather than
        # replacing them.
        # Four leading zeros are a run of 4 like any other: a Quad.
        (
            "A00001234B",
            {"low_serial", "partial_ladder", "quad", "fancy_serial"},
        ),
        # Ladder family: Ladder (all eight step). Then by place, 7 Digit
        # Ladder (seven in a row step) else Partial (a run of five, or four
        # consecutive pairs); and by the digits present, Scattered (the
        # eight of a ladder, shuffled) else 7 Digit Scattered (seven
        # consecutive). A note may earn one of each family.
        ("A31452786B", {"scattered_ladder", "fancy_serial"}),
        # No ladder runs past 9 to 0 (the owner's ruling): 6 7 8 9 0 1 2 3
        # is two runs. 0 starts a sequence: 0 1 2 3 4 5 6 7 is a Ladder.
        ("A67890123B", set()),
        ("A01234567B", {"ladder", "fancy_serial"}),
        ("A76543210B", {"ladder", "fancy_serial"}),
        (
            "A81234567B",
            {"scattered_ladder", "7_digit_ladder", "fancy_serial"},
        ),
        ("A12345670B", {"scattered_ladder", "7_digit_ladder", "fancy_serial"}),
        ("A76543215B", {"7_digit_ladder", "fancy_serial"}),
        ("A90123457B", {"partial_ladder", "high_serial", "fancy_serial"}),
        ("A31527640B", {"scattered_ladder", "fancy_serial"}),
        ("A31527649B", {"7_digit_scattered_ladder", "fancy_serial"}),
        ("A31527641B", {"7_digit_scattered_ladder", "fancy_serial"}),
        # Seven in sequence never wraps past 9 to 0: 5 6 7 8 9 0 1 is not
        # seven consecutive digits, nor is 8 9 0 1 2 3 4.
        ("F95781086J", {"high_serial"}),
        ("A90816234B", {"high_serial"}),
        ("A30126545B", {"7_digit_scattered_ladder", "fancy_serial"}),
        ("A31527655B", set()),
        (
            "A12345567B",
            {"partial_ladder", "7_digit_scattered_ladder", "fancy_serial"},
        ),
        (
            "A12345679B",
            {"7_digit_ladder", "fancy_serial"},
        ),
        ("A89012555B", set()),
        ("A56789555B", {"partial_ladder", "fancy_serial"}),
        ("A00112233B", {"partial_ladder", "fancy_serial"}),
        ("A33112200B", {"partial_ladder", "fancy_serial"}),
        ("A99001122B", {"high_serial"}),
        ("A10203040B", set()),
        ("A12321555B", set()),
        ("A11111112B", {"binary", "7_in_a_row", "fancy_serial"}),
        ("A98765432B", {"high_serial", "ladder", "fancy_serial"}),
        (
            "A99999999B",
            {
                "high_serial",
                "solid_serial",
                "radar",
                "repeater",
                "flipper",
                "fancy_serial",
            },
        ),
        ("A04301989B", {"birthday", "fancy_serial"}),
        ("A15141514B", {"trinary", "repeater", "fancy_serial"}),
        ("A25282252B", {"trinary", "5_of_a_kind", "bookends", "fancy_serial"}),
        # Four of one digit then four of another. Binary too -- two distinct
        # digits -- but the arrangement is the thing collectors pay for.
        (
            "E00003333B",
            {"double_quad", "binary", "low_serial", "fancy_serial"},
        ),
        ("A19472856B", set()),
        # Runs of one digit: named only when the longest run is exactly 4 to
        # 7, so a note earns one at most; a run of 8 is a Solid Serial, and a
        # Double Quad (above) is not also a Quad.
        ("A12555578B", {"quad", "fancy_serial"}),
        ("A12222256B", {"5_in_a_row", "fancy_serial"}),
        ("A37777771B", {"6_in_a_row", "trinary", "fancy_serial"}),
        ("A55551555B", {"binary", "quad", "bookends", "fancy_serial"}),
        ("A12333456B", set()),
        # Of a kind: one digit exactly five or six times, not all of them in
        # a row (that is a run). CC-008387 is a Quad and 5 of a Kind both.
        ("K24744441A", {"quad", "5_of_a_kind", "fancy_serial"}),
        ("A31323334B", {"5_of_a_kind", "fancy_serial"}),
        ("A77077717B", {"6_of_a_kind", "trinary", "fancy_serial"}),
        ("A22222132B", {"5_in_a_row", "6_of_a_kind", "trinary", "fancy_serial"}),
        ("A13151715B", set()),
        # Super Radar: six middle digits one digit, not the ends'. A Radar too.
        (
            "A27777772B",
            {"radar", "super_radar", "6_in_a_row", "binary", "fancy_serial"},
        ),
        ("A27733772B", {"radar", "trinary", "fancy_serial"}),
        # Super Repeater: two different digits four times. A Repeater too.
        ("A45454545B", {"repeater", "super_repeater", "binary", "fancy_serial"}),
        ("A45544554B", {"repeater", "radar", "binary", "fancy_serial"}),
        # Bookend: first three digits again at the end; a Repeater is not one,
        # and two matching digits (the 83549483 of some guides) are not enough.
        ("A12358123B", {"bookends", "fancy_serial"}),
        ("A83549483B", set()),
        # Flipper: every digit turns (0 1 6 8 9). Rotator: and reads the same.
        ("A10110100B", {"binary", "flipper", "fancy_serial"}),
        ("A69811869B", {"flipper", "rotator", "fancy_serial"}),
        ("A16088091B", {"flipper", "rotator", "fancy_serial"}),
        # A Solid of turning digits is both; nines turn into sixes.
        (
            "M88888888",
            {
                "solid_serial",
                "radar",
                "repeater",
                "flipper",
                "rotator",
                "fancy_serial",
            },
        ),
        ("A16080897B", set()),
    ],
)
def test_designations(serial: str, expected: set[str]) -> None:
    """The digit patterns and the positions; ZIP Code has tests of its own.

    More than half of all serials carry a ZIP code at one end, so it is left
    out here rather than added to most of the rows.
    """
    assert analyze(serial) - {"zip_code"} == expected


def test_every_derived_designation_is_seeded() -> None:
    """A code the rules give out but the seed lacks is derived on no install.

    `_missing_links` passes over a code the vocabulary does not have, so an
    attribute added only by hand on one database would be derived there and
    nowhere else.
    """
    seed = json.loads(
        (Path(__file__).parents[1] / "data/reference/attribute.json").read_text(
            encoding="utf-8"
        )
    )
    seeded = {row["code"] for row in seed["item_attribute"]}

    assert sorted(DESIGNATIONS - seeded) == []


#: The serial attributes, most unique first: item-attributes-design.md,
#: "The order of serial attributes", where each is counted over every
#: eight-digit serial. Then those no serial measures, in their old order.
RAREST_FIRST = [
    "ladder",
    "solid_serial",
    "double_quad",
    "super_radar",
    "super_repeater",
    "7_digit_ladder",
    "7_in_a_row",
    "rotator",
    "6_in_a_row",
    "low_serial",
    "radar",
    "repeater",
    "binary",
    "6_of_a_kind",
    "5_in_a_row",
    "partial_ladder",
    "birthday",
    "bookends",
    "scattered_ladder",
    "5_of_a_kind",
    "flipper",
    "quad",
    "trinary",
    "7_digit_scattered_ladder",
    "fancy_serial",
    "district_zip",
    "high_serial",
    "zip_code",
    "star",
    "consecutive",
    # Added by the owner, after every shipped one.
    "centennial",
    "doubles_all_pairs",
    "gas_pump",
    "matched_pair",
    "over_inked_digit",
    "pairs",
    "rollover",
]


def test_serial_attributes_sort_rarest_first_before_any_other() -> None:
    """Listed by sort order, an item's serial attributes lead with the rarest.

    And all of them before every other group, so a variety does not split
    them on a label line or in a description.
    """
    rows = json.loads(
        (Path(__file__).parents[1] / "data/reference/attribute.json").read_text(
            encoding="utf-8"
        )
    )["item_attribute"]
    serial = sorted(
        (r for r in rows if r["attribute_group"] == "serial"),
        key=lambda r: r["sort_order"],
    )
    assert [r["code"] for r in serial] == RAREST_FIRST
    assert len({r["sort_order"] for r in serial}) == len(serial)
    others = [r["sort_order"] for r in rows if r["attribute_group"] != "serial"]
    assert serial[-1]["sort_order"] < min(others)


@pytest.mark.parametrize(
    ("serials", "code", "count"),
    [
        # Small enough to count every serial that could qualify: a Solid is
        # one digit, a Rotator is fixed by its first four turnable digits.
        ([f"{d}" * 8 for d in "0123456789"], "solid_serial", 10),
        (
            [
                a
                + b
                + c
                + d
                + "".join(
                    {"0": "0", "1": "1", "6": "9", "8": "8", "9": "6"}[x]
                    for x in (d, c, b, a)
                )
                for a in "01689"
                for b in "01689"
                for c in "01689"
                for d in "01689"
            ],
            "rotator",
            625,
        ),
    ],
)
def test_the_documented_counts_hold_where_they_can_be_listed(
    serials: list[str], code: str, count: int
) -> None:
    assert sum(code in analyze(f"A{s}A") for s in serials) == count


@pytest.mark.parametrize(
    "serial",
    [
        "A90210487B",  # starts with one (Beverly Hills), and 10487 is none
        "A00010001B",  # ends with one (New York), and 00010 is none
        "A90210001*",  # both, on a star note
    ],
)
def test_five_digits_at_either_end_that_are_a_zip_code_earn_it(serial: str) -> None:
    assert "zip_code" in analyze(serial)


@pytest.mark.parametrize(
    "serial",
    [
        "A00000412B",  # 00000 and 00412 are no ZIP code
        "A99999999B",  # nor is 99999
        "A1902104B",  # a ZIP code in a short serial says nothing
    ],
)
def test_no_zip_code_at_either_end_earns_nothing(serial: str) -> None:
    assert "zip_code" not in analyze(serial)


def test_a_zip_code_is_neither_described_nor_printed() -> None:
    """The owner's ruling: an attribute to find notes by, not to read."""
    from app.item_descriptions import UNDESCRIBED_ATTRIBUTES
    from app.labels import _UNPRINTED_ATTRIBUTES

    assert "zip_code" in UNDESCRIBED_ATTRIBUTES
    assert "zip_code" in _UNPRINTED_ATTRIBUTES


@pytest.mark.parametrize(
    ("serial", "district", "earned"),
    [
        ("B10001234B", "B", True),  # starts with New York's 10001
        ("L12310001A", "B", True),  # ends with it
        ("B10001234B", "L", False),  # a New York ZIP code on a San Francisco note
        ("C08540999C", "C", True),  # Princeton crosses into Philadelphia's
        ("C08540999C", "B", True),  # ... and New York's
        ("A00000412B", "A", False),  # no ZIP code at all
        ("B1000123B", "B", False),  # a short serial's ends are not known
    ],
)
def test_district_zip_is_a_zip_code_in_the_note_s_own_district(
    serial: str, district: str, earned: bool
) -> None:
    found = designations(
        serial, note_type=None, face=None, series_year=None, district=district
    )
    assert ("district_zip" in found) is earned
    # District ZIP says all ZIP Code does, and more: never both.
    if earned:
        assert "zip_code" not in found


def test_no_district_no_district_zip() -> None:
    """A Silver Certificate names no Bank: nothing to match."""
    found = designations(
        "B10001234B", note_type=None, face=None, series_year=None, district=None
    )
    assert "zip_code" in found
    assert "district_zip" not in found


def test_a_zip_code_outside_the_district_is_still_a_zip_code() -> None:
    """Only a ZIP code in the note's own district stands in for ZIP Code."""
    found = designations(
        "B10001234B", note_type=None, face=None, series_year=None, district="L"
    )
    assert "zip_code" in found
    assert "district_zip" not in found


def test_a_district_zip_is_described_and_printed() -> None:
    """Rarer by far than ZIP Code: the owner's ruling puts it in the words."""
    from app.item_descriptions import UNDESCRIBED_ATTRIBUTES
    from app.labels import _UNPRINTED_ATTRIBUTES

    assert "district_zip" not in UNDESCRIBED_ATTRIBUTES
    assert "district_zip" not in _UNPRINTED_ATTRIBUTES


def test_a_serial_lists_its_zip_codes_start_first_and_once() -> None:
    assert [z.code for z in serial_zip_codes("B10001234B")] == ["10001"]
    assert [z.code for z in serial_zip_codes("A90210001*")] == ["90210", "10001"]
    # A solid serial reads Trumbull County's 44444 at both ends.
    assert [z.code for z in serial_zip_codes("D44444444D")] == ["44444"]
    assert serial_zip_codes("A1000100A") == []
    assert serial_zip_codes(None) == []


def test_a_zip_code_alone_does_not_make_a_serial_fancy() -> None:
    """More than half of all serials carry one: a place, not a pattern."""
    found = analyze("A90210487B")
    assert "zip_code" in found
    assert "fancy_serial" not in found


def test_a_star_is_not_a_fancy_serial() -> None:
    """Two different questions on a grading form, and two different suffixes.

    A star swept into `fancy_serial` would be a claim about the note's digits
    that its digits do not support.
    """
    plain_star = analyze("A19476027*")  # no pattern, and no ZIP code
    assert plain_star == {"star"}
    assert "fancy_serial" not in plain_star

    # A star note whose digits *are* patterned earns both, separately.
    both = analyze("A12344321*")
    assert {"star", "radar", "fancy_serial"} <= both


def test_short_serials_yield_no_pattern() -> None:
    """The eight-digit rule.

    "59" has two distinct digits, so a naive binary test calls it a binary
    note. It is a truncated field, not a note, and reading patterns from a
    short serial would invent designations.
    """
    for serial in ("59", "887", "1791040", "99V7711"):
        assert is_incomplete(serial)
        assert analyze(serial) - {"star"} == set()


def test_a_short_serial_still_shows_its_star() -> None:
    """The asterisk is not a digit pattern, so truncation does not hide it."""
    assert analyze("*59") == {"star"}


def test_consecutive_is_never_derived() -> None:
    """It describes a run of notes, which one serial cannot show.

    It is recorded by a person who knows they bought a run. No single serial
    could establish that, so this must not try.
    """
    for serial in ("A12345678B", "A00000001B", "M88888888"):
        assert "consecutive" not in analyze(serial)


def test_empty_serial_is_silent() -> None:
    assert analyze("") == set()


# ---------------------------------------------------------------------------
# The pass over the collection
# ---------------------------------------------------------------------------


def _note(db: Session, make_item: ItemFactory, serial: str) -> InventoryItem:
    """A bought banknote with this serial number, its words naming no attribute."""
    note = make_item(
        kind="currency",
        description="plain",
        grade_id=None,
        strike_type_id=None,
        item_cost=Decimal("5.00"),
    )
    db.add(CurrencyDetail(inventory_item_id=note.id, serial_number=serial))
    db.commit()
    return note


def _links(db: Session, item: InventoryItem) -> list[tuple[str, str | None]]:
    """The item's attribute links in force: code, and the rule that added it."""
    return sorted(
        db.execute(
            select(ItemAttribute.code, ItemAttributeLink.derived_by)
            .join(
                ItemAttribute, ItemAttribute.id == ItemAttributeLink.item_attribute_id
            )
            .where(
                ItemAttributeLink.inventory_item_id == item.id,
                ItemAttributeLink.removed_at.is_(None),
            )
        ).tuples()
    )


@pytest.mark.parametrize(
    ("serial", "note_type", "series_year", "reported"),
    [
        # A small-size Federal note prints eight digits: seven is a typo.
        ("E9801342C", "frn", 1974, True),
        ("A0260959B", "silver_certificate", 1957, True),
        ("C335942A", "frbn", 1929, True),
        # Valid serials of another length: a 1929 National Bank Note's six
        # digits, a large-size note's, and a note with no Federal type -- a
        # Goldback, a foreign note, an obsolete.
        ("F003716A", "national_bank_note", 1929, False),
        ("B175109", "frn", 1918, False),
        ("AN71099", None, 2026, False),
        ("1791040", None, 1939, False),
    ],
)
def test_only_a_short_small_size_federal_serial_is_reported_incomplete(
    db: Session,
    make_item: ItemFactory,
    serial: str,
    note_type: str | None,
    series_year: int,
    reported: bool,
) -> None:
    """The pass lists a serial as incomplete only where eight digits are due."""
    note = _note(db, make_item, serial)
    detail = db.get_one(CurrencyDetail, note.id)
    detail.series_year = series_year
    detail.note_type_id = code_id(db, NoteType, note_type) if note_type else None
    db.commit()

    stats, incomplete = run(db, commit=False)

    assert ((note.item_code, serial) in incomplete) is reported
    assert stats["incomplete_serial"] == len(incomplete)


def test_a_retired_designation_is_not_added(
    db: Session, make_item: ItemFactory
) -> None:
    """Retiring a value stops every new use of it, the pass's included."""
    note = _note(db, make_item, STAR_SERIAL)
    star = db.scalars(select(ItemAttribute).where(ItemAttribute.code == "star")).one()
    star.is_active = False
    db.commit()

    stats, _ = run(db, commit=True)

    assert _links(db, note) == []
    assert stats["retired_attribute:star"] == 1


def test_a_retired_designation_the_pass_added_is_kept(
    db: Session, make_item: ItemFactory
) -> None:
    """Retiring leaves every record that uses the value as it is."""
    note = _note(db, make_item, STAR_SERIAL)
    run(db, commit=True)
    star = db.scalars(select(ItemAttribute).where(ItemAttribute.code == "star")).one()
    star.is_active = False
    db.commit()

    run(db, commit=True)

    assert _links(db, note) == [("star", "serial_pattern")]


def test_links_merged_into_another_attribute_survive_the_next_pass(
    db: Session,
    make_item: ItemFactory,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    """A merge moves the pass's links to a value the pass does not derive.

    They are then the merge's, not the pass's: a pass that read them as its
    own would take them back as designations the serial no longer earns.
    """
    note = _note(db, make_item, STAR_SERIAL)
    run(db, commit=True)
    made = client.post(
        "/api/reference/item_attribute",
        json={
            "code": "replacement_test",
            "label": "Replacement Test",
            "extra": {"applies_to": "currency", "attribute_group": "serial"},
        },
        headers=admin_headers,
    )
    assert made.status_code == 201, made.text
    merged = client.post(
        "/api/reference/item_attribute/star/merge",
        json={"into": "replacement_test"},
        headers=admin_headers,
    )
    assert merged.status_code == 200, merged.text

    run(db, commit=True)

    assert _links(db, note) == [("replacement_test", None)]


def test_links_merged_into_a_designation_the_pass_derives_stay_its_own(
    db: Session,
    make_item: ItemFactory,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    """Into a code the pass derives, the link is still the pass's to judge."""
    note = _note(db, make_item, "A12344321B")
    run(db, commit=True)
    assert ("radar", "serial_pattern") in _links(db, note)
    merged = client.post(
        "/api/reference/item_attribute/radar/merge",
        json={"into": "repeater"},
        headers=admin_headers,
    )
    assert merged.status_code == 200, merged.text

    assert ("repeater", "serial_pattern") in _links(db, note)


# ---------------------------------------------------------------------------
# On save
# ---------------------------------------------------------------------------

RADAR_SERIAL = "A12344321B"
PLAIN_SERIAL = "A19472856B"


def _patch(
    client: TestClient,
    headers: dict[str, str],
    item: InventoryItem,
    changes: dict[str, object],
) -> None:
    """Save these changes through the item editor's endpoint."""
    path = f"/api/inventory/{item.id}"
    version = client.get(path, headers=headers).json()["version"]
    response = client.patch(path, json={**changes, "version": version}, headers=headers)
    assert response.status_code == 200, response.text


def test_saving_a_serial_derives_its_designations(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A serial saved in the editor gets its designations in the same save."""
    note = _note(db, make_item, PLAIN_SERIAL)

    _patch(client, admin_headers, note, {"serial_number": RADAR_SERIAL})

    db.expire_all()
    links = _links(db, note)
    assert ("radar", "serial_pattern") in links
    assert ("fancy_serial", "serial_pattern") in links


def test_correcting_the_serial_takes_back_what_was_derived(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A serial corrected to an ordinary number loses the radar it was given."""
    note = _note(db, make_item, PLAIN_SERIAL)
    _patch(client, admin_headers, note, {"serial_number": RADAR_SERIAL})

    _patch(client, admin_headers, note, {"serial_number": PLAIN_SERIAL})

    db.expire_all()
    codes = {code for code, _ in _links(db, note)}
    assert "radar" not in codes
    assert "fancy_serial" not in codes


def test_a_removed_designation_is_not_put_back_on_save(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A designation a person removed stays removed through later saves."""
    note = _note(db, make_item, PLAIN_SERIAL)
    _patch(client, admin_headers, note, {"serial_number": RADAR_SERIAL})
    db.expire_all()
    kept = [code for code, _ in _links(db, note) if code != "radar"]
    _patch(client, admin_headers, note, {"attributes": kept})

    _patch(client, admin_headers, note, {"rating": "looked at again"})

    db.expire_all()
    assert "radar" not in {code for code, _ in _links(db, note)}


def test_the_note_s_district_decides_district_zip_on_save(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """Recorded in the same save, then corrected: the link follows the Bank."""
    note = _note(db, make_item, PLAIN_SERIAL)

    _patch(client, admin_headers, note, {"serial_number": "B10001234B"})
    db.expire_all()
    assert "district_zip" not in {code for code, _ in _links(db, note)}

    _patch(client, admin_headers, note, {"fed_district": "B"})
    db.expire_all()
    assert ("district_zip", "serial_pattern") in _links(db, note)
    # ZIP Code, which this rule added, is taken back: District ZIP says it.
    assert "zip_code" not in {code for code, _ in _links(db, note)}

    _patch(client, admin_headers, note, {"fed_district": "L"})
    db.expire_all()
    codes = {code for code, _ in _links(db, note)}
    assert "district_zip" not in codes
    assert "zip_code" in codes


def test_the_editor_is_told_the_serial_s_zip_codes(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """Where each lies and in which districts, to show beside the attributes."""
    note = _note(db, make_item, "A90210001*")

    detail = client.get(f"/api/inventory/{note.id}", headers=admin_headers).json()

    assert detail["serial_zips"] == [
        {"code": "90210", "place": "Los Angeles County, CA", "districts": "L"},
        {"code": "10001", "place": "New York County, NY", "districts": "B"},
    ]
    coin = make_item(kind="coin")
    detail = client.get(f"/api/inventory/{coin.id}", headers=admin_headers).json()
    assert detail["serial_zips"] == []


def test_a_bulk_edit_derives_too(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A serial set by a bulk edit is derived on every note it reaches."""
    notes = [_note(db, make_item, PLAIN_SERIAL) for _ in range(2)]

    response = client.post(
        "/api/inventory/bulk",
        json={
            "ids": [n.id for n in notes],
            "changes": {"serial_number": RADAR_SERIAL},
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text

    db.expire_all()
    for note in notes:
        assert ("radar", "serial_pattern") in _links(db, note)


#: A Series 2013 $1 New York star in the first printed-twice range.
DUPLICATE_SERIAL = "B00000002*"


def _series_2013_dollar(changes: dict[str, object]) -> dict[str, object]:
    """These changes, on a Series 2013 $1 Federal Reserve Note."""
    return {
        "note_type": "frn",
        "denomination": "usd_note_1",
        "series_year": 2013,
        **changes,
    }


def test_series_2013_b_star_gets_duplicate_on_save(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """Duplicate Serial is derived on save with the star, from the note's class."""
    note = _note(db, make_item, PLAIN_SERIAL)

    _patch(
        client,
        admin_headers,
        note,
        _series_2013_dollar({"serial_number": DUPLICATE_SERIAL}),
    )

    db.expire_all()
    links = _links(db, note)
    assert ("duplicate_serial", "serial_pattern") in links
    assert ("star", "serial_pattern") in links


def test_correcting_the_series_takes_back_duplicate_serial(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A series corrected out of the range loses Duplicate Serial."""
    note = _note(db, make_item, PLAIN_SERIAL)
    _patch(
        client,
        admin_headers,
        note,
        _series_2013_dollar({"serial_number": DUPLICATE_SERIAL}),
    )

    _patch(client, admin_headers, note, {"series_year": 2017})

    db.expire_all()
    codes = {code for code, _ in _links(db, note)}
    assert "duplicate_serial" not in codes
    assert "star" in codes


def test_the_pass_keeps_and_adds_duplicate_serial(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """The pass by hand judges Duplicate Serial as the save does.

    It neither takes back the link a save added nor misses a note that was
    never saved through the editor.
    """
    saved = _note(db, make_item, PLAIN_SERIAL)
    _patch(
        client,
        admin_headers,
        saved,
        _series_2013_dollar({"serial_number": DUPLICATE_SERIAL}),
    )
    unsaved = _note(db, make_item, "B00000003*")
    unsaved.denomination_id = code_id(db, Denomination, "usd_note_1")
    detail = db.get_one(CurrencyDetail, unsaved.id)
    detail.note_type_id = code_id(db, NoteType, "frn")
    detail.series_year = 2013
    db.commit()

    run(db, commit=True)

    db.expire_all()
    assert ("duplicate_serial", "serial_pattern") in _links(db, saved)
    assert ("duplicate_serial", "serial_pattern") in _links(db, unsaved)


# ---------------------------------------------------------------------------
# On save, as production runs it
# ---------------------------------------------------------------------------
#
# `SessionLocal` (app/database.py) sets `autoflush=False`; the test session
# does not. What reads the links a save has just derived -- the description,
# Duplicate Serial, the label's stale flag -- must see them without a query
# having flushed them first.


def test_a_new_note_s_description_names_the_designations_its_save_derived(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """A note entered with no description is described with its star and radar."""
    order = build_purchase_order(db, vendor_name="Serial Pattern Vendor")
    payload = {
        "purchase_order_id": order.id,
        "item_kind": "currency",
        "source_title": "1999 $1 Federal Reserve Note",
        "item_cost": "20.00",
        "note_type": "frn",
        "denomination": "usd_note_1",
        "series_year": 1999,
        "serial_number": "A12344321*",
        "description": "",
    }
    db.autoflush = False
    try:
        made = client.post("/api/inventory", json=payload, headers=admin_headers)
    finally:
        db.autoflush = True
    assert made.status_code == 201, made.text

    assert "Radar, Star Note" in made.json()["description"]


def test_a_labeled_note_given_a_radar_serial_is_marked_stale(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """The stale flag reads the radar the same save derived."""
    note = _note(db, make_item, PLAIN_SERIAL)
    note.label_applied_at = utcnow()
    note.label_text = label_text(label_lines(db, note))
    db.commit()

    db.autoflush = False
    try:
        _patch(client, admin_headers, note, {"serial_number": RADAR_SERIAL})
    finally:
        db.autoflush = True

    db.expire_all()
    assert db.get_one(InventoryItem, note.id).label_stale is True


def test_duplicate_serial_reads_the_note_type_its_save_filled(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    db: Session,
) -> None:
    """A Series 2013 $1 saved without its class gets FRN, then Duplicate Serial."""
    note = _note(db, make_item, PLAIN_SERIAL)

    db.autoflush = False
    try:
        _patch(
            client,
            admin_headers,
            note,
            {
                "denomination": "usd_note_1",
                "series_year": 2013,
                "serial_number": DUPLICATE_SERIAL,
            },
        )
    finally:
        db.autoflush = True

    db.expire_all()
    assert db.get_one(CurrencyDetail, note.id).note_type_id == code_id(
        db, NoteType, "frn"
    )
    assert ("duplicate_serial", "serial_pattern") in _links(db, note)
