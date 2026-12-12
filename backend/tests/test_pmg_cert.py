# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`app.pmg_cert`: a saved PMG cert page read, and a National's bank split out.

The descriptions are the shapes PMG writes; the banks in them are real
places PMG prints on its public cert pages, used here only as shapes.
"""

from __future__ import annotations

import pytest
from app.pmg_cert import cert_key, national_bank, parse_records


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
    ],
)
def test_anything_else_is_no_split(title: str) -> None:
    assert national_bank(title) is None


def test_a_cert_number_is_matched_with_or_without_its_dash() -> None:
    assert cert_key("2609646-019") == cert_key("2609646019") == "2609646019"
    assert cert_key(" 2609646 019 ") == "2609646019"


def _record(cert: str, title: str, population: str = "") -> dict[str, object]:
    """One saved page, as the console script writes it."""
    text = (
        f"Hidden error text PMG Cert: {cert} Note Description: {title} "
        f"Note #: 1801-1 Serial #: B1 Grade: 30 EPQ Grade Date 2026-12-01 "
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
