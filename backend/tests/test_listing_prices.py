# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The rules a listing's Buy It Now price and minimum offer keep."""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.listing_prices import ListingPricesRefused, refuse_bad_prices
from app.models import ListingFormat

FIXED = ListingFormat.fixed_price
AUCTION = ListingFormat.auction


def check(
    listing_format: ListingFormat,
    price: str,
    *,
    buy_now: str | None = None,
    minimum: str | None = None,
    supports: bool = True,
) -> None:
    """Run the rules on these figures, on a platform named eBay."""
    refuse_bad_prices(
        listing_format=listing_format,
        price=Decimal(price),
        buy_now_price=Decimal(buy_now) if buy_now is not None else None,
        minimum_offer=Decimal(minimum) if minimum is not None else None,
        venue_name="eBay",
        supports_buy_now=supports,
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
