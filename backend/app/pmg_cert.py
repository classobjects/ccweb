# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The cert pages, as the browser console script saves them.

Read by two callers: the `pmg_submission` tool, which builds a workbook from
the saved file, and the console's PMG certs import (`routers.pmg_certs`),
which fills population and a National's bank from it. Neither fetches a
page: the owner's own browser saves them (docs/reference-data.md).

The script (`pmg_submission/console.py`) saves one record per note:
`{"path", "status", "title", "imgs", "text"}`. `text` is the page's visible
text with whitespace collapsed; `imgs` is every image address in its HTML.

Two things about that text:

* PMG's page carries its error messages ("Your search activity has
  exceeded our limits ...") in every response, hidden until needed. They
  are not a refusal: the note's own fields follow them. Only the block from
  "PMG Cert:" to "If the information" is the note.
* "Pedigree:" appears only when PMG assigned one (an error, a fancy serial).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: Where PMG keeps the images; each note has its own randomly named folder.
IMAGE_HOST = "https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/"

#: A side of the note.
NoteSide = Literal["obverse", "reverse"]

#: PMG's file for each side, named the other way round: `_REV.jpg` is the
#: holder's front -- the grade label over the note's face (portrait, serial,
#: seals) -- and `_OBV.jpg` its back. Seen on every note of invoice 2609646
#: that was looked at (001, 002, 020).
PMG_FILE: dict[NoteSide, str] = {"obverse": "REV", "reverse": "OBV"}

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_IMAGE = re.compile(rf"/({_UUID})/(?:TN_)?PMG(\d+-\d{{3}})_(?:OBV|REV)\.jpg")


def _field(block: str, label: str, until: str) -> str:
    """The text between `label:` and the next label, or empty."""
    found = re.search(rf"{re.escape(label)}:? (.*?) {re.escape(until)}", block)
    return found.group(1).strip() if found else ""


def _count(text: str) -> int:
    """A population figure such as `1,932`."""
    return int(text.replace(",", ""))


@dataclass(frozen=True)
class CertPage:
    """What one cert page says about its note."""

    cert: str
    status: int | None
    title: str
    grade: str
    pedigree: str
    population: int | None
    higher: int | None
    image_folder: str

    def image_url(self, side: NoteSide, *, thumbnail: bool = False) -> str:
        """The full-size image (or PMG's thumbnail) of one side; empty if none."""
        if not self.image_folder:
            return ""
        prefix = "TN_" if thumbnail else ""
        name = f"PMG{self.cert}_{PMG_FILE[side]}.jpg"
        return f"{IMAGE_HOST}{self.image_folder}/{prefix}{name}"


def parse_record(record: dict[str, object]) -> CertPage | None:
    """One saved record as a CertPage; None if it holds no note's fields."""
    text = str(record.get("text") or "")
    start = text.find("PMG Cert:")
    if start < 0:
        return None
    end = text.find("If the information", start)
    block = text[start : end if end >= 0 else len(text)]
    cert_found = re.match(r"PMG Cert: (\d+-\d{3})", block)
    if not cert_found:
        return None
    cert = cert_found.group(1)
    population = re.search(r"In \S+: ([\d,]+) In Higher Grades: ([\d,]+)", block)
    folder = ""
    images = record.get("imgs")
    for url in images if isinstance(images, list) else []:
        found = _IMAGE.search(str(url))
        if found and found.group(2) == cert:
            folder = found.group(1)
            break
    status = record.get("status")
    return CertPage(
        cert=cert,
        status=status if isinstance(status, int) else None,
        title=_field(block, "Note Description", "Note #:"),
        grade=_field(block, "Grade", "Grade Date"),
        pedigree=_field(block, "Pedigree", "Total Graded"),
        population=_count(population.group(1)) if population else None,
        higher=_count(population.group(2)) if population else None,
        image_folder=folder,
    )


def parse_records(records: object) -> dict[str, CertPage]:
    """The saved cert pages, by cert number; records without a note skipped.

    `records` is the file's parsed JSON. Anything but a list is a ValueError:
    it is not what the console script saves.
    """
    if not isinstance(records, list):
        raise ValueError("not the console script's list of pages")
    pages = {}
    for record in records:
        if isinstance(record, dict):
            page = parse_record(record)
            if page is not None:
                pages[page.cert] = page
    return pages


def read_certs_json(path: Path) -> dict[str, CertPage]:
    """The saved cert pages in `path`, by cert number."""
    try:
        return parse_records(json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def cert_key(cert: str) -> str:
    """A cert number as matched: PMG's `2609646-019` and a typed `2609646019` agree.

    Dashes and spaces are dropped; the collection holds cert numbers both
    ways, as they were typed.
    """
    return re.sub(r"[\s-]", "", cert)


#: The fifty states and the District of Columbia: where a National's bank
#: can be, as PMG names it at the end of a bank's description. A fact, not
#: a catalog's. A territory ("Oklahoma Territory") is not in it, so a
#: territorial National is left unsplit rather than guessed at.
US_STATES: frozenset[str] = frozenset(
    {
        "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
        "Connecticut", "Delaware", "Florida", "Georgia", "Hawaii", "Idaho",
        "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana",
        "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota",
        "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
        "New Hampshire", "New Jersey", "New Mexico", "New York",
        "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon",
        "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota",
        "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
        "West Virginia", "Wisconsin", "Wyoming", "District of Columbia",
    }
)  # fmt: skip

#: The words that end a bank's name in PMG's description: "The First NB",
#: "The National City Bank".
_BANK_WORDS = frozenset({"NB", "Bank"})

#: What the rest of a National's description says, after ", $": a Series
#: 1929 note's type ("$10 1929 Ty. 1 Small Size"), or a large note's
#: "National Bank Notes".
_NATIONAL = re.compile(r"\b1929 Ty\. [12]\b|\bNational Bank Notes?\b")


def _state_at_end(words: list[str]) -> int | None:
    """Where the trailing state begins in `words`; None if they end in none.

    The longest name wins: "... Charleston West Virginia" is in West
    Virginia, and "New York New York" is the city in the state.
    """
    for size in (3, 2, 1):
        if len(words) >= size and " ".join(words[-size:]) in US_STATES:
            return len(words) - size
    return None


def national_bank(title: str) -> tuple[str, str] | None:
    """A National's description as its bank and town, or None.

    `("The First NB", "Adairville, Kentucky")`.

    PMG's "Note Description" for a National names the bank, its town and its
    state before the first ", $": "The First NB Adairville Kentucky, $10 1929
    Ty. 1 Small Size". The bank runs through the first "NB" or "Bank"; the
    state is the trailing state name; the town is what lies between, and is
    given as the owner writes it, "Town, State".

    None when the description is not a National's, when no bank word comes
    before the state, when it ends in no state, or when no town is left:
    a description read wrong would put a wrong bank on the note, so no
    split is better than a guess.
    """
    head, dollar, rest = title.partition(", $")
    if not dollar or not _NATIONAL.search(rest):
        return None
    words = head.split()
    state_at = _state_at_end(words)
    if state_at is None:
        return None
    bank_end = next(
        (i for i, word in enumerate(words[:state_at]) if word in _BANK_WORDS), None
    )
    if bank_end is None:
        return None
    town = words[bank_end + 1 : state_at]
    if not town:
        return None
    bank = " ".join(words[: bank_end + 1])
    return bank, f"{' '.join(town)}, {' '.join(words[state_at:])}"
