# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What each note cost, from the collection's own backup workbook.

The daily backup (`app.backup_run`) exports every table to
`ccwebdb_<stamp>.xlsx` in CCWEB_BACKUP_DIR, one sheet per table. That file is
read here rather than the database, so this runs on any computer the backup
reaches -- including one with no database. It is at most a day old.

A note is matched by its serial number (`currency_detail.serial_number`),
spaces and case ignored. When no serial matches exactly, one under the same
prefix letter whose digits differ from PMG's by a single digit dropped,
added or changed is offered as a *probable* match -- that is how a typing
slip made when the note was entered shows up (E9801342C for PMG's
E98013432C). A note with no serial at all (a missing-print error) is matched
only by the item code the owner names in the worksheet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook as Book


@dataclass(frozen=True)
class Purchase:
    """One inventory item's cost basis, as the collection recorded it."""

    item_code: str
    description: str
    item_cost: Decimal
    shipping_cost: Decimal
    sales_tax: Decimal
    total_cost: Decimal
    vendor: str
    #: The vendor's site, from its host; empty when the vendor has none.
    vendor_url: str
    #: The seller the order records (an eBay or Whatnot user id), and their
    #: page; both empty when the order records none (`sellers` reads it from
    #: the order's page instead).
    seller: str
    seller_url: str
    #: The order's page at the vendor (`purchase_order.source_url`).
    order_url: str
    order_number: str
    ordered_on: str
    #: The serial the collection recorded, which may differ from PMG's.
    serial: str
    #: "serial", "near serial" (one digit apart: check it) or "item code".
    matched_by: str


def newest_backup(folder: Path) -> Path | None:
    """The newest `ccwebdb_*.xlsx` in the backup folder, or None."""
    found = sorted(folder.glob("ccwebdb_*.xlsx"))
    return found[-1] if found else None


def _money(value: object) -> Decimal:
    """A cost cell as a Decimal; empty is zero."""
    return Decimal(str(value)) if value not in (None, "") else Decimal("0")


def _key(serial: str) -> str:
    """A serial for comparison: no spaces, upper case."""
    return re.sub(r"\s+", "", serial).upper()


def _digits(serial: str) -> str:
    """The longest run of digits in a serial."""
    runs = re.findall(r"\d+", serial)
    return max(runs, key=len) if runs else ""


def _one_edit(a: str, b: str) -> bool:
    """Whether `b` is `a` with at most one character dropped, added or changed."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:at] + long_[at + 1 :] == short for at in range(len(long_)))


def _probable(pmg: str, ours: str) -> bool:
    """A serial under PMG's prefix letter whose digits are one slip from PMG's."""
    a, b = _digits(pmg), _digits(ours)
    if min(len(a), len(b)) < 6:
        return False
    same_prefix = pmg[:1].isalpha() and pmg[:1].upper() == ours[:1].upper()
    return same_prefix and _one_edit(a, b)


def _table(book: Book, name: str) -> list[dict[str, Any]]:
    """A sheet of the export as rows keyed by column (computed columns too)."""
    rows = book[name].iter_rows(values_only=True)
    header = [str(cell).removesuffix(" (computed)") for cell in next(rows)]
    return [dict(zip(header, row, strict=False)) for row in rows]


def _web(url: object) -> str:
    """`url` when it is an http(s) address, else empty: a cell links nothing else."""
    text = str(url or "").strip()
    return text if re.match(r"https?://", text, re.IGNORECASE) else ""


def _site(vendor: dict[str, Any]) -> str:
    """A vendor's site, from its host.

    Not its `url`, which can be one seller's page (eBay's is).
    """
    host = str(vendor.get("host") or "").strip()
    return _web(f"https://{host}/" if host else "")


def _wanted(printed: str) -> str:
    """The serial to look for in what PMG printed.

    PMG writes `None~1082817` when the note shows no serial (the number is
    its own) and `B175109 / 23217` for a National's two serials, the
    Treasury's first.
    """
    if printed.startswith("None~"):
        return ""
    return printed.split("/")[0].strip()


def find_purchases(
    export: Path, serials: dict[str, str], item_codes: dict[str, str] | None = None
) -> dict[str, Purchase]:
    """For each line, the item it matches; lines with no single match omitted.

    `serials` maps a line number to the serial PMG printed; `item_codes`
    names the item outright for a line (the worksheet's `item` column),
    which wins over any serial.
    """
    book = load_workbook(export, read_only=True)
    items = {
        row["id"]: row
        for row in _table(book, "inventory_item")
        if not row["deleted_at"]
    }
    by_code = {str(row["item_code"]).upper(): key for key, row in items.items()}
    orders = {row["id"]: row for row in _table(book, "purchase_order")}
    vendors = {row["id"]: row for row in _table(book, "vendor")}
    sellers = (
        {row["id"]: row for row in _table(book, "seller")}
        if "seller" in book.sheetnames
        else {}
    )
    serial_of = {
        row["inventory_item_id"]: str(row["serial_number"])
        for row in _table(book, "currency_detail")
        if row["serial_number"] and row["inventory_item_id"] in items
    }
    found = {}
    for line, printed in serials.items():
        named = (item_codes or {}).get(line, "").strip().upper()
        wanted = _wanted(printed)
        if named:
            matches = [by_code[named]] if named in by_code else []
            how = "item code"
        elif wanted:
            matches = [i for i, s in serial_of.items() if _key(s) == _key(wanted)]
            how = "serial"
            if not matches:
                matches = [i for i, s in serial_of.items() if _probable(wanted, s)]
                how = "near serial"
        else:
            continue
        if len(matches) != 1:
            continue
        item = items[matches[0]]
        order = orders.get(item["purchase_order_id"]) or {}
        ordered_on = order.get("ordered_on")
        vendor = vendors.get(order.get("vendor_id")) or {}
        seller = sellers.get(order.get("seller_id")) or {}
        found[line] = Purchase(
            item_code=str(item["item_code"]),
            description=str(item["description"] or ""),
            item_cost=_money(item["item_cost"]),
            shipping_cost=_money(item["shipping_cost"]),
            sales_tax=_money(item["sales_tax"]),
            total_cost=_money(item["total_cost"]),
            vendor=str(vendor.get("name") or ""),
            vendor_url=_site(vendor),
            seller=str(seller.get("name") or ""),
            seller_url=_web(seller.get("store_url")),
            order_url=_web(order.get("source_url")),
            order_number=str(order.get("order_number") or ""),
            ordered_on=str(ordered_on)[:10] if ordered_on else "",
            serial=serial_of.get(matches[0], ""),
            matched_by=how,
        )
    return found
