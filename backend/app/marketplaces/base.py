# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What every marketplace client offers, and the errors and records it uses.

A provider module (`etsy`, `ebay`) implements `MarketplaceClient`. Its errors
are `MarketplaceError`s whose text is safe to show the owner and to store in
`last_error` or `sync_error`: no token, secret or Authorization header is ever
part of it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol

__all__ = [
    "ItemFacts",
    "ListingPayload",
    "MarketplaceClient",
    "MarketplaceError",
    "RateLimited",
    "Refused",
    "RemoteListing",
    "RemoteOrder",
    "ShopChoices",
    "SignedOut",
    "Unreachable",
]


class MarketplaceError(Exception):
    """A marketplace call failed or was refused; the text holds no secret.

    `status` is the HTTP status of a refused call (None when no answer came
    or the call was refused before sending). `draft_id` names an unpublished
    listing a failed create left on the marketplace, when removing it failed
    too; it is safe to show.
    """

    def __init__(
        self, message: str, *, status: int | None = None, draft_id: str | None = None
    ) -> None:
        """Keep the safe message, the HTTP status and any draft left behind."""
        super().__init__(message)
        self.status = status
        self.draft_id = draft_id


class SignedOut(MarketplaceError):
    """The marketplace no longer accepts the stored authorization."""


class Unreachable(MarketplaceError):
    """No answer came from the marketplace: the call may be tried again."""


class Refused(MarketplaceError):
    """The marketplace will not take the listing as it stands.

    Raised for the listing's own content, checked before sending (title,
    year, photographs), and for a 4xx answer to a listing call itself. Not
    for anything on ccweb's side or the sign-in: missing keys, sealed
    tokens, a refused token renewal, 401/403, 5xx or no answer at all are
    plain `MarketplaceError`s, worth trying again.
    """


class RateLimited(MarketplaceError):
    """The marketplace asked ccweb to wait `retry_after` seconds."""

    def __init__(self, message: str, *, retry_after: float) -> None:
        """Keep how long the marketplace asked to wait, in seconds."""
        super().__init__(message, status=429)
        self.retry_after = retry_after


@dataclass(frozen=True)
class ItemFacts:
    """What the item is, for a marketplace that asks for it field by field."""

    year: int | None = None
    #: The Sheldon number, or a note's; None for a grade with no number.
    grade_number: int | None = None
    grade_plus: bool = False
    #: What stands before the number: MS, PR, AU, ...
    grade_prefix: str = ""
    #: The grading service's code, for an item in its holder; None ungraded.
    grader: str | None = None
    cert_number: str | None = None
    country: str | None = None
    denomination: str | None = None
    mint: str | None = None
    metal: str | None = None
    fineness: str | None = None
    strike: str | None = None
    #: A lot whose pieces are graded differently: nothing is said of grading.
    mixed_grading: bool = False


@dataclass(frozen=True)
class ListingPayload:
    """What ccweb sends to create a listing.

    `description` is plain text (`app.marketplaces.text.plain_text` makes it
    from HTML); `photos` are image bytes, primary first; `year` is the item's
    year, needed by marketplaces that ask when an item was made.
    """

    title: str
    description: str
    price: Decimal
    quantity: int
    year: int | None
    photos: list[bytes]
    #: The item's kind code, which picks the marketplace category.
    kind: str | None = None
    #: Its group within the kind, whose own category wins (`categories.py`).
    finer: str | None = None
    #: ccweb's own listing id, for a marketplace that takes a seller's number.
    reference: str = ""
    facts: ItemFacts | None = None
    #: The description as cleaned HTML, for a marketplace that shows markup;
    #: empty where there is only plain text.
    description_html: str = ""


@dataclass(frozen=True)
class RemoteListing:
    """A listing on the marketplace: the id ccweb knows it by, and its address."""

    external_id: str
    url: str


@dataclass(frozen=True)
class RemoteOrder:
    """One order as the marketplace reports it.

    Amounts are exact decimals in the order's currency. `fees` is None when
    the marketplace does not report them with the order.
    """

    external_order_id: str
    status: str
    paid: bool
    cancelled: bool
    listing_ids: list[str]
    item_total: Decimal
    shipping: Decimal
    tax: Decimal
    fees: Decimal | None
    updated_at: datetime


@dataclass(frozen=True)
class ShopChoices:
    """The shop's own settings the owner chooses from, as (id, label) pairs."""

    shipping_profiles: list[tuple[str, str]]
    return_policies: list[tuple[str, str]]
    readiness_states: list[tuple[str, str]]
    payment_policies: list[tuple[str, str]] = field(default_factory=list)


class MarketplaceClient(Protocol):
    """The calls ccweb makes to a connected marketplace."""

    def create(self, payload: ListingPayload) -> RemoteListing:
        """Create and publish a listing; return the marketplace's id and URL."""
        ...

    def set_price(self, external_id: str, price: Decimal) -> None:
        """Change a listing's price."""
        ...

    def set_quantity(self, external_id: str, quantity: int) -> RemoteListing | None:
        """Set a listing's quantity; 0 is sold out, 1 is back on sale.

        A marketplace that had to list it afresh answers with its new address.
        """
        ...

    def withdraw(self, external_id: str) -> None:
        """Take a listing off sale."""
        ...

    def orders_since(self, since: datetime | None) -> list[RemoteOrder]:
        """Paid orders changed at or after `since` (all when None), oldest first."""
        ...

    def shop_choices(self) -> ShopChoices:
        """The shop's shipping, return and readiness choices."""
        ...

    def search_categories(self, text: str) -> list[tuple[int, str]]:
        """Categories whose name matches `text`, as (id, full path) pairs."""
        ...

    def category_paths(self, ids: Sequence[int]) -> dict[int, str]:
        """The full path of each category id; an unknown one is left out."""
        ...
