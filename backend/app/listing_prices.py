# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The prices a listing may carry beside its own, and the rules they keep.

`listing.price` is what is asked on a fixed-price listing and the starting
bid on an auction. Two more prices are optional:

- `buy_now_price`, on an auction only: what ends it at once. It must be above
  the starting bid, and the platform must offer Buy It Now
  (`sales_venue.supports_buy_now`).
- `minimum_offer`, on a fixed-price listing only: the lowest offer that will
  be accepted. It must be below the price, which may be set high to invite
  offers.

The database holds the same rules as checks (`ck_listing_buy_now_price`,
`ck_listing_minimum_offer`), except the platform's, which no row check can
see. They are decided here first so that a person is told which figure is
wrong, in words, instead of meeting a constraint violation.
"""

from __future__ import annotations

from decimal import Decimal

from .models import ListingFormat

__all__ = ["ListingPricesRefused", "refuse_bad_prices"]


class ListingPricesRefused(ValueError):
    """A listing's prices break a rule; the message says which, in words."""


def refuse_bad_prices(
    *,
    listing_format: ListingFormat,
    price: Decimal,
    buy_now_price: Decimal | None,
    minimum_offer: Decimal | None,
    venue_name: str,
    supports_buy_now: bool,
) -> None:
    """Raise `ListingPricesRefused` if these prices cannot go on one listing.

    Checked in a fixed order, so the first rule broken is the one named.
    """
    auction = listing_format is ListingFormat.auction
    if buy_now_price is not None:
        if not auction:
            raise ListingPricesRefused("Buy It Now belongs only on an auction")
        if not supports_buy_now:
            raise ListingPricesRefused(
                f"{venue_name} does not offer Buy It Now: tick Supports Buy It "
                "Now on its platform first"
            )
        if buy_now_price <= price:
            raise ListingPricesRefused(
                f"Buy It Now ({buy_now_price}) must be above the starting bid ({price})"
            )
    if minimum_offer is not None:
        if auction:
            raise ListingPricesRefused(
                "a minimum offer belongs only on a fixed-price listing"
            )
        if minimum_offer >= price:
            raise ListingPricesRefused(
                f"the minimum offer ({minimum_offer}) must be below the price ({price})"
            )
