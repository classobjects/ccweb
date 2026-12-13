# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The rules a listing's Buy It Now price, minimum offer and discount keep."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.listing_prices import (
    DiscountState,
    ListingPricesRefused,
    discount_state,
    price_in_effect,
    refuse_bad_prices,
)
from app.models import Listing, ListingFormat
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.builders import ListingFactory

FIXED = ListingFormat.fixed_price
AUCTION = ListingFormat.auction


def check(
    listing_format: ListingFormat,
    price: str,
    *,
    buy_now: str | None = None,
    minimum: str | None = None,
    supports: bool = True,
    discount: str | None = None,
    starts: date | None = None,
    ends: date | None = None,
    own_store: bool = True,
) -> None:
    """Run the rules on these figures, on a platform named eBay."""
    refuse_bad_prices(
        listing_format=listing_format,
        price=Decimal(price),
        buy_now_price=Decimal(buy_now) if buy_now is not None else None,
        minimum_offer=Decimal(minimum) if minimum is not None else None,
        venue_name="eBay",
        supports_buy_now=supports,
        discount_price=Decimal(discount) if discount is not None else None,
        discount_starts=starts,
        discount_ends=ends,
        own_store=own_store,
    )


@pytest.mark.parametrize(
    ("listing_format", "price", "buy_now", "minimum"),
    [
        (FIXED, "100.00", None, None),
        (FIXED, "100.00", None, "80.00"),
        (FIXED, "100.00", None, "0.00"),
        (AUCTION, "10.00", None, None),
        (AUCTION, "10.00", "150.00", None),
        (AUCTION, "0.00", "0.01", None),
    ],
)
def test_allowed_prices_pass(
    listing_format: ListingFormat, price: str, buy_now: str | None, minimum: str | None
) -> None:
    check(listing_format, price, buy_now=buy_now, minimum=minimum)


@pytest.mark.parametrize(
    ("listing_format", "price", "buy_now", "minimum", "supports", "message"),
    [
        (
            FIXED,
            "100.00",
            "150.00",
            None,
            True,
            "Buy It Now belongs only on an auction",
        ),
        (
            AUCTION,
            "10.00",
            "150.00",
            None,
            False,
            "eBay does not offer Buy It Now: tick Supports Buy It Now on its "
            "platform first",
        ),
        (
            AUCTION,
            "10.00",
            "10.00",
            None,
            True,
            "Buy It Now (10.00) must be above the starting bid (10.00)",
        ),
        (
            AUCTION,
            "10.00",
            None,
            "5.00",
            True,
            "a minimum offer belongs only on a fixed-price listing",
        ),
        (
            FIXED,
            "100.00",
            None,
            "100.00",
            True,
            "the minimum offer (100.00) must be below the price (100.00)",
        ),
    ],
)
def test_each_rule_names_what_is_wrong(
    listing_format: ListingFormat,
    price: str,
    buy_now: str | None,
    minimum: str | None,
    supports: bool,
    message: str,
) -> None:
    with pytest.raises(ListingPricesRefused) as refused:
        check(
            listing_format, price, buy_now=buy_now, minimum=minimum, supports=supports
        )
    assert str(refused.value) == message


DEC_1 = date(2026, 12, 1)
DEC_31 = date(2026, 12, 31)


@pytest.mark.parametrize(
    ("discount", "starts", "ends", "minimum"),
    [
        ("80.00", None, None, None),
        ("0.01", None, None, None),
        ("99.99", DEC_1, DEC_31, "50.00"),
        ("80.00", DEC_1, None, None),
        ("80.00", None, DEC_31, None),
        ("80.00", DEC_1, DEC_1, "79.99"),
    ],
)
def test_allowed_discounts_pass(
    discount: str, starts: date | None, ends: date | None, minimum: str | None
) -> None:
    check(FIXED, "100.00", discount=discount, starts=starts, ends=ends, minimum=minimum)


