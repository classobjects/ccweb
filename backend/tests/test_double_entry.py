# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""One purchase entered twice: the entry warning, the report and eBay's totals."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO

import pytest
from app.models import InventoryItem, PurchaseOrder
from app.reports.data_quality import DQ_POSSIBLE_ERRORS, DqPossibleErrorsParams
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, build_purchase_order

_HEADER = (
    "OrderNumber",
    "OrderDate",
    "ItemID",
    "Seller",
    "ItemName",
    "ItemPrice",
    "OrderTotal",
)


def _tube(db: Session, order: PurchaseOrder, **kw: object) -> InventoryItem:
    fields = {"piece_count": 20, "sellers_item_id": "287335120458", **kw}
    return build_bare_item(db, purchase_order_id=order.id, **fields)


def _same(
    client: TestClient, headers: dict[str, str], item: InventoryItem, listing: str
) -> dict[str, object]:
    res = client.get(
        f"/api/inventory/{item.id}/same-listing",
        params={"sellers_item_id": listing},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    found = res.json()
    assert isinstance(found, dict)
    return found


def test_an_entry_is_told_what_its_listing_already_has(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="ebay.com")
    again = PurchaseOrder(vendor_id=order.vendor_id)
    db.add(again)
    db.commit()
    elsewhere = _tube(db, again)
    here = _tube(db, order)
    _tube(db, build_purchase_order(db, vendor_name="Another vendor"))
    entered = _tube(db, order, sellers_item_id=None)

    found = _same(client, admin_headers, entered, " 287335120458 ")
    # This purchase's first, though the other was recorded before it.
    assert found == {
        "total": 2,
        "items": [
            {"item_code": here.item_code, "piece_count": 20, "same_purchase": True},
            {
                "item_code": elsewhere.item_code,
                "piece_count": 20,
                "same_purchase": False,
            },
        ],
    }
    assert _same(client, admin_headers, entered, "999")["total"] == 0
    assert _same(client, admin_headers, entered, " ")["total"] == 0


def test_only_the_first_few_are_named(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="ebay.com")
    lot = _tube(db, order)
    # A piece taken out of the item asked about is not another purchase.
    _tube(db, order, parent_item_id=lot.id)
    for _ in range(5):
        _tube(db, order)
    found = _same(client, admin_headers, lot, "287335120458")
    items = found["items"]
    assert isinstance(items, list)
    assert (found["total"], len(items)) == (5, 3)


def test_the_warning_is_for_the_console_only(client: TestClient, db: Session) -> None:
    item = build_bare_item(db)
    res = client.get(f"/api/inventory/{item.id}/same-listing?sellers_item_id=1")
    assert res.status_code == 401


def test_the_report_lists_each_suspected_item(db: Session) -> None:
    order = build_purchase_order(db, vendor_name="ebay.com", order_number="20-1-2")
    pair = [_tube(db, order), _tube(db, order)]
    counted = build_bare_item(db, rating="UNC", source_title="5x Copper Rounds")
    build_bare_item(db)
    result = DQ_POSSIBLE_ERRORS.run(db, DqPossibleErrorsParams())
    assert [row["item"] for row in result.rows] == [
        *sorted(item.item_code for item in pair),
        counted.item_code,
    ]
    assert result.rows[0]["order_number"] == "20-1-2"
    assert result.rows[2]["text"] == "UNC / 5x Copper Rounds"
    assert result.drills is not None
    assert result.drills[2] == f"/inventory/coins?item_code={counted.item_code}"


def _history(*rows: tuple[object, ...], header: tuple[str, ...] = _HEADER) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (header, *rows):
        sheet.append(list(row))
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def _line(number: str, total: str) -> tuple[object, ...]:
    return (number, "May 16, 2026", "287335120458", "seller", "a tube", "1.00", total)


def test_orders_that_do_not_add_up_to_ebays_total_are_listed(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    twice = build_purchase_order(db, vendor_name="ebay.com", order_number="1-1")
    untaxed = {"tax_rate": Decimal(0), "item_cost": Decimal("40.00")}
    for _ in range(2):
        _tube(db, twice, **untaxed)
    for number in ("2-2", "3-3"):
        order = PurchaseOrder(vendor_id=twice.vendor_id, order_number=number)
        db.add(order)
        db.commit()
        _tube(db, order, **untaxed)
    empty = PurchaseOrder(vendor_id=twice.vendor_id, order_number="4-4")
    db.add(empty)
    db.commit()

    book = _history(
        _line("1-1", "US $40.00"),
        _line("2-2", "US $40.75"),  # within a dollar: rounding
        _line("3-3", "C $99.00"),  # not dollars: not compared
        _line("4-4", "US $1,000.00"),  # nothing left on it here
        _line("5-5", "US $7.00"),  # not in ccweb
    )
    res = client.post(
        "/api/reports/ebay-totals",
        files=[("files", ("2026.xlsx", book))],
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert [
        (r["order_number"], r["items"], r["recorded"], r["charged"], r["difference"])
        for r in body["rows"]
    ] == [
        ("4-4", 0, "0", "1000.00", "-1000.00"),
        ("1-1", 2, "80.00", "40.00", "40.00"),
    ]
    assert body["drills"][1] == f"/receiving?order={twice.id}"
    assert body["notes"][0].startswith("3 of the 4 orders")
    assert body["notes"][-1].startswith("1 orders with no total")


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (b"not a workbook", "is not an Excel workbook"),
        (_history(header=("OrderNumber",)), "no column OrderDate"),
        (_history(("1-1", "soon", "1", "s", "n", "1", "US $1.00")), "row 2"),
    ],
    # Named: a workbook holds its own time, so its bytes differ in every worker.
    ids=["not a workbook", "no such column", "no date"],
)
def test_a_file_that_is_no_purchase_history_is_refused(
    client: TestClient, admin_headers: dict[str, str], raw: bytes, said: str
) -> None:
    res = client.post(
        "/api/reports/ebay-totals",
        files=[("files", ("odd.xlsx", raw))],
        headers=admin_headers,
    )
    assert res.status_code == 422
    assert "odd.xlsx" in res.json()["detail"]
    assert said in res.json()["detail"]


def test_ebays_totals_are_for_the_console_only(client: TestClient) -> None:
    res = client.post("/api/reports/ebay-totals", files=[("files", ("a.xlsx", b"x"))])
    assert res.status_code == 401
