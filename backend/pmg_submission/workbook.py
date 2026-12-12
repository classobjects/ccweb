# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The results workbook: one row a note, its costs and its suggested value.

Two sheets carry numbers. **Fees** holds the submission's charges as typed
from PMG's paperwork -- the only inputs -- and spreads them: grading over
every note, the attribution fee ("PMG Services") over the notes whose Variety
box was ticked, handling and both shipping legs over every note. **Notes**
takes each note's share by formula, so a corrected fee moves every row.
Blue text is an input or a figure copied from a source; black is a formula.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from app.cell_text import keep_text
from app.pmg_cert import CertPage, NoteSide
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .costs import Purchase
from .invoice import (
    LineItem,
    catalog_and_series,
    denomination,
    note_type,
)
from .worksheet import Row

FONT = "Arial"
MONEY = "$#,##0.00;($#,##0.00);-"


@dataclass(frozen=True)
class Fees:
    """The submission's charges, as PMG's form and the shipping receipt show."""

    grading: Decimal = Decimal("0")
    services: Decimal = Decimal("0")
    handling: Decimal = Decimal("0")
    pmg_shipping: Decimal = Decimal("0")
    inbound_shipping: Decimal = Decimal("0")


#: (key, header, width) in sheet order.
COLUMNS = (
    ("line", "Line", 6),
    ("cert", "PMG cert", 13),
    ("type", "Note type", 16),
    ("desc", "PMG description", 38),
    ("title", "Cert-page title (bank for nationals)", 32),
    ("cat", "Fr. / Cat. #", 11),
    ("series", "Series", 8),
    ("denom", "Denom.", 7),
    ("grade", "Grade", 7),
    ("epq", "EPQ", 5),
    ("comments", "PMG comments", 28),
    ("pedigree", "Pedigree (cert page)", 22),
    ("serial", "Serial # (PMG)", 14),
    ("pop", "PMG pop. this grade", 9),
    ("higher", "PMG pop. higher", 9),
    ("certlink", "Cert page", 10),
    ("obv", "Obverse image", 10),
    ("rev", "Reverse image", 10),
    ("item", "ccweb item", 11),
    ("vendor", "Vendor (link to its site)", 16),
    ("seller", "Seller (link to their page)", 18),
    ("matched", "Matched by", 11),
    ("declared", "Declared value (PMG form)", 11),
    ("paid", "Purchase cost (paid, incl. shipping & tax)", 12),
    ("variety", "Variety attribution", 9),
    ("claimed", "Claimed on PMG form", 24),
    ("grading", "Grading cost (share of fees)", 11),
    ("total", "Total cost", 11),
    ("low", "Low $", 10),
    ("high", "High $", 10),
    ("list", "Suggested list $", 11),
    ("margin", "List less total cost", 11),
    ("conf", "Conf.", 6),
    ("basis", "Basis for value", 44),
    ("check", "Check before listing", 44),
)
_AT = {key: index for index, (key, _h, _w) in enumerate(COLUMNS, 1)}


def col(key: str) -> str:
    """The Notes sheet's column letter for a key."""
    return get_column_letter(_AT[key])


#: Fees sheet rows: (row, label, kind). Inputs first, then formulas.
_FEE_ROWS = (
    (3, "PMG Grading (all notes)", "input"),
    (4, "PMG Services (Variety attribution, ticked notes)", "input"),
    (5, "Handling fee", "input"),
    (6, "PMG shipping fee (return)", "input"),
    (7, "Inbound shipping to PMG", "input"),
    (8, "Notes in the submission", "formula"),
    (9, "Notes with Variety ticked", "formula"),
    (10, "Grading per note", "formula"),
    (11, "Attribution per ticked note", "formula"),
    (12, "Handling and shipping per note", "formula"),
    (13, "Total fees", "formula"),
    (14, "Spread to notes (should equal total)", "formula"),
)

_BLUE = Font(name=FONT, color="0000FF")
_PLAIN = Font(name=FONT)
_BOLD = Font(name=FONT, bold=True)
_GREY = Font(name=FONT, color="808080", italic=True)
_LINK = Font(name=FONT, color="0563C1", underline="single")
_FLAG = PatternFill("solid", fgColor="FFF2CC")
_CONF = {"H": "E2EFDA", "M": "FFF2CC", "L": "FCE4D6"}
_TOP = Alignment(wrap_text=True, vertical="top")


