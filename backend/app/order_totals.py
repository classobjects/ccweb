# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What an order costs: items, shipping and sales tax.

Shipping is one charge per order: `SHOP_SHIPPING_FLAT` and, when
`SHOP_USPS_INSURANCE`, the USPS fee to cover what the items cost
(`app.usps_fees`). The insurance is part of the shipping in every figure, and
is also named on its own so a buyer can be shown it. Tax is charged only on an
order shipped to `SHOP_TAX_STATE`, on the taxable items and, when
`SHOP_TAX_SHIPPING`, on the share of the shipping the taxable items bear. It is
rounded half-up to the cent **once**, on the whole taxable sum, so adding a
line never changes the tax on the others by a rounding of its own.

USPS covers no parcel for more than `usps_fees.MOST_COVERED`, so with insurance
on the shop takes no larger order online (`too_large_to_cover`). An order a
manager enters is not refused.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clock import local_today
from .config import Settings, settings
from .models import Listing, SalesLotItem
from .usps_fees import MOST_COVERED, coverage_fee

__all__ = ["Totals", "TotalsLine", "compute", "line_taxable", "too_large_to_cover"]

_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")


@dataclass(frozen=True)
class TotalsLine:
    """One thing bought: what it costs, and whether tax applies to it."""

    amount: Decimal
    taxable: bool


@dataclass(frozen=True)
class Totals:
    """What an order costs, each part to the cent.

    `insurance` is how much of `shipping` is insurance, never added to it.
    """

    subtotal: Decimal
    shipping: Decimal
    tax: Decimal
    total: Decimal
    insurance: Decimal = _ZERO


def _cents(value: Decimal) -> Decimal:
    """`value` to the cent, halves up."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def compute(
    lines: Sequence[TotalsLine],
    ship_to_state: str | None,
    *,
    config: Settings = settings,
) -> Totals:
    """The subtotal, shipping, tax and total of `lines` shipped to `ship_to_state`."""
    if not lines:
        return Totals(_ZERO, _ZERO, _ZERO, _ZERO)
    subtotal = sum((line.amount for line in lines), Decimal(0))
    insurance = (
        coverage_fee(subtotal, local_today()) if config.shop_usps_insurance else _ZERO
    )
    shipping = config.shop_shipping_flat + insurance
    taxable = sum((line.amount for line in lines if line.taxable), Decimal(0))
    tax = _ZERO
    in_state = (
        config.shop_tax_state is not None
        and ship_to_state is not None
        and ship_to_state.strip().upper() == config.shop_tax_state
    )
    if in_state and subtotal > 0:
        base = taxable
        if config.shop_tax_shipping:
            # Shipping is taxed as the items it carries are: by their share.
            base += shipping * taxable / subtotal
        tax = _cents(base * config.shop_tax_rate)
    subtotal, shipping = _cents(subtotal), _cents(shipping)
    return Totals(subtotal, shipping, tax, subtotal + shipping + tax, insurance)


def too_large_to_cover(subtotal: Decimal, *, config: Settings = settings) -> str | None:
    """Why the shop takes no order of this size online, or None when it does."""
    if not config.shop_usps_insurance or subtotal <= MOST_COVERED:
        return None
    return (
        f"An order over ${MOST_COVERED:,.0f} cannot be insured by mail. "
        "Message us to arrange it."
    )


def line_taxable(db: Session, listing: Listing, *, config: Settings = settings) -> bool:
    """Whether tax applies to `listing`: not when its item's kind is exempt.

    A lot is exempt only when every member it holds is -- one taxable coin makes
    the group taxable, the buyer paying one price for it.
    """
    exempt = set(config.shop_tax_exempt_kinds)
    if not exempt:
        return True
    if listing.inventory_item is not None:
        return listing.inventory_item.item_kind.code not in exempt
    codes = {
        row.item.item_kind.code
        for row in db.scalars(
            select(SalesLotItem).where(
                SalesLotItem.sales_lot_id == listing.sales_lot_id,
                SalesLotItem.released_at.is_(None),
            )
        )
    }
    return not codes <= exempt or not codes
