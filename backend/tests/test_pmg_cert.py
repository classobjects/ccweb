# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`app.pmg_cert`: a saved PMG cert page read, and a National's bank split out.

The descriptions are the shapes PMG writes; the banks in them are real
places PMG prints on its public cert pages, used here only as shapes.
"""

from __future__ import annotations

import pytest
from app.pmg_cert import (
    MAX_BLOCK,
    as_pmg_prints,
    cert_key,
    national_bank,
    parse_record,
    parse_records,
    pmg_grade,
    serial_key,
    wanted_serial,
)


@pytest.mark.parametrize(
    ("title", "split"),
    [
        (
            "The First NB Adairville Kentucky, $10 1929 Ty. 1 Small Size",
            ("The First NB", "Adairville, Kentucky"),
        ),
        (
            "The First NB Hartford Connecticut, $10 1929 Ty. 1 Small Size",
            ("The First NB", "Hartford, Connecticut"),
        ),
        (
            "The National City Bank New York New York, $20 1902 Date Back "
            "National Bank Notes",
            ("The National City Bank", "New York, New York"),
        ),
        # A two-word state, and a two-word town before it.
        (
            "The First National Bank Rocky Mount North Carolina, $5 1929 Ty. 2 "
            "Small Size",
            ("The First National Bank", "Rocky Mount, North Carolina"),
        ),
        (
            "The Riggs NB Washington District of Columbia, $10 1929 Ty. 1 Small Size",
            ("The Riggs NB", "Washington, District of Columbia"),
        ),
        # A bank whose name runs past its bank word: a fixed list of endings.
        (
            "The First NB & Trust Co. Hartford Connecticut, $10 1929 Ty. 1 Small Size",
            ("The First NB & Trust Co.", "Hartford, Connecticut"),
        ),
        (
            "The Citizens NB and Trust Company Testville Kentucky, $10 1929 Ty. 2 "
            "Small Size",
            ("The Citizens NB and Trust Company", "Testville, Kentucky"),
        ),
        (
            "The Peoples Bank Trust Co. Testville Ohio, $5 1929 Ty. 1 Small Size",
            ("The Peoples Bank Trust Co.", "Testville, Ohio"),
        ),
        # "of" joins the bank to its town and belongs to neither.
        (
            "The First NB of Fort Smith Arkansas, $10 1929 Ty. 1 Small Size",
            ("The First NB", "Fort Smith, Arkansas"),
        ),
        (
            "The First NB & Trust Co. of Testville Kentucky, $10 1929 Ty. 1 Small Size",
            ("The First NB & Trust Co.", "Testville, Kentucky"),
        ),
    ],
)
def test_a_national_s_description_splits_into_bank_and_town(
    title: str, split: tuple[str, str]
) -> None:
    assert national_bank(title) == split


@pytest.mark.parametrize(
    "title",
    [
        # Not a National: an obsolete note of a state bank.
        "North Carolina, Raleigh, $3 1863 Obsolete Bank Note",
        # No state at the end.
        "The First NB Adairville, $10 1929 Ty. 1 Small Size",
        # A territory is not one of the states.
        "The First NB Guthrie Oklahoma Territory, $10 1902 Red Seal National "
        "Bank Notes",
        # No bank word before the state.
        "The First Trust Adairville Kentucky, $10 1929 Ty. 1 Small Size",
        # No town between the bank and the state.
        "The First NB Kentucky, $10 1929 Ty. 1 Small Size",
        # Not a National's kind of note at all.
        "Federal Reserve Note Cleveland, $1 1981A Small Size",
        "The First NB Adairville Kentucky, $10 1928 Legal Tender Small Size",
        # No ", $" to end the bank's part.
        "The First NB Adairville Kentucky",
        "",
        # An ending past the bank word that is not on the list: unsure.
        "The First NB & Savings Co. Testville Kentucky, $10 1929 Ty. 1 Small Size",
        "The First NB and Testville Kentucky, $10 1929 Ty. 1 Small Size",
        "The First NB Trust Testville Kentucky, $10 1929 Ty. 1 Small Size",
        # "of" with no town after it.
        "The First NB of Kentucky, $10 1929 Ty. 1 Small Size",
        # A town that does not start as a name does.
        "The First NB at Testville Kentucky, $10 1929 Ty. 1 Small Size",
        # A name that runs on past "of": any town word that belongs to a
        # name leaves it unsplit.
        "The National Bank of Commerce of Seattle Washington, $10 1929 Ty. 1 "
        "Small Size",
        "The First NB of Testville Bank Kentucky, $10 1929 Ty. 1 Small Size",
        # A bank named by nothing but an article and its bank words is the
        # start of a longer name.
        "The Bank of North America Philadelphia Pennsylvania, $10 1929 Ty. 1 "
        "Small Size",
        "The National Bank Testville Kentucky, $10 1929 Ty. 1 Small Size",
    ],
)
def test_anything_else_is_no_split(title: str) -> None:
    assert national_bank(title) is None


def test_a_cert_number_is_matched_with_or_without_its_dash() -> None:
    assert cert_key("2609646-019") == cert_key("2609646019") == "2609646019"
    assert cert_key(" 2609646 019 ") == "2609646019"


def _record(
    cert: str, title: str, population: str = "", serial: str = "B1"
) -> dict[str, object]:
    """One saved page, as the console script writes it."""
    text = (
        f"Hidden error text PMG Cert: {cert} Note Description: {title} "
        f"Note #: 1801-1 Serial #: {serial} Region: US Grade: 30 EPQ "
        "Grade Date 2026-12-01 "
        f"{population} If the information displayed above is incorrect"
    )
    return {
        "path": "/certlookup/x/",
        "status": 200,
        "title": "",
        "imgs": [],
        "text": text,
    }


def test_parse_records_keeps_each_note_and_skips_the_rest() -> None:
    pages = parse_records(
        [
            _record(
                "9900001-001",
                "The First NB Testville Kentucky, $10 1929 Ty. 1 Small Size",
                "Total Graded by PMG In 30EPQ: 531 In Higher Grades: 6,012",
            ),
            {"path": "/certlookup/y/", "status": 403, "text": "Blocked"},
            "not a record",
        ]
    )
    assert list(pages) == ["9900001-001"]
    page = pages["9900001-001"]
    assert (page.population, page.higher, page.grade) == (531, 6012, "30 EPQ")


@pytest.mark.parametrize("records", [{"a": 1}, "text", 3, None])
def test_parse_records_refuses_anything_but_a_list(records: object) -> None:
    with pytest.raises(ValueError, match="list of pages"):
        parse_records(records)


@pytest.mark.parametrize(
    ("printed", "wanted"),
    [
        ("D42121324B", "D42121324B"),
        # A National's two serials: the Treasury's, first, is the one looked for.
        ("B175109 / 23217", "B175109"),
        # No serial on the note: the number is PMG's own, and matches nothing.
        ("None~1082817", ""),
        ("", ""),
    ],
)
def test_the_serial_looked_for_is_the_note_s_own(printed: str, wanted: str) -> None:
    assert wanted_serial(printed) == wanted


def test_a_serial_is_compared_without_spaces_or_case() -> None:
    assert serial_key(" d4212 1324b ") == serial_key("D42121324B") == "D42121324B"


def test_the_page_s_serial_is_read() -> None:
    page = parse_record(_record("9900001-050", "x", serial="B175109 / 23217"))
    assert page is not None
    assert page.serial == "B175109 / 23217"


def test_only_the_start_of_a_long_block_is_read() -> None:
    """A real page's note is some 3.5 KB; past the cap nothing is searched."""
    record = _record("9900001-001", "x" + " pad" * MAX_BLOCK)
    page = parse_record(record)
    assert page is not None
    assert page.cert == "9900001-001"
    assert page.serial == ""
    assert page.grade == ""


@pytest.mark.parametrize(
    ("grade", "parsed"),
    [
        ("30 EPQ", (30, "EPQ")),
        ("15", (15, None)),
        ("66 PPQ", (66, "PPQ")),
        ("Altered Note", None),
        ("Choice Uncirculated 64", None),
        ("64 Net", None),
        ("", None),
    ],
)
def test_pmg_s_grade_reads_as_a_number_and_a_paper_quality(
    grade: str, parsed: tuple[int, str | None] | None
) -> None:
    assert pmg_grade(grade) == parsed


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("2609646011", "2609646-011"),
        ("2609646-011", "2609646-011"),
        ("26090646011", "26090646011"),
        ("260964601", "260964601"),
        ("2609646O11", "2609646O11"),
    ],
)
def test_as_pmg_prints_hyphenates_only_ten_digits(typed: str, stored: str) -> None:
    assert as_pmg_prints(typed) == stored