@pytest.mark.parametrize(
    ("listing_format", "discount", "starts", "ends", "minimum", "own_store", "message"),
    [
        (
            AUCTION,
            "5.00",
            None,
            None,
            None,
            True,
            "a discount price belongs only on a fixed-price listing",
        ),
        (
            FIXED,
            "80.00",
            None,
            None,
            None,
            False,
            "eBay runs its own sales: a discount price belongs only in the store",
        ),
        (
            FIXED,
            "0.00",
            None,
            None,
            None,
            True,
            "the discount price (0.00) must be above 0",
        ),
        (
            FIXED,
            "100.00",
            None,
            None,
            None,
            True,
            "the discount price (100.00) must be below the price (100.00)",
        ),
        (FIXED, None, DEC_1, None, None, True, "a sale date needs a discount price"),
        (FIXED, None, None, DEC_31, None, True, "a sale date needs a discount price"),
        (
            FIXED,
            "80.00",
            DEC_31,
            DEC_1,
            None,
            True,
            "the sale starts (2026-12-31) after it ends (2026-12-01)",
        ),
        (
            FIXED,
            "80.00",
            None,
            None,
            "80.00",
            True,
            "the minimum offer (80.00) must be below the discount price (80.00)",
        ),
    ],
)
def test_each_discount_rule_names_what_is_wrong(
    listing_format: ListingFormat,
    discount: str | None,
    starts: date | None,
    ends: date | None,
    minimum: str | None,
    own_store: bool,
    message: str,
) -> None:
    price = "10.00" if listing_format is AUCTION else "100.00"
    with pytest.raises(ListingPricesRefused) as refused:
        check(
            listing_format,
            price,
            discount=discount,
            starts=starts,
            ends=ends,
            minimum=minimum,
            own_store=own_store,
        )
    assert str(refused.value) == message


def _listing(
    starts: date | None, ends: date | None, discount: str | None = "80.00"
) -> Listing:
    """A listing, never saved, priced at 100.00 with this discount."""
    return Listing(
        price=Decimal("100.00"),
        discount_price=Decimal(discount) if discount is not None else None,
        discount_starts=starts,
        discount_ends=ends,
    )


@pytest.mark.parametrize(
    ("starts", "ends", "today", "state", "charged"),
    [
        (DEC_1, DEC_31, date(2026, 11, 30), DiscountState.scheduled, "100.00"),
        (DEC_1, DEC_31, DEC_1, DiscountState.on_sale, "80.00"),
        (DEC_1, DEC_31, DEC_31, DiscountState.on_sale, "80.00"),
        (DEC_1, DEC_31, date(2027, 1, 1), DiscountState.ended, "100.00"),
        (None, DEC_31, date(2020, 1, 1), DiscountState.on_sale, "80.00"),
        (None, DEC_31, date(2027, 1, 1), DiscountState.ended, "100.00"),
        (DEC_1, None, date(2030, 1, 1), DiscountState.on_sale, "80.00"),
        (DEC_1, None, date(2026, 11, 30), DiscountState.scheduled, "100.00"),
        (None, None, date(2026, 12, 13), DiscountState.on_sale, "80.00"),
    ],
)
def test_the_discount_runs_on_its_days_both_inclusive(
    starts: date | None,
    ends: date | None,
    today: date,
    state: DiscountState,
    charged: str,
) -> None:
    listing = _listing(starts, ends)
    assert discount_state(listing, today) is state
    assert price_in_effect(listing, today) == Decimal(charged)


def test_no_discount_has_no_state_and_sells_at_the_price() -> None:
    listing = _listing(None, None, discount=None)
    assert discount_state(listing, DEC_1) is None
    assert price_in_effect(listing, DEC_1) == Decimal("100.00")


def test_the_database_refuses_a_discount_at_the_price(
    db: Session, make_listing: ListingFactory
) -> None:
    listing = make_listing(price=Decimal("100.00"))
    listing.discount_price = Decimal("100.00")
    with pytest.raises(IntegrityError, match="ck_listing_discount"):
        db.flush()
    db.rollback()


def test_the_database_refuses_a_sale_date_without_a_discount(
    db: Session, make_listing: ListingFactory
) -> None:
    listing = make_listing()
    listing.discount_ends = DEC_31
    with pytest.raises(IntegrityError, match="ck_listing_discount"):
        db.flush()
    db.rollback()


def test_the_database_keeps_a_running_discount(
    db: Session, make_listing: ListingFactory
) -> None:
    listing = make_listing(
        price=Decimal("100.00"),
        discount_price=Decimal("80.00"),
        discount_starts=DEC_1,
        discount_ends=DEC_31,
    )
    db.expire(listing)
    assert (listing.discount_price, listing.discount_starts, listing.discount_ends) == (
        Decimal("80.00"),
        DEC_1,
        DEC_31,
    )