def _fees_sheet(book: Workbook, fees: Fees, last: int) -> None:
    """The charges, and how they are spread over the notes."""
    sheet = book.create_sheet("Fees")
    sheet.column_dimensions["A"].width = 48
    sheet.column_dimensions["B"].width = 14
    sheet.column_dimensions["C"].width = 70
    sheet["A1"] = (
        "Submission fees -- type them from PMG's form and the shipping receipt"
    )
    sheet["A1"].font = Font(name=FONT, bold=True, size=12)
    inputs = (
        fees.grading,
        fees.services,
        fees.handling,
        fees.pmg_shipping,
        fees.inbound_shipping,
    )
    notes = f"Notes!$A$2:$A${last}"
    ticked = f"Notes!${col('variety')}$2:${col('variety')}${last}"
    formulas = {
        8: f"=COUNTA({notes})",
        9: f'=COUNTIF({ticked},"Y")',
        10: "=IF(B8=0,0,B3/B8)",
        11: "=IF(B9=0,0,B4/B9)",
        12: "=IF(B8=0,0,(B5+B6+B7)/B8)",
        13: "=SUM(B3:B7)",
        14: f"=SUM(Notes!${col('grading')}$2:${col('grading')}${last})",
    }
    for row, label, kind in _FEE_ROWS:
        sheet.cell(row=row, column=1, value=label).font = _PLAIN
        cell = sheet.cell(row=row, column=2)
        if kind == "input":
            cell.value = float(inputs[row - 3])
            cell.font = _BLUE
            cell.fill = PatternFill("solid", fgColor="FFFF00")
        else:
            cell.value = formulas[row]
            cell.font = _PLAIN
        cell.number_format = "0" if row in (8, 9) else MONEY
    sheet["C3"] = "The 'PMG Grading' line: the tier fee for every note, after discount."
    sheet["C4"] = "The 'PMG Services' line: an attribution fee per Variety-ticked note."
    sheet["C7"] = "The carrier's charge to send the box to PMG (its receipt)."
    sheet["C14"] = "Each note's 'Grading cost' is its share of rows 10-12."
    for row in (3, 4, 7, 14):
        sheet.cell(row=row, column=3).font = _GREY


def _link(sheet: Worksheet, row: int, key: str, text: str, url: str) -> None:
    """A hyperlink cell, or a grey dash when there is no address.

    The text is typed as text (`keep_text`): a vendor's name is data.
    """
    cell = keep_text(sheet.cell(row=row, column=_AT[key], value=text if url else "-"))
    if url:
        cell.hyperlink, cell.font = url, _LINK
    else:
        cell.font = _GREY


def _named_link(sheet: Worksheet, row: int, key: str, name: str, url: str) -> None:
    """A name linked to its page; the bare name when there is no page."""
    if url:
        _link(sheet, row, key, name, url)
        return
    cell = keep_text(sheet.cell(row=row, column=_AT[key], value=name))
    cell.font, cell.alignment = _PLAIN, _TOP


def _figure(sheet: Worksheet, row: int, key: str, value: Decimal | None) -> None:
    """A money figure copied from a source (blue); nothing when there is none."""
    if value is None:
        return
    cell = sheet.cell(row=row, column=_AT[key], value=float(value))
    cell.font, cell.number_format = _BLUE, MONEY


def _formula(sheet: Worksheet, row: int, key: str, formula: str) -> None:
    """A money formula (black).

    Only this module's own formulas come here, built from column letters and
    row numbers. Text from PMG, the worksheet or the collection never does:
    `_note_row` types every such cell as text (`keep_text`), so a description
    that begins with `=` is shown, never computed.
    """
    cell = sheet.cell(row=row, column=_AT[key], value=formula)
    cell.font, cell.number_format = _PLAIN, MONEY


def _check(item: LineItem, mine: Row | None, page: CertPage | None) -> str:
    """The owner's check, plus a ticked Variety box PMG did not honour.

    A note whose Variety box was ticked pays the attribution fee whether or
    not PMG agrees; with no pedigree on the cert page, PMG did not. Its
    comments may still name part of the claim ("Miscut").
    """
    notes = [mine.check] if mine and mine.check else []
    if mine and mine.variety and page is not None and not page.pedigree:
        claim = f" ({mine.claimed})" if mine.claimed else ""
        remarks = item.comments.replace("Exceptional Paper Quality", "").strip()
        said = f"; its comments say only '{remarks}'" if remarks else ""
        notes.append(
            f"Variety ticked{claim} but PMG gave no pedigree{said}. List it by what "
            "PMG certified, not by the claim."
        )
    return " ".join(notes)


