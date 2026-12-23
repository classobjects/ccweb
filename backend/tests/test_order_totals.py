# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Order totals: shipping, and sales tax on what the shop sells in its own state."""

from __future__ import annotations

from decimal import Decimal

from app import offering_writes
from app.config import Settings
from app.models import (
    Listing,
    ListingFormat,
    SalesLotItem,
    SalesVenue,
    SalesVenueKind,
    utcnow,
)
from app.order_totals import Totals, TotalsLine, compute, line_taxable
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import code_id
from tests.conftest import build_item, build_listing, build_lot


def _config(**overrides: object) -> Settings:
    """Shop settings for the arithmetic, the environment and .env ignored."""
    values: dict[str, object] = {
        "shop_shipping_flat": Decimal("5.00"),
        "shop_tax_state": "CT",
        "shop_tax_rate": Decimal("0.0635"),
        "shop_tax_shipping": True,
        "shop_tax_exempt_kinds": [],
    }
    values.update(overrides)
    return Settings(_env_file=None, jwt_secret="k" * 32, **values)  # type: ignore[arg-type]


def _line(amount: str, *, taxable: bool = True) -> TotalsLine:
    return TotalsLine(amount=Decimal(amount), taxable=taxable)


def test_no_lines_costs_nothing() -> None:
    zero = Decimal(0)
    assert compute([], "CT", config=_config()) == Totals(zero, zero, zero, zero)


def test_flat_shipping_whatever_the_value_without_insurance() -> None:
    totals = compute([_line("500.00")], "NY", config=_config())
    assert totals.shipping == Decimal("5.00")
    assert totals.insurance == Decimal("0.00")
    assert totals.tax == Decimal("0.00")
    assert totals.total == Decimal("505.00")


def test_insurance_is_part_of_the_shipping() -> None:
    config = _config(shop_usps_insurance=True)
    lines = [_line("300.00"), _line("200.00")]
    totals = compute(lines, "NY", config=config)
    assert totals.insurance == Decimal("7.55")  # USPS, for 500.00 in all
    assert totals.shipping == Decimal("12.55")
    assert totals.total == Decimal("512.55")


def test_insurance_is_taxed_as_the_shipping_it_is_part_of() -> None:
    config = _config(shop_usps_insurance=True)
    totals = compute([_line("500.00")], "CT", config=config)
    assert totals.tax == Decimal("32.55")  # 512.55 x 0.0635 = 32.5469


def test_in_state_taxes_items_and_shipping() -> None:
    totals = compute([_line("100.00")], "CT", config=_config())
    assert totals.tax == Decimal("6.67")  # 105.00 x 0.0635 = 6.6675
    assert totals.total == Decimal("111.67")


def test_state_is_compared_ignoring_case() -> None:
    totals = compute([_line("100.00")], "ct", config=_config())
    assert totals.tax == Decimal("6.67")


def test_shipping_taxed_in_proportion() -> None:
    lines = [_line("60.00"), _line("40.00", taxable=False)]
    totals = compute(lines, "CT", config=_config())
    assert totals.tax == Decimal("4.00")  # (60 + 5 x 0.6) x 0.0635 = 4.0005
    assert totals.subtotal == Decimal("100.00")
    assert totals.total == Decimal("109.00")


def test_all_exempt_pays_no_tax() -> None:
    totals = compute([_line("100.00", taxable=False)], "CT", config=_config())
    assert totals.tax == Decimal("0.00")


def test_shipping_untaxed_when_the_setting_is_off() -> None:
    totals = compute([_line("100.00")], "CT", config=_config(shop_tax_shipping=False))
    assert totals.tax == Decimal("6.35")


def test_no_tax_state_means_no_tax() -> None:
    config = _config(shop_tax_state=None)
    assert compute([_line("100.00")], "CT", config=config).tax == Decimal("0.00")


def test_no_ship_to_state_means_no_tax() -> None:
    assert compute([_line("100.00")], None, config=_config()).tax == Decimal("0.00")


def test_half_up_rounding() -> None:
    config = _config(
        shop_tax_rate=Decimal("0.05"),
        shop_shipping_flat=Decimal("0"),
    )
    assert compute([_line("0.10")], "CT", config=config).tax == Decimal("0.01")


def _venue(db: Session) -> SalesVenue:
    existing = db.scalars(
        select(SalesVenue).where(SalesVenue.code == "totals-test")
    ).first()
    if existing is not None:
        return existing
    venue = SalesVenue(
        code="totals-test",
        name="Totals test",
        sales_venue_kind_id=code_id(db, SalesVenueKind, "marketplace"),
    )
    db.add(venue)
    db.flush()
    return venue


def _lot_listing(db: Session, kinds: list[str]) -> Listing:
    items = [build_item(db, kind=kind) for kind in kinds]
    lot = build_lot(db, items)
    return offering_writes.offer(
        db,
        lot=lot,
        venue=_venue(db),
        listing_format=ListingFormat.fixed_price,
        price=Decimal("100.00"),
        title="",
        description="",
        external_id=None,
        quantity=1,
    )


def test_line_taxable_for_an_item_and_a_lot(db: Session) -> None:
    config = _config(shop_tax_exempt_kinds=["bullion"])
    assert line_taxable(db, build_listing(db, kind="coin"), config=config) is True
    assert line_taxable(db, build_listing(db, kind="bullion"), config=config) is False
    assert (
        line_taxable(db, _lot_listing(db, ["bullion", "bullion"]), config=config)
        is False
    )
    assert (
        line_taxable(db, _lot_listing(db, ["bullion", "coin"]), config=config) is True
    )


def test_a_released_member_does_not_count_toward_a_lot(db: Session) -> None:
    config = _config(shop_tax_exempt_kinds=["bullion"])
    listing = _lot_listing(db, ["bullion", "coin"])
    coin_row = next(
        row
        for row in db.query(SalesLotItem)
        .filter(SalesLotItem.sales_lot_id == listing.sales_lot_id)
        .all()
        if row.item.item_kind.code == "coin"
    )
    coin_row.released_at = utcnow()
    db.flush()
    assert line_taxable(db, listing, config=config) is False
