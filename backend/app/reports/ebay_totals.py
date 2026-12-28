# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What eBay charged for each order against what its items cost here.

An item entered twice, left out or mispriced shows as an order whose items do
not add up to eBay's own total. The totals are in the purchase-history
workbooks (`app.ebay_orders`), which are uploaded for the comparison and not
kept, so this is not one of the registered reports, which read only the
database; it answers in their shape. Nothing is written.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..ebay_orders import Line, ebay_vendor_ids
from ..models import PurchaseOrder
from .base import Column, Report, ReportResult
from .tables import ITEM as _I
from .tables import LIVE as _LIVE

__all__ = ["EBAY_TOTALS", "EbayTotalsParams", "compare_totals"]

#: A difference up to this is not listed: tax is rounded on every item, and a
#: divided cost to the cent.
_TOLERANCE = Decimal("1.00")


class EbayTotalsParams(BaseModel):
    """No parameters: the uploaded files say which orders."""


def compare_totals(db: Session, lines: Sequence[Line]) -> ReportResult:
    """The orders whose items here differ from eBay's total, largest first."""
    charged = {
        line.order_number: line.order_total
        for line in lines
        if line.order_total is not None
    }
    stmt = (
        select(
            PurchaseOrder.id,
            PurchaseOrder.order_number,
            PurchaseOrder.ordered_on,
            func.count(_I.c.id).label("items"),
            func.coalesce(func.sum(_I.c.piece_count), 0).label("pieces"),
            func.coalesce(func.sum(_I.c.total_cost), Decimal(0)).label("recorded"),
        )
        .outerjoin(_I, and_(_I.c.purchase_order_id == PurchaseOrder.id, _LIVE))
        .where(
            PurchaseOrder.vendor_id.in_(ebay_vendor_ids(db)),
            PurchaseOrder.order_number.in_(charged),
        )
        .group_by(
            PurchaseOrder.id, PurchaseOrder.order_number, PurchaseOrder.ordered_on
        )
    )
    found = db.execute(stmt).mappings().all()
    differing = [
        (row["recorded"] - charged[row["order_number"]], row)
        for row in found
        if abs(row["recorded"] - charged[row["order_number"]]) > _TOLERANCE
    ]
    differing.sort(key=lambda pair: (-abs(pair[0]), pair[1]["id"]))
    unread = len({line.order_number for line in lines}) - len(charged)
    notes = [
        f"{len(found)} of the {len(charged)} orders in these files are in ccweb; "
        f"{len(differing)} differ by more than $1.00.",
        "eBay shows 0.00 for an order it canceled or refunded in full.",
    ]
    if unread:
        notes.append(f"{unread} orders with no total in US dollars were not compared.")
    return ReportResult(
        columns=[
            Column("order_number", "Order number", "text"),
            Column("ordered", "Ordered", "date"),
            Column("items", "Items", "count"),
            Column("pieces", "Pieces", "count"),
            Column("recorded", "Cost in ccweb", "money"),
            Column("charged", "eBay charged", "money"),
            Column("difference", "Difference", "money"),
        ],
        rows=[
            {
                "order_number": row["order_number"],
                "ordered": row["ordered_on"],
                "items": row["items"],
                "pieces": row["pieces"],
                "recorded": row["recorded"],
                "charged": charged[row["order_number"]],
                "difference": difference,
            }
            for difference, row in differing
        ],
        drills=[f"/receiving?order={row['id']}" for _difference, row in differing],
        notes=notes,
    )


def _needs_files(_db: Session, _params: EbayTotalsParams) -> ReportResult:
    """Never run from the catalog: the comparison needs the uploaded lines."""
    raise NotImplementedError("compare_totals takes the uploaded files' lines")


#: How the comparison is named in its answer; not registered (see above).
EBAY_TOTALS = Report(
    id="ebay_totals",
    group="Data quality",
    title="Order totals against eBay",
    purpose="Orders whose items do not add up to what eBay charged.",
    params=EbayTotalsParams,
    run=_needs_files,
)
