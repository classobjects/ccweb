# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The prices a listing may carry beside its own, and the rules they keep.

`listing.price` is what is asked on a fixed-price listing and the starting
bid on an auction. More prices are optional:

- `buy_now_price`, on an auction only: what ends it at once. It must be above
  the starting bid, and the platform must offer Buy It Now
  (`sales_venue.supports_buy_now`).
- `minimum_offer`, on a fixed-price listing only: the lowest offer that will
  be accepted. It must be below the price, which may be set high to invite
  offers, and below the discount price when there is one.
- `discount_price`, on a fixed-price listing in the owner's own store only:
  a sale, from `discount_starts` to `discount_ends`, both whole local days
  and both inclusive. No start is on sale now; no end is until taken off.
  It is above zero and below the price.

The database holds the same rules as checks (`ck_listing_buy_now_price`,
`ck_listing_minimum_offer`, `ck_listing_discount`), except the platform's,
which no row check can see. They are decided here first so that a person is
told which figure is wrong, in words, instead of meeting a constraint
violation.

Which price a buyer pays on a given day is `price_in_effect`, worked out
whenever a listing is read, so no job runs at midnight.
"""

from __future__ import annotations

import enum
from datetime import date
from decimal import Decimal

from .models import Listing, ListingFormat

__all__ = [
    "DiscountState",
    "ListingPricesRefused",
    "discount_state",
    "price_in_effect",
    "refuse_bad_prices",
]


class ListingPricesRefused(ValueError):
    """A listing's prices break a rule; the message says which, in words."""


class DiscountState(enum.StrEnum):
    """Where a listing's discount stands on a given day."""

    #: Its first day is still to come.
    scheduled = "scheduled"
    #: Today is one of its days: the store sells at the discount price.
    on_sale = "on_sale"
    #: Its last day has passed.
    ended = "ended"


def refuse_bad_prices(
    *,
    listing_format: ListingFormat,
    price: Decimal,
    buy_now_price: Decimal | None,
    minimum_offer: Decimal | None,
    venue_name: str,
    supports_buy_now: bool,
    discount_price: Decimal | None,
    discount_starts: date | None,
    discount_ends: date | None,
    own_store: bool,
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
    _refuse_bad_discount(
        auction=auction,
        price=price,
        minimum_offer=minimum_offer,
        venue_name=venue_name,
        discount_price=discount_price,
        discount_starts=discount_starts,
        discount_ends=discount_ends,
        own_store=own_store,
    )


def _refuse_bad_discount(
    *,
    auction: bool,
    price: Decimal,
    minimum_offer: Decimal | None,
    venue_name: str,
    discount_price: Decimal | None,
    discount_starts: date | None,
    discount_ends: date | None,
    own_store: bool,
) -> None:
    """The discount's half of `refuse_bad_prices`, in the same fixed order."""
    if discount_price is None:
        if discount_starts is not None or discount_ends is not None:
            raise ListingPricesRefused("a sale date needs a discount price")
        return
    if auction:
        raise ListingPricesRefused(
            "a discount price belongs only on a fixed-price listing"
        )
    if not own_store:
        raise ListingPricesRefused(
            f"{venue_name} runs its own sales: a discount price belongs only "
            "in the store"
        )
    if discount_price <= 0:
        raise ListingPricesRefused(
            f"the discount price ({discount_price}) must be above 0"
        )
    if discount_price >= price:
        raise ListingPricesRefused(
            f"the discount price ({discount_price}) must be below the price ({price})"
        )
    if (
        discount_starts is not None
        and discount_ends is not None
        and discount_starts > discount_ends
    ):
        raise ListingPricesRefused(
            f"the sale starts ({discount_starts}) after it ends ({discount_ends})"
        )
    if minimum_offer is not None and minimum_offer >= discount_price:
        raise ListingPricesRefused(
            f"the minimum offer ({minimum_offer}) must be below the discount "
            f"price ({discount_price})"
        )


def discount_state(listing: Listing, today: date) -> DiscountState | None:
    """Where `listing`'s discount stands on `today`; None when it has none."""
    if listing.discount_price is None:
        return None
    if listing.discount_starts is not None and today < listing.discount_starts:
        return DiscountState.scheduled
    if listing.discount_ends is not None and today > listing.discount_ends:
        return DiscountState.ended
    return DiscountState.on_sale


def price_in_effect(listing: Listing, today: date) -> Decimal:
    """What `listing` sells for on `today`: the discount on its days, else the price."""
    if (
        discount_state(listing, today) is DiscountState.on_sale
        and listing.discount_price is not None
    ):
        return listing.discount_price
    return listing.price