def _note_row(
    sheet: Worksheet,
    row: int,
    item: LineItem,
    page: CertPage | None,
    paid: Purchase | None,
    mine: Row | None,
) -> None:
    """One note's row."""
    catalog, series = catalog_and_series(item.description)
    plain = {
        "line": item.line,
        "cert": item.cert,
        "type": note_type(item.description),
        "desc": item.description,
        "title": page.title if page else "",
        "cat": catalog,
        "series": series,
        "denom": denomination(item.description),
        "grade": item.grade_number if item.grade_number is not None else "Not graded",
        "epq": "Y" if item.epq else "",
        "comments": item.comments,
        "pedigree": page.pedigree if page else "",
        "serial": item.serial,
        "pop": page.population if page else None,
        "higher": page.higher if page else None,
        "item": paid.item_code if paid else "",
        "matched": paid.matched_by if paid else "not found",
        "variety": "Y" if mine and mine.variety else "",
        "claimed": mine.claimed if mine else "",
        "conf": mine.confidence if mine else "",
        "basis": mine.basis if mine else "",
        "check": _check(item, mine, page),
    }
    for key, value in plain.items():
        cell = keep_text(sheet.cell(row=row, column=_AT[key], value=value))
        cell.font, cell.alignment = _PLAIN, _TOP
    if not paid:
        sheet.cell(row=row, column=_AT["matched"]).fill = _FLAG
    elif paid.matched_by == "near serial":
        matched = sheet.cell(row=row, column=_AT["matched"])
        matched.fill = _FLAG
        matched.comment = Comment(
            f"ccweb records serial {paid.serial}; PMG reads {item.serial}. "
            "Check the note and correct the item.",
            "pmg_submission",
        )
    if mine and mine.confidence in _CONF:
        sheet.cell(row=row, column=_AT["conf"]).fill = PatternFill(
            "solid", fgColor=_CONF[mine.confidence]
        )
    if plain["check"]:
        sheet.cell(row=row, column=_AT["check"]).fill = _FLAG
    _link(sheet, row, "certlink", "Cert page", item.cert_url)
    sides: tuple[tuple[str, NoteSide, str], ...] = (
        ("obv", "obverse", "Obverse"),
        ("rev", "reverse", "Reverse"),
    )
    for key, side, text in sides:
        _link(sheet, row, key, text, page.image_url(side) if page else "")
    _named_link(
        sheet,
        row,
        "vendor",
        paid.vendor if paid else "",
        paid.vendor_url if paid else "",
    )
    _named_link(
        sheet,
        row,
        "seller",
        paid.seller if paid else "",
        paid.seller_url if paid else "",
    )

    _figure(sheet, row, "declared", mine.declared if mine else None)
    _figure(sheet, row, "paid", paid.total_cost if paid else None)
    _formula(
        sheet,
        row,
        "grading",
        f'=Fees!$B$10+Fees!$B$12+IF({col("variety")}{row}="Y",Fees!$B$11,0)',
    )
    if paid:
        total = f"={col('paid')}{row}+{col('grading')}{row}"
    elif mine and mine.declared is not None:
        total = f"={col('declared')}{row}+{col('grading')}{row}"
        sheet.cell(row=row, column=_AT["total"]).comment = Comment(
            "No ccweb item matched: the PMG declared value stands in for the "
            "purchase cost.",
            "pmg_submission",
        )
    else:
        total = ""
    if total:
        _formula(sheet, row, "total", total)
    for key, figure in (
        ("low", mine.low if mine else None),
        ("high", mine.high if mine else None),
        ("list", mine.list_price if mine else None),
    ):
        _figure(sheet, row, key, figure)
    if mine and mine.list_price is not None and total:
        _formula(sheet, row, "margin", f"={col('list')}{row}-{col('total')}{row}")


def build(
    out: Path,
    items: list[LineItem],
    certs: dict[str, CertPage],
    purchases: dict[str, Purchase],
    worksheet: dict[str, Row],
    fees: Fees,
) -> None:
    """Write the workbook for one submission."""
    book = Workbook()
    sheet = book.active
    assert sheet is not None  # a new Workbook always has one
    sheet.title = "Notes"
    header = PatternFill("solid", fgColor="1F4E3D")
    for index, (_key, name, width) in enumerate(COLUMNS, 1):
        cell = sheet.cell(row=1, column=index, value=name)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = header
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 42
    rule = Border(bottom=Side(style="thin", color="BFBFBF"))
    for row, item in enumerate(items, 2):
        _note_row(
            sheet,
            row,
            item,
            certs.get(item.cert),
            purchases.get(item.line),
            worksheet.get(item.line),
        )
        for index in range(1, len(COLUMNS) + 1):
            sheet.cell(row=row, column=index).border = rule
    last = len(items) + 1
    totals = last + 1
    sheet.cell(row=totals, column=_AT["matched"], value="Totals").font = _BOLD
    for key in (
        "declared",
        "paid",
        "grading",
        "total",
        "low",
        "high",
        "list",
        "margin",
    ):
        cell = sheet.cell(
            row=totals, column=_AT[key], value=f"=SUM({col(key)}2:{col(key)}{last})"
        )
        cell.font, cell.number_format = _BOLD, MONEY
    sheet.cell(
        row=totals + 2,
        column=1,
        value="Blue: an input or a copied figure. Black: a formula. Values are "
        "estimates for the owner's pricing; fees are on the Fees sheet.",
    ).font = _GREY
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"
    _fees_sheet(book, fees, last)
    book.save(out)
