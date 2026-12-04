# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PMG's invoice export: its line items, and what their descriptions say.

The export is the CSV behind "Download Submission Detail" on the
submission's tracking page. Its header is

    Invoice #,Status,Received,Shipped,Line Item,,Note Description,Grade,
    Comments,Serial #

The unnamed sixth column is the cert number, `INVOICE-LINE`.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

SITE = "https://www.pmgnotes.com"

#: The export's header, the unnamed cert column included.
HEADER = (
    "Invoice #",
    "Status",
    "Received",
    "Shipped",
    "Line Item",
    "",
    "Note Description",
    "Grade",
    "Comments",
    "Serial #",
)


def tracking_url(invoice: str) -> str:
    """The submission's page in the signed-in account."""
    return f"{SITE}/account/my-submissions/tracking/{invoice}/"


def export_url(invoice: str) -> str:
    """Where "Download Submission Detail" fetches the CSV from."""
    return f"{SITE}/account/my-submissions/download/invoice/{invoice}/"


@dataclass(frozen=True)
class LineItem:
    """One note of the submission, as the export gives it."""

    invoice: str
    line: str
    cert: str
    description: str
    grade: str
    comments: str
    serial: str

    @property
    def grade_number(self) -> int | None:
        """The numeric grade; None for a note PMG did not grade."""
        first = self.grade.split()[:1]
        return int(first[0]) if first and first[0].isdigit() else None

    @property
    def epq(self) -> bool:
        """Whether PMG gave the note its Exceptional Paper Quality mark."""
        return "EPQ" in self.grade.split()

    @property
    def cert_path(self) -> str:
        """The cert page's path; PMG writes NotListed for an ungraded note."""
        number = self.grade_number
        return (
            f"/certlookup/{self.cert}/{number if number is not None else 'NotListed'}/"
        )

    @property
    def cert_url(self) -> str:
        """The cert page, where the images and the pedigree are."""
        return SITE + self.cert_path


def read_invoice_csv(path: Path) -> list[LineItem]:
    """The line items of an export, refusing a file of another shape.

    The cert number must be the invoice and line it sits beside
    (`2609646-001`). It becomes a path the browser console script fetches
    with the owner's PMG sign-in, so nothing else may reach it.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows or tuple(cell.strip() for cell in rows[0]) != HEADER:
        raise ValueError(f"{path} is not PMG's submission export (header differs)")
    items = []
    for number, row in enumerate(rows[1:], 2):
        if not any(row):
            continue
        invoice, _st, _rc, _sh, line, cert, desc, grade, comments, serial = row
        invoice, line, cert = invoice.strip(), line.strip(), cert.strip()
        if not (
            re.fullmatch(r"\d+", invoice)
            and re.fullmatch(r"\d{3}", line)
            and cert == f"{invoice}-{line}"
        ):
            raise ValueError(
                f"{path} row {number}: cert {cert!r} is not invoice-line "
                f"({invoice!r}-{line!r})"
            )
        items.append(
            LineItem(
                invoice=invoice,
                line=line,
                cert=cert,
                description=desc.strip(),
                grade=grade.strip(),
                comments=comments.strip(),
                serial=serial.strip(),
            )
        )
    if len({item.invoice for item in items}) != 1:
        raise ValueError(f"{path} holds no line items, or several invoices")
    return items


#: A catalog number as PMG writes it in a description: Friedberg `1912-D`,
#: `710`, `1613sub18` (PMG's sub-variety), `1613W` (wide), `1801-1`, or an
#: obsolete-note code such as `OBSNCCR125`.
_CATALOG = re.compile(r"^(\d{2,4}(?:-[A-Z0-9]+|sub\d+|[A-Z])?|OBS[A-Z]+\d+)$")


def _is_year(token: str) -> bool:
    """A bare four-digit number that reads as a series year."""
    return token.isdigit() and 1860 <= int(token) <= 2030


def catalog_and_series(description: str) -> tuple[str, str]:
    """The catalog number and the series after it, or empty strings.

    PMG's descriptions put the catalog number just before the series:
    "Federal Reserve Note Cleveland 1912-D 1981A $1 ...".
    """
    tokens = description.split()
    for at, token in enumerate(tokens):
        if _CATALOG.match(token) and not _is_year(token):
            following = tokens[at + 1] if at + 1 < len(tokens) else ""
            return token, following
    return "", ""


def denomination(description: str) -> str:
    """The first dollar amount in the description, such as `$20`."""
    found = re.search(r"\$\d+", description)
    return found.group(0) if found else ""


_TYPES = (
    (("federal reserve note", "frn "), "Federal Reserve Note"),
    (("frbn",), "Federal Reserve Bank Note"),
    (("legal tender",), "Legal Tender"),
    (("silver certificate",), "Silver Certificate"),
    (("gold certificate",), "Gold Certificate"),
    (("ty. 1", "ty. 2"), "National Bank Note"),
)


def note_type(description: str) -> str:
    """The kind of note, from how PMG's description begins."""
    lowered = description.lower()
    for starts, name in _TYPES:
        if lowered.startswith(starts):
            return name
    if "date back" in lowered or "plain back" in lowered:
        return "National Bank Note"
    if re.search(r"\bOBS[A-Z]+\d+\b", description):
        return "Obsolete / State"
    return ""
