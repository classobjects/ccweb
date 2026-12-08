# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""US ZIP codes and the Federal Reserve districts they lie in.

For the ZIP Code and District ZIP serial designations (`app.serial_patterns`)
and the editor's note of the ZIP codes a serial carries.

`backend/data/us_zip_codes.txt` ships one line per ZIP code: the code, the
letters of the Federal Reserve districts it lies in (two where it crosses a
district line) and the county most of it lies in. Its header names its two
sources, both free to ship (`docs/reference-data.md`); `build` writes it from
them:

- the US Census Bureau's 2020 ZIP Code Tabulation Area to county
  relationship file, for each ZIP code's counties;
- each county's district, as the Board of Governors' *Description of Federal
  Reserve Districts* (March 1996) assigns them, read from the Federal Reserve
  Bank of Kansas City's county table of it (Technical Briefing 19-01).

A ZCTA approximates a ZIP code where people live, so a PO-box-only or
single-business ZIP is not on it: a designation can miss one of those, and
never names a number that is no place.

    python -m app.zip_codes RELATIONSHIP_FILE COUNTY_TABLE
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from pathlib import Path

__all__ = ["ZIP_FILE", "ZipPlace", "build", "is_zip_code", "place_of"]

ZIP_FILE = Path(__file__).resolve().parents[1] / "data" / "us_zip_codes.txt"

#: A district's number to the letter on its notes: 1 Boston is A, 12 San
#: Francisco is L.
_LETTERS = "ABCDEFGHIJKL"

#: State FIPS code to the Postal Service's abbreviation, for the place name.
_STATES = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO",
    "09": "CT", "10": "DE", "11": "DC", "12": "FL", "13": "GA", "15": "HI",
    "16": "ID", "17": "IL", "18": "IN", "19": "IA", "20": "KS", "21": "KY",
    "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
    "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH",
    "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND", "39": "OH",
    "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD",
    "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
    "54": "WV", "55": "WI", "56": "WY", "60": "AS", "66": "GU", "69": "MP",
    "72": "PR", "78": "VI",
}  # fmt: skip

_HEADER = """\
# US ZIP codes, with the Federal Reserve districts they lie in.
# One line per 2020 ZIP Code Tabulation Area (ZCTA5), tab-separated: the
# code; the letters of the districts it lies in, two where it crosses a
# district line; the county most of its land lies in.
# Sources, both free to ship (docs/reference-data.md):
# - US Census Bureau, 2020 ZCTA to county relationship file
#   (www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/
#   tab20_zcta520_county20_natl.txt). A work of the US government: public
#   domain (17 U.S.C. 105).
# - Each county's Federal Reserve district: Board of Governors, Description
#   of Federal Reserve Districts (March 1996), as tabled by county FIPS code
#   in the Federal Reserve Bank of Kansas City's Technical Briefing 19-01
#   (doi.org/10.18651/TB/TB1901, FedCounties.csv). Which district a county
#   lies in is a fact; a county the table lacks takes its state's district
#   where the state has only one.
# A ZCTA approximates a ZIP code with residents; PO-box-only and
# single-business ZIPs are not among them.
# Written by `python -m app.zip_codes`; read by app.zip_codes.
"""


@dataclass(frozen=True)
class ZipPlace:
    """One ZIP code: where it is, and the districts it lies in."""

    code: str
    #: The county most of its land lies in, with the state: "Marion County, IN".
    place: str
    #: The letters of the Federal Reserve districts it lies in: "G", or "BC"
    #: for one that crosses the line between New York and Philadelphia.
    districts: str


@cache
def _places() -> dict[str, ZipPlace]:
    """Every line of the file, read once: lines that are not `#` comments."""
    places = {}
    for line in ZIP_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        code, districts, place = line.split("\t")
        places[code] = ZipPlace(code, place, districts)
    return places


def is_zip_code(digits: str) -> bool:
    """Whether these five digits are a US ZIP code."""
    return len(digits) == 5 and digits in _places()


def place_of(digits: str) -> ZipPlace | None:
    """The ZIP code these five digits are, or None when they are none."""
    return _places().get(digits) if len(digits) == 5 else None


def _county_districts(county_table: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Each county's district letter, and each one-district state's letter."""
    by_county: dict[str, str] = {}
    by_state: dict[str, set[str]] = defaultdict(set)
    # The Kansas City Fed's table is written in Windows-1252 (county names
    # such as Doña Ana).
    with county_table.open(encoding="cp1252", newline="") as table:
        for row in csv.DictReader(table):
            letter = _LETTERS[int(row["District"]) - 1]
            by_county[row["GEOID"]] = letter
            by_state[row["STATEFP"]].add(letter)
    whole = {state: next(iter(ls)) for state, ls in by_state.items() if len(ls) == 1}
    return by_county, whole


def build(relationship_file: Path, county_table: Path) -> list[str]:
    """The file's lines, header first, from the two sources.

    A ZIP code lies in every district of every county it has land in (or,
    with none, any part in). Its place is the county holding most of its
    land. Raises KeyError for a county whose district cannot be told: one
    the table lacks, in a state split between districts.
    """
    by_county, whole_state = _county_districts(county_table)
    # code -> [(land in this county, county GEOID, county name)]
    parts: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    with relationship_file.open(encoding="utf-8-sig", newline="") as rel:
        for row in csv.DictReader(rel, delimiter="|"):
            code = row["GEOID_ZCTA5_20"]
            if code:
                parts[code].append(
                    (
                        int(row["AREALAND_PART"] or 0),
                        row["GEOID_COUNTY_20"],
                        row["NAMELSAD_COUNTY_20"],
                    )
                )

    def district(county: str) -> str:
        return by_county.get(county) or whole_state[county[:2]]

    lines = _HEADER.splitlines()
    for code in sorted(parts):
        counties = parts[code]
        with_land = [c for c in counties if c[0] > 0] or counties
        letters = "".join(sorted({district(c[1]) for c in with_land}))
        _land, county, name = max(counties)
        lines.append(f"{code}\t{letters}\t{name}, {_STATES[county[:2]]}")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Write `ZIP_FILE` from the two source files."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("relationship_file", type=Path)
    parser.add_argument("county_table", type=Path)
    args = parser.parse_args(argv)
    lines = build(args.relationship_file, args.county_table)
    ZIP_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{ZIP_FILE.name}: {len(lines) - len(_HEADER.splitlines())} ZIP codes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
