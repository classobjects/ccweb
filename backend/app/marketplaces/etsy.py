# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Etsy Open API v3 client: listings, inventory, receipts and shop choices.

A thin synchronous wrapper over the calls ccweb makes for one connected shop
(`MarketplaceConnection`). Every request carries `x-api-key:
<keystring>:<shared secret>` and, except the seller taxonomy, the shop's
OAuth bearer token. The access token is refreshed when it expires within 60
seconds (and once after a 401); the new tokens are sealed back onto the
connection, which the caller commits. Etsy refusing the refresh token marks
the connection signed out and raises `SignedOut`.

No token, shared secret or Authorization header reaches an exception, a log
line or `repr`: error text is built from the operation, the HTTP status and
Etsy's short `error` field, with any known secret removed. Etsy's money
objects (`amount`, `divisor`, `currency_code`) become exact `Decimal`s.

Field names follow Etsy's OpenAPI document
(https://www.etsy.com/openapi/generated/oas/3.0.0.json). Where it differs
from what the design and plan assumed, the document is followed:

- Token endpoint: the document's OAuth flow names
  `https://openapi.etsy.com/v3/public/oauth/token`; Etsy's OAuth guide shows
  the same path on `api.etsy.com`.
- `when_made` also offers `before_2007` and `made_to_order`; ccweb uses the
  finer buckets (`2007_2009`, `2000_2006`, decades, `1800s`, ...).
- `getShopReadinessStateDefinitions` answers with processing profiles
  (`ShopProcessingProfile`: `readiness_state_id`, `readiness_state`,
  `processing_days_display_label`).
- A `ShopReceipt` carries no fees, so `RemoteOrder.fees` is None; its
  `status` is one of `paid`, `completed`, `open`, `payment processing`,
  `canceled`, `fully refunded`, `partially refunded`; `canceled` and
  `fully refunded` count as cancelled (the sale did not stand), a partial
  refund does not. The items are `subtotal` (after coupons); the tax
  is `total_tax_cost` plus `total_vat_cost`.
- `updateListing` `state` takes only `active` or `inactive`; setting a
  `sold_out` listing active sets its quantity to 1 and renews it.
- `updateListingInventory` takes the whole product list in request form
  (`sku`, `property_values`, `offerings` of `price`, `quantity`,
  `is_enabled`, `readiness_state_id`) with the offering price as a number,
  so a price change reads the inventory and writes it back changed.
- `deleteListing` (`DELETE /v3/application/listings/{listing_id}`) needs
  the `listings_d` scope (`app.marketplaces.oauth.SCOPES` asks for it);
  should Etsy refuse it, the draft id is reported.
- Signing in reads the shop with `getMe` (`/v3/application/users/me`,
  `shop_id`) and `getShop` (`shop_name`).

Unconfirmed: whether Etsy accepts inventory quantity 0 for a one-offering
listing (the document calls a listing's quantity "positive non-zero"). The
client tries it; when Etsy answers 400 about the quantity it makes the
listing inactive instead. Stock back sets the quantity and makes the
listing active, which covers both outcomes.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from ..config import Settings, settings
from ..models.marketplaces import MarketplaceConnection
from . import sealing
from .base import (
    ListingPayload,
    MarketplaceError,
    RateLimited,
    Refused,
    RemoteListing,
    RemoteOrder,
    ShopChoices,
    SignedOut,
    Unreachable,
)

__all__ = [
    "PERIODS_CHANGED",
    "TITLE_MAX",
    "TOKEN_URL",
    "WHEN_MADE_PERIODS",
    "EtsyClient",
    "when_made",
]

BASE_URL = "https://openapi.etsy.com"
TOKEN_URL = f"{BASE_URL}/v3/public/oauth/token"
#: Etsy refuses a longer listing title.
TITLE_MAX = 140
#: Etsy keeps at most ten images per listing.
PHOTOS_MAX = 10
_PAGE = 100
_TIMEOUT = 20.0
_REFRESH_MARGIN = timedelta(seconds=60)
_DEFAULT_RETRY_AFTER = 60.0
_ERROR_TEXT_MAX = 200
#: The earliest time `getShopReceipts` accepts for `min_last_modified`.
_EARLIEST_RECEIPT = 946684800
#: Receipt statuses whose sale did not stand (`RemoteOrder.cancelled`).
_CANCELLED = frozenset({"canceled", "fully refunded"})
_CATEGORY_RESULTS = 50
#: Shop choices a listing needs, kept in `MarketplaceConnection.settings`.
_LISTING_SETTINGS = (
    "shipping_profile_id",
    "return_policy_id",
    "readiness_state_id",
)
_READINESS_NAMES = {"ready_to_ship": "Ready to ship", "made_to_order": "Made to order"}
_ID = re.compile(r"[1-9][0-9]{0,19}")
_HIDDEN = "[hidden]"


#: Etsy's `when_made` periods ccweb sends, newest first: the first year each
#: holds and Etsy's name for it. The newest runs to the current year,
#: whatever its name says; a year before the last is `before_1700`. When
#: Etsy renames a period, this table is what changes.
WHEN_MADE_PERIODS: tuple[tuple[int, str], ...] = (
    (2020, "2020_2026"),
    (2010, "2010_2019"),
    (2007, "2007_2009"),
    (2000, "2000_2006"),
    (1990, "1990s"),
    (1980, "1980s"),
    (1970, "1970s"),
    (1960, "1960s"),
    (1950, "1950s"),
    (1940, "1940s"),
    (1930, "1930s"),
    (1920, "1920s"),
    (1910, "1910s"),
    (1900, "1900s"),
    (1800, "1800s"),
    (1700, "1700s"),
)
_BEFORE_PERIODS = "before_1700"
#: Said when Etsy refuses the period ccweb sent: the table above is stale.
PERIODS_CHANGED = "Etsy's list of year periods has changed; ccweb needs updating"


def when_made(year: int, *, this_year: int) -> str:
    """Etsy's `when_made` period holding `year`; refused after `this_year`."""
    if year > this_year:
        raise MarketplaceError(f"Etsy has no when_made period for the year {year}")
    for first, name in WHEN_MADE_PERIODS:
        if year >= first:
            return name
    return _BEFORE_PERIODS


def _utc_now() -> datetime:
    """The current time, in UTC."""
    return datetime.now(UTC)


def _money(value: object) -> Decimal:
    """An Etsy Money object as an exact Decimal; zero when absent."""
    if not isinstance(value, dict):
        return Decimal(0)
    try:
        amount = int(value["amount"])
        divisor = int(value.get("divisor") or 1)
    except (KeyError, TypeError, ValueError):
        raise MarketplaceError("Etsy sent a malformed amount") from None
    if divisor <= 0:
        raise MarketplaceError("Etsy sent a malformed amount")
    return Decimal(amount) / Decimal(divisor)


def _json_number(value: Decimal) -> float:
    """`value` as a JSON number, refused unless it survives the trip exactly.

    `json` writes a float with its shortest round-trip text, so a price
    such as 125.50 is written `125.5`: no digit is lost or invented.
    """
    number = float(value)
    try:
        exact = Decimal(repr(number)) == value
    except InvalidOperation:
        exact = False
    if not exact:
        raise MarketplaceError(f"price {value} cannot be sent to Etsy exactly")
    return number


def _image_type(photo: bytes) -> tuple[str, str]:
    """The media type and file extension of a photo's bytes."""
    if photo.startswith(b"\x89PNG"):
        return "image/png", "png"
    return "image/jpeg", "jpg"


def _return_policy_label(policy: dict[str, Any]) -> str:
    """A return policy in words: what it accepts and for how long."""
    returns = bool(policy.get("accepts_returns"))
    exchanges = bool(policy.get("accepts_exchanges"))
    if not returns and not exchanges:
        return "No returns or exchanges"
    what = (
        "Returns and exchanges"
        if returns and exchanges
        else ("Returns" if returns else "Exchanges")
    )
    days = policy.get("return_deadline")
    return f"{what} within {days} days" if days else f"{what} accepted"


def _readiness_label(state: dict[str, Any]) -> str:
    """A processing profile in words: ready to ship or made to order, and days."""
    kind = str(state.get("readiness_state") or "")
    name = _READINESS_NAMES.get(kind, kind.replace("_", " ").capitalize())
    days = state.get("processing_days_display_label")
    if not days:
        low, high = state.get("min_processing_days"), state.get("max_processing_days")
        days = f"{low}-{high} days" if low is not None and high is not None else ""
    return f"{name}, {days}" if days else name


def _taxonomy(
    nodes: list[Any], path: tuple[str, ...] = ()
) -> Iterator[tuple[int, str, str]]:
    """Every node of the taxonomy tree, parents first: id, name, full path."""
    for node in nodes:
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "")
        here = (*path, name)
        yield int(node["id"]), name, " > ".join(here)
        yield from _taxonomy(node.get("children") or [], here)


# 4xx answers about the sign-in, not the listing sent.
_NOT_THE_LISTING = frozenset({401, 403})


class EtsyClient:
    """Calls Etsy's Open API for one connected shop."""

    def __init__(
        self,
        connection: MarketplaceConnection,
        *,
        transport: httpx.BaseTransport | None = None,
        config: Settings = settings,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        """Use `connection`'s tokens and choices; tests pass a mock `transport`."""
        self._connection = connection
        self._config = config
        self._now = now
        self._http = httpx.Client(transport=transport, timeout=_TIMEOUT)
        # Plain secrets seen by this client, removed from any error text.
        self._secrets: set[str] = set()
        if config.etsy_shared_secret:
            self._secrets.add(config.etsy_shared_secret)

    def __repr__(self) -> str:
        """The shop only: never a token or key."""
        return f"EtsyClient(shop_id={self._connection.shop_id!r})"

    def __enter__(self) -> EtsyClient:
        """Use as a context manager that closes the HTTP client."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the HTTP client."""
        self.close()

    def close(self) -> None:
        """Release the HTTP connections."""
        self._http.close()

    # --- the MarketplaceClient calls ----------------------------------------

    def create(self, payload: ListingPayload) -> RemoteListing:
        """Create a draft listing, upload its photos, then make it active.

        Raises `Refused`, before anything is sent, when the title is too
        long or the item has no year Etsy takes or no photograph, and when
        Etsy answers a listing call with a 4xx. A missing shop choice or
        shop id, keys, tokens and Etsy's own failures are plain
        `MarketplaceError`s -- and so is a draft refused over its `when_made`
        period (`PERIODS_CHANGED`): that is ccweb's period table gone
        stale, not the listing.
        """
        if len(payload.title) > TITLE_MAX:
            raise Refused(
                f"Etsy titles are at most {TITLE_MAX} characters; "
                f"this one has {len(payload.title)}"
            )
        if payload.year is None:
            raise Refused("Etsy needs the item's year (when it was made)")
        if not payload.photos:
            raise Refused("Etsy needs at least one photograph")
        try:
            period = when_made(payload.year, this_year=self._now().year)
        except MarketplaceError as exc:
            raise Refused(str(exc)) from None
        choices = self._listing_settings(payload.kind)
        shop = self._shop_id()
        try:
            draft = self._call(
                "createDraftListing",
                "POST",
                f"/v3/application/shops/{shop}/listings",
                data={
                    "quantity": str(payload.quantity),
                    "title": payload.title,
                    "description": payload.description,
                    "price": f"{payload.price:.2f}",
                    "who_made": "someone_else",
                    "when_made": period,
                    **choices,
                    "type": "physical",
                },
                refusable=True,
            )
        except Refused as exc:
            # ccweb's period table, not the listing, is wrong: worth a retry
            # once ccweb is updated, so the listing is not ended.
            if "when_made" in str(exc).casefold():
                raise MarketplaceError(PERIODS_CHANGED, status=exc.status) from None
            raise
        listing_id = self._listing_id(str(draft.get("listing_id", "")))
        try:
            for rank, photo in enumerate(payload.photos[:PHOTOS_MAX], start=1):
                media_type, extension = _image_type(photo)
                self._call(
                    "uploadListingImage",
                    "POST",
                    f"/v3/application/shops/{shop}/listings/{listing_id}/images",
                    data={"rank": str(rank)},
                    files={"image": (f"photo-{rank}.{extension}", photo, media_type)},
                    refusable=True,
                )
            active = self._set_state(listing_id, "active", refusable=True)
        except MarketplaceError as exc:
            self._discard_draft(listing_id, exc)
            raise
        url = str(active.get("url") or draft.get("url") or "")
        return RemoteListing(external_id=listing_id, url=url)

    def _discard_draft(self, listing_id: str, failure: MarketplaceError) -> None:
        """Delete a draft a failed create left; name it on `failure` if that fails."""
        try:
            self._call(
                "deleteListing", "DELETE", f"/v3/application/listings/{listing_id}"
            )
        except MarketplaceError:
            failure.draft_id = listing_id

    def set_price(self, external_id: str, price: Decimal) -> None:
        """Change the listing's price through its inventory."""
        self._update_inventory(self._listing_id(external_id), price=price)

    def set_quantity(self, external_id: str, quantity: int) -> None:
        """Set the listing's quantity: 0 takes it off sale, 1 or more puts it back.

        Quantity 0 goes to the inventory, which Etsy marks sold out; if Etsy
        refuses a zero quantity (a 400 about the quantity) the listing is
        made inactive instead. A quantity of 1 or more is set in the
        inventory and the listing made active, whichever of those it was.
        """
        listing_id = self._listing_id(external_id)
        if quantity < 0:
            raise MarketplaceError("a listing quantity cannot be negative")
        if quantity == 0:
            try:
                self._update_inventory(listing_id, quantity=0)
            except MarketplaceError as exc:
                if exc.status != 400 or "quantity" not in str(exc).casefold():
                    raise
                self._set_state(listing_id, "inactive")
            return
        self._update_inventory(listing_id, quantity=quantity)
        self._set_state(listing_id, "active")

    def withdraw(self, external_id: str) -> None:
        """Make the listing inactive."""
        self._set_state(self._listing_id(external_id), "inactive")

    def orders_since(self, since: datetime | None) -> list[RemoteOrder]:
        """Paid receipts modified at or after `since`, oldest change first."""
        shop = self._shop_id()
        params = {"was_paid": "true", "sort_on": "updated", "sort_order": "asc"}
        if since is not None:
            params["min_last_modified"] = str(
                max(int(since.timestamp()), _EARLIEST_RECEIPT)
            )
        orders: list[RemoteOrder] = []
        offset = 0
        while True:
            page = self._call(
                "getShopReceipts",
                "GET",
                f"/v3/application/shops/{shop}/receipts",
                params={**params, "limit": str(_PAGE), "offset": str(offset)},
            )
            results = page.get("results") or []
            orders.extend(self._order(receipt) for receipt in results)
            offset += len(results)
            if len(results) < _PAGE or offset >= int(page.get("count") or 0):
                return orders

    def shop_choices(self) -> ShopChoices:
        """The shop's shipping profiles, return policies and processing profiles."""
        shop = self._shop_id()
        shipping = self._call(
            "getShopShippingProfiles",
            "GET",
            f"/v3/application/shops/{shop}/shipping-profiles",
        )
        returns = self._call(
            "getShopReturnPolicies",
            "GET",
            f"/v3/application/shops/{shop}/policies/return",
        )
        readiness: list[dict[str, Any]] = []
        while True:
            page = self._call(
                "getShopReadinessStateDefinitions",
                "GET",
                f"/v3/application/shops/{shop}/readiness-state-definitions",
                params={"limit": str(_PAGE), "offset": str(len(readiness))},
            )
            results = page.get("results") or []
            readiness.extend(results)
            if len(results) < _PAGE or len(readiness) >= int(page.get("count") or 0):
                break
        return ShopChoices(
            shipping_profiles=[
                (str(profile["shipping_profile_id"]), str(profile.get("title") or ""))
                for profile in shipping.get("results") or []
                if not profile.get("is_deleted")
            ],
            return_policies=[
                (str(policy["return_policy_id"]), _return_policy_label(policy))
                for policy in returns.get("results") or []
            ],
            readiness_states=[
                (str(state["readiness_state_id"]), _readiness_label(state))
                for state in readiness
            ],
        )

    def search_categories(self, text: str) -> list[tuple[int, str]]:
        """Seller taxonomy nodes whose name holds every word of `text`.

        Each is (taxonomy id, full path), parents before children, at most 50.
        """
        words = text.casefold().split()
        if not words:
            return []
        nodes = self._call(
            "getSellerTaxonomyNodes",
            "GET",
            "/v3/application/seller-taxonomy/nodes",
            auth=False,
        )
        found: list[tuple[int, str]] = []
        for node_id, _name, path in _taxonomy(nodes.get("results") or []):
            if all(word in path.casefold() for word in words):
                found.append((node_id, path))
                if len(found) == _CATEGORY_RESULTS:
                    break
        return found

    # --- signing in -------------------------------------------------------------

    def sign_in(self, code: str, verifier: str, redirect_uri: str) -> None:
        """Trade Etsy's one-time code for tokens and read the seller's shop.

        The tokens are sealed onto the connection, which is marked signed
        in, with the shop's id and name from `getMe` and `getShop`. The
        caller commits, or rolls back when this raises.
        """
        self._secrets.update({code, verifier})
        request = self._http.build_request(
            "POST",
            TOKEN_URL,
            headers={"x-api-key": self._api_key()},
            data={
                "grant_type": "authorization_code",
                "client_id": self._config.etsy_api_key or "",
                "redirect_uri": redirect_uri,
                "code": code,
                "code_verifier": verifier,
            },
        )
        response = self._send(request, "sign-in")
        self._check(response, "sign-in")
        data = self._json(response, "sign-in")
        access, refresh = data.get("access_token"), data.get("refresh_token")
        if not isinstance(access, str) or not access:
            raise MarketplaceError("Etsy sign-in answered without an access token")
        if not isinstance(refresh, str) or not refresh:
            raise MarketplaceError("Etsy sign-in answered without a refresh token")
        try:
            lifetime = int(data.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lifetime = 3600
        connection = self._connection
        connection.access_token_enc = self._seal(access)
        connection.refresh_token_enc = self._seal(refresh)
        connection.access_expires_at = self._now() + timedelta(seconds=lifetime)
        connection.signed_out = False
        me = self._call("getMe", "GET", "/v3/application/users/me")
        shop_id = str(me.get("shop_id") or "")
        if not _ID.fullmatch(shop_id):
            raise MarketplaceError("the Etsy account signed in has no shop")
        shop = self._call("getShop", "GET", f"/v3/application/shops/{shop_id}")
        connection.shop_id = shop_id
        connection.shop_name = str(shop.get("shop_name") or "")[:255] or None

    # --- listings -------------------------------------------------------------

    def _listing_settings(self, kind: str | None) -> dict[str, str]:
        """The shop choices a listing needs, refused when any is missing.

        The category is the one chosen for the item's `kind`
        (`settings["categories"]`, by item kind code).
        """
        chosen = self._connection.settings or {}
        values = {name: chosen.get(name) for name in _LISTING_SETTINGS}
        categories = chosen.get("categories") or {}
        values["taxonomy_id"] = categories.get(kind) if kind else None
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise MarketplaceError(
                f"Etsy listing needs {', '.join(missing)} "
                "chosen on the Marketplaces page"
            )
        return {name: str(value) for name, value in values.items()}

    def _readiness_state_id(self, offering: dict[str, Any]) -> int:
        """The processing profile an inventory write must name.

        `updateListingInventory` requires it on the offering, but Etsy returns
        it only for active physical listings; a sold-out or inactive one falls
        back to the profile chosen on the connection.
        """
        value = offering.get("readiness_state_id")
        if value is None:
            value = (self._connection.settings or {}).get("readiness_state_id")
        try:
            chosen = int(value) if isinstance(value, int | str) else 0
        except ValueError:
            chosen = 0
        if chosen <= 0:
            raise MarketplaceError(
                "the Etsy connection needs a processing profile chosen "
                "on the Marketplaces page"
            )
        return chosen

    def _set_state(
        self, listing_id: str, state: str, *, refusable: bool = False
    ) -> dict[str, Any]:
        """Set the listing's `state` (active or inactive) with updateListing."""
        return self._call(
            "updateListing",
            "PATCH",
            f"/v3/application/shops/{self._shop_id()}/listings/{listing_id}",
            data={"state": state},
            refusable=refusable,
        )

    def _update_inventory(
        self,
        listing_id: str,
        *,
        price: Decimal | None = None,
        quantity: int | None = None,
    ) -> None:
        """Read the listing's one product; write it back with a new price or count."""
        path = f"/v3/application/listings/{listing_id}/inventory"
        inventory = self._call("getListingInventory", "GET", path)
        products = [
            product
            for product in inventory.get("products") or []
            if not product.get("is_deleted")
        ]
        offerings = [
            offering
            for offering in (
                products[0].get("offerings") or [] if len(products) == 1 else []
            )
            if not offering.get("is_deleted")
        ]
        if len(products) != 1 or len(offerings) != 1:
            raise MarketplaceError(
                f"Etsy listing {listing_id} has variations; "
                "ccweb lists one item per listing"
            )
        product, offering = products[0], offerings[0]
        sent_offering: dict[str, Any] = {
            "price": _json_number(
                price if price is not None else _money(offering["price"])
            ),
            "quantity": quantity
            if quantity is not None
            else int(offering.get("quantity", 0)),
            "is_enabled": bool(offering.get("is_enabled", True)),
            "readiness_state_id": self._readiness_state_id(offering),
        }
        body = {
            "products": [
                {
                    "sku": product.get("sku") or "",
                    "property_values": [
                        {
                            key: value[key]
                            for key in (
                                "property_id",
                                "value_ids",
                                "scale_id",
                                "property_name",
                                "values",
                            )
                            if value.get(key) is not None
                        }
                        for value in product.get("property_values") or []
                    ],
                    "offerings": [sent_offering],
                }
            ],
            **{
                key: inventory.get(key) or []
                for key in (
                    "price_on_property",
                    "quantity_on_property",
                    "sku_on_property",
                    "readiness_state_on_property",
                )
            },
        }
        self._call("updateListingInventory", "PUT", path, json_body=body)

    # --- receipts -------------------------------------------------------------

    @staticmethod
    def _order(receipt: dict[str, Any]) -> RemoteOrder:
        """A RemoteOrder from one ShopReceipt."""
        status = str(receipt.get("status") or "")
        listing_ids: list[str] = []
        for transaction in receipt.get("transactions") or []:
            listing_id = transaction.get("listing_id")
            if listing_id is not None and str(listing_id) not in listing_ids:
                listing_ids.append(str(listing_id))
        updated = (
            receipt.get("updated_timestamp") or receipt.get("update_timestamp") or 0
        )
        return RemoteOrder(
            external_order_id=str(receipt["receipt_id"]),
            status=status,
            paid=bool(receipt.get("is_paid")),
            cancelled=status.casefold() in _CANCELLED,
            listing_ids=listing_ids,
            item_total=_money(receipt.get("subtotal")),
            shipping=_money(receipt.get("total_shipping_cost")),
            tax=_money(receipt.get("total_tax_cost"))
            + _money(receipt.get("total_vat_cost")),
            fees=None,
            updated_at=datetime.fromtimestamp(int(updated), UTC),
        )

    # --- identifiers ------------------------------------------------------------

    def _shop_id(self) -> str:
        """The connected shop's id, refused unless it is a plain number."""
        shop = self._connection.shop_id or ""
        if not _ID.fullmatch(shop):
            raise MarketplaceError("the Etsy connection has no shop id")
        return shop

    @staticmethod
    def _listing_id(value: str) -> str:
        """A listing id fit for a URL path; anything else is refused unsent."""
        if not _ID.fullmatch(value):
            raise MarketplaceError("Etsy listing id is malformed")
        return value

    # --- tokens ---------------------------------------------------------------

    def _api_key(self) -> str:
        """The `x-api-key` value: keystring and shared secret."""
        key, secret = self._config.etsy_api_key, self._config.etsy_shared_secret
        if not key or not secret:
            raise MarketplaceError("ETSY_API_KEY and ETSY_SHARED_SECRET are not set")
        return f"{key}:{secret}"

    def _unseal(self, sealed: str) -> str:
        """A stored token in clear, remembered so error text can hide it."""
        try:
            plain = sealing.unseal(sealed, config=self._config)
        except sealing.SealError as exc:
            raise MarketplaceError(str(exc)) from None
        self._secrets.add(plain)
        return plain

    def _seal(self, plain: str) -> str:
        """A token sealed for storage."""
        self._secrets.add(plain)
        try:
            return sealing.seal(plain, config=self._config)
        except sealing.SealError as exc:
            raise MarketplaceError(str(exc)) from None

    def _access_token(self, *, force_refresh: bool = False) -> str:
        """A usable access token, refreshed when near expiry or forced."""
        connection = self._connection
        if connection.signed_out or not connection.refresh_token_enc:
            raise SignedOut(
                "Etsy is signed out; connect Etsy again on the Marketplaces page"
            )
        expires = connection.access_expires_at
        if (
            force_refresh
            or not connection.access_token_enc
            or expires is None
            or expires - _REFRESH_MARGIN <= self._now()
        ):
            self._refresh()
        return self._unseal(connection.access_token_enc or "")

    def _refresh(self) -> None:
        """Trade the refresh token for new tokens and seal them onto the connection."""
        connection = self._connection
        refresh_token = self._unseal(connection.refresh_token_enc or "")
        request = self._http.build_request(
            "POST",
            TOKEN_URL,
            headers={"x-api-key": self._api_key()},
            data={
                "grant_type": "refresh_token",
                "client_id": self._config.etsy_api_key or "",
                "refresh_token": refresh_token,
            },
        )
        response = self._send(request, "token refresh")
        error = self._error_field(response)
        if response.status_code == 401 or (
            response.status_code == 400 and error == "invalid_grant"
        ):
            connection.signed_out = True
            raise SignedOut(
                f"Etsy refused the stored sign-in ({error or response.status_code}); "
                "connect Etsy again on the Marketplaces page"
            )
        self._check(response, "token refresh")
        data = self._json(response, "token refresh")
        access = data.get("access_token")
        if not isinstance(access, str) or not access:
            raise MarketplaceError(
                "Etsy token refresh answered without an access token"
            )
        renewed = data.get("refresh_token")
        try:
            lifetime = int(data.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lifetime = 3600
        connection.access_token_enc = self._seal(access)
        if isinstance(renewed, str) and renewed:
            connection.refresh_token_enc = self._seal(renewed)
        connection.access_expires_at = self._now() + timedelta(seconds=lifetime)

    # --- HTTP -------------------------------------------------------------------

    def _call(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        json_body: dict[str, Any] | None = None,
        auth: bool = True,
        refusable: bool = False,
    ) -> dict[str, Any]:
        """Call one operation; refresh once on a 401; errors raise MarketplaceError.

        With `refusable`, a 4xx answer to this call itself (not 401, 403 or
        429, and not one from renewing the token) raises `Refused`.
        """

        def attempt(force_refresh: bool) -> httpx.Response:
            headers = {"x-api-key": self._api_key()}
            if auth:
                token = self._access_token(force_refresh=force_refresh)
                headers["Authorization"] = f"Bearer {token}"
            content: bytes | None = None
            if json_body is not None:
                content = json.dumps(json_body).encode()
                headers["Content-Type"] = "application/json"
            request = self._http.build_request(
                method,
                f"{BASE_URL}{path}",
                params=params,
                data=data,
                files=files,
                content=content,
                headers=headers,
            )
            return self._send(request, operation)

        response = attempt(force_refresh=False)
        if response.status_code == 401 and auth:
            response = attempt(force_refresh=True)
        self._check(response, operation, refusable=refusable)
        return self._json(response, operation)

    def _send(self, request: httpx.Request, operation: str) -> httpx.Response:
        """Send one request, mapping transport failures to `Unreachable`."""
        try:
            return self._http.send(request)
        except httpx.HTTPError as exc:
            raise Unreachable(
                f"Etsy {operation} unreachable: {type(exc).__name__}"
            ) from None

    def _check(
        self, response: httpx.Response, operation: str, *, refusable: bool = False
    ) -> None:
        """Raise for a failed call: RateLimited for 429, else MarketplaceError.

        With `refusable`, a 4xx other than 401, 403 and 429 raises `Refused`.
        """
        if response.status_code == 429:
            try:
                wait = float(response.headers.get("retry-after", ""))
            except ValueError:
                wait = _DEFAULT_RETRY_AFTER
            raise RateLimited(
                f"Etsy {operation}: rate limited, retry after {wait:g} s",
                retry_after=wait,
            )
        if response.status_code >= 400:
            text = f"Etsy {operation} failed: HTTP {response.status_code}"
            error = self._error_field(response)
            if error:
                text += f" {error}"
            status = response.status_code
            if refusable and status < 500 and status not in _NOT_THE_LISTING:
                raise Refused(text, status=status)
            raise MarketplaceError(text, status=status)

    def _error_field(self, response: httpx.Response) -> str:
        """Etsy's short `error` text, one line, secrets removed, bounded."""
        try:
            data = response.json()
        except ValueError:
            return ""
        error = data.get("error") if isinstance(data, dict) else None
        if not isinstance(error, str):
            return ""
        return self._safe(" ".join(error.split()))[:_ERROR_TEXT_MAX]

    def _safe(self, text: str) -> str:
        """`text` with every secret this client knows replaced.

        The stored tokens count even when this client has not used them yet.
        """
        for sealed in (
            self._connection.access_token_enc,
            self._connection.refresh_token_enc,
        ):
            if sealed:
                # A token that cannot be unsealed cannot leak either.
                with contextlib.suppress(sealing.SealError):
                    self._secrets.add(sealing.unseal(sealed, config=self._config))
        for secret in sorted(self._secrets, key=len, reverse=True):
            if secret:
                text = text.replace(secret, _HIDDEN)
        return text

    @staticmethod
    def _json(response: httpx.Response, operation: str) -> dict[str, Any]:
        """A successful response's JSON object; empty for no content (204)."""
        if not response.content:
            return {}
        try:
            data = response.json()
        except ValueError:
            raise MarketplaceError(f"Etsy {operation} answered with no JSON") from None
        if not isinstance(data, dict):
            raise MarketplaceError(f"Etsy {operation} answered with no JSON object")
        return data
