# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The ZIP code file: what it says of a code, and how it is built."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.zip_codes import ZIP_FILE, build, is_zip_code, place_of

_REL_HEADER = (
    "OID_ZCTA5_20|GEOID_ZCTA5_20|NAMELSAD_ZCTA5_20|AREALAND_ZCTA5_20|"
    "AREAWATER_ZCTA5_20|MTFCC_ZCTA5_20|CLASSFP_ZCTA5_20|FUNCSTAT_ZCTA5_20|"
    "OID_COUNTY_20|GEOID_COUNTY_20|NAMELSAD_COUNTY_20|AREALAND_COUNTY_20|"
    "AREAWATER_COUNTY_20|MTFCC_COUNTY_20|CLASSFP_COUNTY_20|FUNCSTAT_COUNTY_20|"
    "AREALAND_PART|AREAWATER_PART"
)


def _rel(code: str, county: str, name: str, land: int) -> str:
    """One relationship-file line: this much of a ZIP code's land in a county."""
    return f"|{code}||||||||{county}|{name}||||||{land}|0"


@pytest.mark.parametrize(
    ("code", "districts", "place"),
    [
        ("10001", "B", "New York County, NY"),
        # Fairfield County is New York's, the rest of Connecticut Boston's.
        ("06830", "B", "Fairfield County, CT"),
        ("06103", "A", "Hartford County, CT"),
        # The Upper Peninsula is Minneapolis's, the rest of Michigan Chicago's.
        ("49855", "I", "Marquette County, MI"),
        ("48201", "G", "Wayne County, MI"),
        ("63101", "H", "St. Louis city, MO"),
        ("90210", "L", "Los Angeles County, CA"),
        ("00601", "B", "Adjuntas Municipio, PR"),
    ],
)
def test_a_zip_code_names_its_district_and_county(
    code: str, districts: str, place: str
) -> None:
    found = place_of(code)
    assert found is not None
    assert (found.districts, found.place) == (districts, place)


def test_a_zip_code_across_a_district_line_lies_in_both() -> None:
    """Princeton's spreads from Mercer (Philadelphia) into New York's counties."""
    found = place_of("08540")
    assert found is not None
    assert found.districts == "BC"


@pytest.mark.parametrize("digits", ["00000", "99999", "1000", "100011"])
def test_what_is_no_zip_code_has_no_place(digits: str) -> None:
    assert place_of(digits) is None
    assert not is_zip_code(digits)


def test_the_file_names_its_sources() -> None:
    header = [
        line
        for line in ZIP_FILE.read_text(encoding="utf-8").splitlines()
        if line.startswith("#")
    ]
    text = "\n".join(header)
    assert "tab20_zcta520_county20_natl.txt" in text
    assert "TB1901" in text
    assert "public" in text


def test_build_takes_the_districts_of_every_county_with_land(tmp_path: Path) -> None:
    """A ZIP code lies in the district of every county holding some of its land.

    Its place is the county with the most land; a county the table lacks
    takes its state's district when the state has only one.
    """
    rel = tmp_path / "rel.txt"
    rel.write_text(
        "\n".join(
            [
                _REL_HEADER,
                _rel("08540", "34021", "Mercer County", 900),
                _rel("08540", "34035", "Somerset County", 100),
                _rel("08540", "34023", "Middlesex County", 0),
                _rel("99999", "02063", "Chugach Census Area", 5),
                _rel("", "01001", "Autauga County", 7),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    table = tmp_path / "counties.csv"
    table.write_text(
        "STATEFP,GEOID,District\n"
        "34,34021,3\n34,34035,2\n34,34023,2\n"
        "02,02261,12\n02,02020,12\n",
        encoding="cp1252",
    )

    lines = [line for line in build(rel, table) if not line.startswith("#")]

    assert lines == [
        "08540\tBC\tMercer County, NJ",
        "99999\tL\tChugach Census Area, AK",
    ]


def test_build_refuses_a_county_it_cannot_place(tmp_path: Path) -> None:
    """A county missing from the table, in a split state, is no guess."""
    rel = tmp_path / "rel.txt"
    rel.write_text(
        _REL_HEADER + "\n" + _rel("08540", "34099", "New County", 9) + "\n",
        encoding="utf-8",
    )
    table = tmp_path / "counties.csv"
    table.write_text("STATEFP,GEOID,District\n34,34021,3\n34,34035,2\n")

    with pytest.raises(KeyError):
        build(rel, table)
