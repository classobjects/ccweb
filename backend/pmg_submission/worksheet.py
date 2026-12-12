# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The submission's worksheet: what the owner adds to PMG's data, one row a note.

A CSV kept beside the submission's other files, never in this repository.
`worksheet` writes it with every note and the context a person needs; the
owner (or Claude, asked to) fills it in; `build` reads it back.

Columns the owner fills:

* `declared`, `variety`, `claimed` -- from PMG's submission form: the
  declared value, whether the Variety box was ticked (PMG charges an
  attribution fee for each ticked note, its "PMG Services" line), and the
  error or variety written beside it.
* `item` -- the collection's item code, only when the serial does not find
  the note (a missing-print error has no serial).
* `seller` -- who sold the note, only when neither ccweb nor the order's
  page names one (a note bought directly, with no order page). It wins over
  both.
* `low`, `high`, `list`, `confidence`, `basis`, `check` -- the suggested
  value and what it rests on. Values are research (recent sales of the same
  catalog number near the same grade) and stay in this file: a price
  guide's numbers are a publisher's arrangement (docs/reference-data.md).

The columns after those are context, ignored on reading.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.pmg_cert import CertPage

from .invoice import LineItem

FILLED = (
    "line",
    "declared",
    "variety",
    "claimed",
    "item",
    "seller",
    "low",
    "high",
    "list",
    "confidence",
    "basis",
    "check",
)
CONTEXT = ("description", "grade", "comments", "pedigree", "cert_title", "serial")


def worksheet_filename(invoice: str) -> str:
    """The worksheet's name beside the export."""
    return f"pmg-{invoice}-worksheet.csv"


@dataclass(frozen=True)
class Row:
    """What the owner recorded for one note."""

    declared: Decimal | None
    variety: bool
    claimed: str
    item: str
    seller: str
    low: Decimal | None
    high: Decimal | None
    list_price: Decimal | None
    confidence: str
    basis: str
    check: str


def _amount(text: str) -> Decimal | None:
    """A dollar figure such as `$1,250` or `249`; None when empty."""
    cleaned = text.replace("$", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"not an amount: {text!r}") from exc


#: A leading character with which a spreadsheet opening the CSV would start a
#: formula. The worksheet is meant to be opened in Excel.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _shown(text: str) -> str:
    """Context text, with an apostrophe before a leading formula character.

    Only the context columns get this: they are written for reading and
    never read back, so nothing needs unwrapping.
    """
    return "'" + text if text.startswith(_FORMULA_START) else text


def write_template(
    path: Path, items: list[LineItem], certs: dict[str, CertPage]
) -> None:
    """A worksheet to fill in, one row per note; refuses to overwrite."""
    if path.exists():
        raise FileExistsError(f"{path} exists; edit it, or move it aside first")
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(FILLED + CONTEXT)
        for item in items:
            page = certs.get(item.cert)
            context = [
                item.description,
                item.grade,
                item.comments,
                page.pedigree if page else "",
                page.title if page else "",
                item.serial,
            ]
            out.writerow(
                [item.line]
                + [""] * (len(FILLED) - 1)
                + [_shown(text) for text in context]
            )


def read_worksheet(path: Path) -> dict[str, Row]:
    """The filled-in rows by line number; rows with no line skipped."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    found = {}
    for row in rows:
        line = (row.get("line") or "").strip()
        if not line:
            continue

        def cell(name: str, source: dict[str, str | None] = row) -> str:
            """One column's text, stripped; empty when absent."""
            return (source.get(name) or "").strip()

        found[line.zfill(3)] = Row(
            declared=_amount(cell("declared")),
            variety=cell("variety").upper() in {"Y", "YES", "X", "TRUE", "1"},
            claimed=cell("claimed"),
            item=cell("item"),
            seller=cell("seller"),
            low=_amount(cell("low")),
            high=_amount(cell("high")),
            list_price=_amount(cell("list")),
            confidence=cell("confidence").upper(),
            basis=cell("basis"),
            check=cell("check"),
        )
    return found
