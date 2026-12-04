# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The cert pages, as the browser console script saves them.

The script (`console.py`) saves one record per note:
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


def read_certs_json(path: Path) -> dict[str, CertPage]:
    """The saved cert pages, by cert number; records without a note skipped."""
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError(f"{path} is not the console script's list of pages")
    pages = {}
    for record in records:
        if isinstance(record, dict):
            page = parse_record(record)
            if page is not None:
                pages[page.cert] = page
    return pages
