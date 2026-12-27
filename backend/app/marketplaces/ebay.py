# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""eBay client: listings, orders, business policies and categories, US site.

A thin synchronous wrapper over the eBay REST APIs ccweb uses for one
connected seller (`MarketplaceConnection`): Inventory (listings), Media
(photographs), Account (business policies), Fulfillment (orders), Taxonomy
and Metadata (categories, item specifics, conditions) and Identity (who
signed in). `EBAY_ENV` picks the sandbox or the live eBay. Field names
follow eBay's published OpenAPI documents
(https://developer.ebay.com/develop/api/spec/).

**A listing is known by its SKU**, `CCWEB` and ccweb's own listing id, not by
eBay's item number: the SKU stays the same when a listing is ended and put
up again, which gives it a new item number, and it makes a create safe to
repeat. A create whose answer was lost finds its offer by SKU and carries
on from it, so no second listing is made. An order's line names the SKU.

A listing is three calls: the inventory item (title, condition, item
specifics, photographs), the offer (price, category, policies, place) and
`publishOffer`. Quantity 0 keeps the listing, out of stock, which eBay hides
from search; where eBay refuses 0 the listing is ended instead, and stock
coming back publishes it again.

The access token lasts two hours and is renewed with the refresh token,
which eBay does not replace. The category calls use an application token,
since they are about eBay, not the seller. The buyer's name, address and
user id in an order are never read.
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

import httpx

from . import ebay_item
from .api_client import ApiClient
from .base import (
    ItemFacts,
    ListingPayload,
    MarketplaceError,
    Refused,
    RemoteListing,
    RemoteOrder,
    ShopChoices,
    SignedOut,
)
from .categories import chosen_category

__all__ = ["SCOPES", "TITLE_MAX", "EbayClient", "Hosts", "forget_categories", "hosts"]

#: eBay refuses a longer listing title.
TITLE_MAX = 80
MARKETPLACE = "EBAY_US"
_CURRENCY = "USD"
_LANGUAGE = "en-US"
#: The most photographs ccweb sends with a listing.
PHOTOS_MAX = 10
_PAGE = 200
_CATEGORY_RESULTS = 50
#: The whole category tree is one large answer, so it may take longer.
_TREE_TIMEOUT = 60.0
#: How long the category tree is kept before it is read again.
_TREE_LIFETIME = timedelta(hours=24)
#: The furthest back eBay's order search goes is two years.
_OLDEST_ORDER = timedelta(days=729)
#: The product's own description is short; the listing's is sent whole.
_SUMMARY_MAX = 1000
_SKU = re.compile(r"[A-Za-z0-9]{1,50}")
_REFERENCE = re.compile(r"[1-9][0-9]{0,18}")
_POSTAL_CODE = re.compile(r"[0-9]{5}")
_PAID = frozenset({"PAID", "PARTIALLY_REFUNDED", "FULLY_REFUNDED"})
#: What `updateOffer`, a whole replacement, carries over from the stored offer.
_OFFER_FIELDS = (
    "availableQuantity",
    "categoryId",
    "includeCatalogProductDetails",
    "listingDescription",
    "listingDuration",
    "listingPolicies",
    "merchantLocationKey",
    "pricingSummary",
)

_API = "https://api.ebay.com/oauth/api_scope"
#: What ccweb asks of the seller: list, read the business policies and the
#: orders, and learn which account signed in.
SCOPES = " ".join(
    (
        _API,
        f"{_API}/sell.inventory",
        f"{_API}/sell.account.readonly",
        f"{_API}/sell.fulfillment.readonly",
        f"{_API}/commerce.identity.readonly",
    )
)


@dataclass(frozen=True)
class Hosts:
    """Where one eBay environment answers."""

    #: The consent page a seller signs in at.
    authorize: str
    #: Most of the REST APIs, and the token endpoint.
    api: str
    #: Identity.
    apiz: str
    #: Photographs.
    apim: str
    #: A listing's public page, before its item number.
    item: str


_HOSTS = {
    "live": Hosts(
        authorize="https://auth.ebay.com/oauth2/authorize",
        api="https://api.ebay.com",
        apiz="https://apiz.ebay.com",
        apim="https://apim.ebay.com",
        item="https://www.ebay.com/itm/",
    ),
    "sandbox": Hosts(
        authorize="https://auth.sandbox.ebay.com/oauth2/authorize",
        api="https://api.sandbox.ebay.com",
        apiz="https://apiz.sandbox.ebay.com",
        apim="https://apim.sandbox.ebay.com",
        item="https://www.sandbox.ebay.com/itm/",
    ),
}


def hosts(environment: str) -> Hosts:
    """The addresses of the `sandbox` or `live` eBay."""
    return _HOSTS[environment]


#: The leaf categories of each environment, as (read at, [(id, path)]).
_trees: dict[str, tuple[datetime, list[tuple[int, str]]]] = {}
_trees_lock = threading.Lock()


def forget_categories() -> None:
    """Drop the category tree kept in memory (tests)."""
    with _trees_lock:
        _trees.clear()


def _leaves(node: dict[str, Any], path: tuple[str, ...]) -> list[tuple[int, str]]:
    """The categories under `node` that take a listing: id and full path."""
    found: list[tuple[int, str]] = []
    for child in node.get("childCategoryTreeNodes") or []:
        category = child.get("category") or {}
        here = (*path, str(category.get("categoryName") or ""))
        if child.get("leafCategoryTreeNode") or not child.get("childCategoryTreeNodes"):
            found.append((int(category["categoryId"]), " > ".join(here)))
        else:
            found.extend(_leaves(child, here))
    return found


def _amount(value: object) -> Decimal:
    """An eBay Amount object as an exact Decimal; zero when absent."""
    if not isinstance(value, dict):
        return Decimal(0)
    try:
        return Decimal(str(value["value"]))
    except (KeyError, InvalidOperation):
        raise MarketplaceError("eBay sent a malformed amount") from None


def _when(value: object) -> datetime:
    """An eBay timestamp as a datetime in UTC."""
    try:
        return datetime.fromisoformat(str(value)).astimezone(UTC)
    except ValueError:
        raise MarketplaceError("eBay sent a malformed date") from None


def _as_html(text: str) -> str:
    """Plain text as the simple HTML eBay shows a description in."""
    return html.escape(text, quote=False).replace("\n", "<br>")


def _without_links(markup: str) -> str:
    """Cleaned HTML with its links' text kept and the links themselves dropped.

    eBay refuses a description that links away from eBay.
    """
    return re.sub(r"</?a\b[^>]*>", "", markup)


class EbayClient(ApiClient):
    """Calls eBay's REST APIs for one connected seller."""

    NAME: ClassVar[str] = "eBay"

    #: This client's application token and when it stops working.
    _app_token: tuple[str, datetime] | None = None

    # --- the MarketplaceClient calls ----------------------------------------------

    def create(self, payload: ListingPayload) -> RemoteListing:
        """Make the inventory item and its offer, and publish it.

        Raises `Refused`, before anything is sent, when the title is too
        long or there is no photograph; before anything is listed, when the
        category needs a condition or item specific ccweb cannot give; and
        when eBay answers a listing call with a 4xx. What a refused create
        left unpublished is deleted. Any other failure leaves it for the
        next create, which carries on from it.
        """
        if len(payload.title) > TITLE_MAX:
            raise Refused(
                f"eBay titles are at most {TITLE_MAX} characters; "
                f"this one has {len(payload.title)}"
            )
        if not payload.photos:
            raise Refused("eBay needs at least one photograph")
        if not _REFERENCE.fullmatch(payload.reference):
            raise MarketplaceError("an eBay listing needs ccweb's listing number")
        sku = f"CCWEB{payload.reference}"
        choices = self._listing_settings(payload)
        offer = self._find_offer(sku)
        if offer is not None and self._published(offer):
            # An earlier create went through and its answer was lost.
            self._revise(offer, price=payload.price, quantity=payload.quantity)
            return self._remote(sku, self._item_number(offer))
        try:
            return self._create(sku, payload, choices, offer)
        except Refused:
            with contextlib.suppress(MarketplaceError):
                self._call(
                    "deleteInventoryItem",
                    "DELETE",
                    f"{self._hosts.api}/sell/inventory/v1/inventory_item/{sku}",
                )
            raise

    def set_price(self, external_id: str, price: Decimal) -> None:
        """Change the listing's price."""
        self._revise(self._offer(external_id), price=price)

    def set_quantity(self, external_id: str, quantity: int) -> RemoteListing | None:
        """Set the listing's quantity: 0 takes it off sale, 1 or more puts it back.

        Quantity 0 leaves the listing up, out of stock; where eBay refuses
        that (a 400 about the quantity) it is ended. A listing that was
        ended is published again when stock returns, and its new address is
        the answer.
        """
        if quantity < 0:
            raise MarketplaceError("a listing quantity cannot be negative")
        if quantity == 0:
            offer = self._find_offer(external_id)
            if offer is None or not self._published(offer):
                return None
            try:
                self._revise(offer, quantity=0)
            except MarketplaceError as exc:
                if exc.status != 400 or "quantity" not in str(exc).casefold():
                    raise
                self.withdraw(external_id)
            return None
        offer = self._offer(external_id)
        self._revise(offer, quantity=quantity)
        if self._published(offer):
            return None
        return self._remote(external_id, self._publish(str(offer["offerId"])))

    def withdraw(self, external_id: str) -> None:
        """End the listing; one that is not up is left as it is.

        Its offer is then replaced by an unpublished copy: eBay can go on
        calling an ended listing's offer PUBLISHED, and such an offer takes
        every later change and publishes nothing.
        """
        offer = self._find_offer(external_id)
        if offer is None or not self._published(offer):
            return
        self._call(
            "withdrawOffer",
            "POST",
            f"{self._hosts.api}/sell/inventory/v1/offer/{offer['offerId']}/withdraw",
        )
        self._call(
            "deleteOffer",
            "DELETE",
            f"{self._hosts.api}/sell/inventory/v1/offer/{offer['offerId']}",
        )
        self._call(
            "createOffer",
            "POST",
            f"{self._hosts.api}/sell/inventory/v1/offer",
            json_body={
                "sku": external_id,
                "marketplaceId": MARKETPLACE,
                "format": "FIXED_PRICE",
                **self._offer_fields(offer),
            },
        )

    def orders_since(self, since: datetime | None) -> list[RemoteOrder]:
        """Paid orders modified at or after `since`, oldest change first.

        Without `since` eBay answers its own default, the last 90 days.
        """
        params = {"limit": str(_PAGE)}
        if since is not None:
            start = max(since, self._now() - _OLDEST_ORDER).astimezone(UTC)
            stamp = start.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            params["filter"] = f"lastmodifieddate:[{stamp}..]"
        orders: dict[str, RemoteOrder] = {}
        offset = 0
        while True:
            page = self._call(
                "getOrders",
                "GET",
                f"{self._hosts.api}/sell/fulfillment/v1/order",
                params={**params, "offset": str(offset)},
            )
            results = page.get("orders") or []
            for each in results:
                order = self._order(each)
                if order.paid:
                    orders[order.external_order_id] = order
            offset += len(results)
            if len(results) < _PAGE or offset >= int(page.get("total") or 0):
                return sorted(orders.values(), key=lambda order: order.updated_at)

    def shop_choices(self) -> ShopChoices:
        """The seller's business policies: shipping, returns and payment."""
        return ShopChoices(
            shipping_profiles=self._policies("fulfillment"),
            return_policies=self._policies("return"),
            readiness_states=[],
            payment_policies=self._policies("payment"),
        )

    def search_categories(self, text: str) -> list[tuple[int, str]]:
        """Categories that take a listing, whose path holds every word of `text`."""
        words = text.casefold().split()
        if not words:
            return []
        found: list[tuple[int, str]] = []
        for key, path in self._categories():
            if all(word in path.casefold() for word in words):
                found.append((key, path))
                if len(found) == _CATEGORY_RESULTS:
                    break
        return found

    def category_paths(self, ids: Sequence[int]) -> dict[int, str]:
        """The full path of each category; one eBay no longer has is left out."""
        wanted = set(ids)
        if not wanted:
            return {}
        return {key: path for key, path in self._categories() if key in wanted}

    # --- signing in ---------------------------------------------------------------

    def sign_in(self, code: str, _verifier: str, redirect_uri: str) -> None:
        """Trade eBay's one-time code for tokens and read who signed in.

        `redirect_uri` is the RuName. eBay's flow has no PKCE verifier: the
        app's own secret proves the exchange. The caller commits, or rolls
        back when this raises.
        """
        self._secrets.add(code)
        data = self._token(
            "sign-in",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
        self._keep_tokens(data, "sign-in", new=True)
        connection = self._connection
        connection.signed_out = False
        user = self._call(
            "getUser", "GET", f"{self._hosts.apiz}/commerce/identity/v1/user/"
        )
        user_id = str(user.get("userId") or "")
        if not user_id or len(user_id) > 64:
            raise MarketplaceError("eBay did not say which account signed in")
        connection.shop_id = user_id
        connection.shop_name = str(user.get("username") or "")[:255] or None

    # --- creating -----------------------------------------------------------------

    def _create(
        self,
        sku: str,
        payload: ListingPayload,
        choices: dict[str, str],
        offer: dict[str, Any] | None,
    ) -> RemoteListing:
        """The item, the offer and its publishing; `offer` is one left unpublished."""
        category = choices["category_id"]
        facts = payload.facts or ItemFacts(year=payload.year)
        condition, descriptors = ebay_item.condition(
            self._condition_policy(category), facts
        )
        specifics = ebay_item.aspects(self._category_aspects(category), facts)
        description = payload.description.strip() or payload.title
        photos = [
            self._upload(photo, rank)
            for rank, photo in enumerate(payload.photos[:PHOTOS_MAX], start=1)
        ]
        item: dict[str, Any] = {
            "availability": {
                "shipToLocationAvailability": {"quantity": payload.quantity}
            },
            "product": {
                "title": payload.title,
                "description": _as_html(description[:_SUMMARY_MAX]),
                "aspects": specifics,
                "imageUrls": photos,
            },
        }
        if condition is not None:
            item["condition"] = condition
        if descriptors:
            item["conditionDescriptors"] = descriptors
        self._call(
            "createOrReplaceInventoryItem",
            "PUT",
            f"{self._hosts.api}/sell/inventory/v1/inventory_item/{sku}",
            json_body=item,
            refusable=True,
        )
        body: dict[str, Any] = {
            "availableQuantity": payload.quantity,
            "categoryId": category,
            # The item is described by its owner, not by eBay's catalog.
            "includeCatalogProductDetails": False,
            "listingDescription": _without_links(payload.description_html)
            or _as_html(description),
            "listingDuration": "GTC",
            "listingPolicies": {
                "fulfillmentPolicyId": choices["fulfillment_policy_id"],
                "paymentPolicyId": choices["payment_policy_id"],
                "returnPolicyId": choices["return_policy_id"],
            },
            "merchantLocationKey": self._location(choices["postal_code"]),
            "pricingSummary": {"price": self._price(payload.price)},
        }
        if offer is None:
            made = self._call(
                "createOffer",
                "POST",
                f"{self._hosts.api}/sell/inventory/v1/offer",
                json_body={
                    "sku": sku,
                    "marketplaceId": MARKETPLACE,
                    "format": "FIXED_PRICE",
                    **body,
                },
                refusable=True,
            )
            offer_id = str(made.get("offerId") or "")
        else:
            offer_id = str(offer["offerId"])
            self._call(
                "updateOffer",
                "PUT",
                f"{self._hosts.api}/sell/inventory/v1/offer/{offer_id}",
                json_body=body,
                refusable=True,
            )
        return self._remote(sku, self._publish(offer_id, refusable=True))

    def _publish(self, offer_id: str, *, refusable: bool = False) -> str:
        """Publish an offer; eBay's item number."""
        answer = self._call(
            "publishOffer",
            "POST",
            f"{self._hosts.api}/sell/inventory/v1/offer/{offer_id}/publish",
            refusable=refusable,
        )
        return str(answer.get("listingId") or "")

    def _remote(self, sku: str, item_number: str) -> RemoteListing:
        """The listing by its SKU, with the address of its page."""
        url = f"{self._hosts.item}{item_number}" if item_number.isdigit() else ""
        return RemoteListing(external_id=sku, url=url)

    def _upload(self, photo: bytes, rank: int) -> str:
        """Put one photograph on eBay's picture server; its address there."""
        png = photo.startswith(b"\x89PNG")
        name, media_type = ("png", "image/png") if png else ("jpg", "image/jpeg")
        answer = self._call(
            "createImageFromFile",
            "POST",
            f"{self._hosts.apim}/commerce/media/v1_beta/image/create_image_from_file",
            files={"image": (f"photo-{rank}.{name}", photo, media_type)},
            refusable=True,
        )
        url = str(answer.get("imageUrl") or "")
        if not url.startswith("https://"):
            raise MarketplaceError("eBay took a photograph but gave no address for it")
        return url

    def _location(self, postal_code: str) -> str:
        """The key of the place items ship from, made on eBay when it is not there."""
        key = f"ccweb-{postal_code}"
        try:
            self._call(
                "createInventoryLocation",
                "POST",
                f"{self._hosts.api}/sell/inventory/v1/location/{key}",
                json_body={
                    "location": {
                        "address": {"postalCode": postal_code, "country": "US"}
                    },
                    "locationTypes": ["WAREHOUSE"],
                    "merchantLocationStatus": "ENABLED",
                    "name": f"Ships from {postal_code}",
                },
            )
        except MarketplaceError as exc:
            exists = exc.status == 409 or "already exists" in str(exc).casefold()
            if not exists:
                raise
        return key

    def _listing_settings(self, payload: ListingPayload) -> dict[str, str]:
        """The choices a listing needs, refused when any is missing.

        The category is the one chosen for the item's group in its kind, else
        for its kind (`categories.chosen_category`).
        """
        chosen = self._connection.settings or {}
        values = {
            name: chosen.get(name)
            for name in (
                "fulfillment_policy_id",
                "return_policy_id",
                "payment_policy_id",
                "postal_code",
            )
        }
        values["category_id"] = chosen_category(chosen, payload.kind, payload.finer)
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise MarketplaceError(
                f"eBay listing needs {', '.join(missing)} "
                "chosen on the Marketplaces page"
            )
        if not _POSTAL_CODE.fullmatch(str(values["postal_code"])):
            raise MarketplaceError("the ZIP code eBay listings ship from is malformed")
        return {name: str(value) for name, value in values.items()}

    # --- offers -------------------------------------------------------------------

    @staticmethod
    def _offer_fields(offer: dict[str, Any]) -> dict[str, Any]:
        """What an offer read from eBay says, as a create or update sends it."""
        return {name: offer[name] for name in _OFFER_FIELDS if name in offer}

    @staticmethod
    def _published(offer: dict[str, Any]) -> bool:
        """Whether the offer is a listing on eBay now."""
        return offer.get("status") == "PUBLISHED"

    @staticmethod
    def _item_number(offer: dict[str, Any]) -> str:
        """EBay's item number of a published offer; '' when there is none."""
        return str((offer.get("listing") or {}).get("listingId") or "")

    @staticmethod
    def _price(price: Decimal) -> dict[str, str]:
        """A price as eBay takes it."""
        return {"value": f"{price:.2f}", "currency": _CURRENCY}

    def _find_offer(self, sku: str) -> dict[str, Any] | None:
        """The fixed-price offer of this SKU, or None when eBay has none."""
        if not _SKU.fullmatch(sku):
            raise MarketplaceError("eBay SKU is malformed")
        try:
            page = self._call(
                "getOffers",
                "GET",
                f"{self._hosts.api}/sell/inventory/v1/offer",
                params={
                    "sku": sku,
                    "marketplace_id": MARKETPLACE,
                    "format": "FIXED_PRICE",
                },
            )
        except MarketplaceError as exc:
            if exc.status == 404:
                return None
            raise
        for offer in page.get("offers") or []:
            if offer.get("offerId"):
                found: dict[str, Any] = offer
                return found
        return None

    def _offer(self, sku: str) -> dict[str, Any]:
        """The offer of this SKU, which eBay must have."""
        offer = self._find_offer(sku)
        if offer is None:
            raise MarketplaceError(f"eBay has no listing {sku}; it was removed there")
        return offer

    def _revise(
        self,
        offer: dict[str, Any],
        *,
        price: Decimal | None = None,
        quantity: int | None = None,
    ) -> None:
        """Change an offer's price or quantity, listed or not.

        A live listing is changed in one call. One that is not up takes the
        whole offer again, and its item's own quantity beside it.
        """
        request: dict[str, Any] = {}
        if quantity is not None:
            request = {
                "sku": offer["sku"],
                "shipToLocationAvailability": {"quantity": quantity},
            }
        if self._published(offer):
            changed: dict[str, Any] = {"offerId": offer["offerId"]}
            if quantity is not None:
                changed["availableQuantity"] = quantity
            if price is not None:
                changed["price"] = self._price(price)
            request["offers"] = [changed]
        else:
            body = self._offer_fields(offer)
            if quantity is not None:
                body["availableQuantity"] = quantity
            if price is not None:
                body["pricingSummary"] = {"price": self._price(price)}
            self._call(
                "updateOffer",
                "PUT",
                f"{self._hosts.api}/sell/inventory/v1/offer/{offer['offerId']}",
                json_body=body,
            )
        if not request:
            return
        answer = self._call(
            "bulkUpdatePriceQuantity",
            "POST",
            f"{self._hosts.api}/sell/inventory/v1/bulk_update_price_quantity",
            json_body={"requests": [request]},
        )
        # One call may succeed in part (207): each part says how it went.
        for part in answer.get("responses") or []:
            status = int(part.get("statusCode") or 200)
            if status >= 400:
                raise MarketplaceError(
                    f"eBay bulkUpdatePriceQuantity failed: HTTP {status} "
                    f"{self._errors_text(part)}".rstrip(),
                    status=status,
                )

    # --- orders -------------------------------------------------------------------

    @staticmethod
    def _order(order: dict[str, Any]) -> RemoteOrder:
        """A RemoteOrder from one eBay Order.

        Its items are named by SKU, `RemoteListing.external_id`; a line
        without one is a listing made by hand, named by its item number. The
        discounts eBay reports are negative amounts. The tax is what eBay
        collected and remits itself.
        """
        status = str(order.get("orderPaymentStatus") or "")
        canceled = (order.get("cancelStatus") or {}).get("cancelState") == "CANCELED"
        listing_ids: list[str] = []
        tax = Decimal(0)
        for line in order.get("lineItems") or []:
            key = str(line.get("sku") or line.get("legacyItemId") or "")
            if key and key not in listing_ids:
                listing_ids.append(key)
            for each in line.get("ebayCollectAndRemitTaxes") or []:
                tax += _amount(each.get("amount"))
        costs = order.get("pricingSummary") or {}
        fee = order.get("totalMarketplaceFee")
        return RemoteOrder(
            external_order_id=str(order["orderId"]),
            status="CANCELED" if canceled else status,
            paid=status in _PAID,
            cancelled=canceled or status == "FULLY_REFUNDED",
            listing_ids=listing_ids,
            item_total=_amount(costs.get("priceSubtotal"))
            - abs(_amount(costs.get("priceDiscount"))),
            shipping=_amount(costs.get("deliveryCost"))
            - abs(_amount(costs.get("deliveryDiscount"))),
            tax=tax,
            fees=_amount(fee) if fee else None,
            updated_at=_when(order.get("lastModifiedDate")),
        )

    # --- what eBay asks of a category ---------------------------------------------

    def _policies(self, kind: str) -> list[tuple[str, str]]:
        """The seller's business policies of one kind, as (id, name) pairs."""
        answer = self._call(
            f"get{kind.capitalize()}Policies",
            "GET",
            f"{self._hosts.api}/sell/account/v1/{kind}_policy",
            params={"marketplace_id": MARKETPLACE},
        )
        return [
            (str(policy[f"{kind}PolicyId"]), str(policy.get("name") or ""))
            for policy in answer.get(f"{kind}Policies") or []
        ]

    def _condition_policy(self, category: str) -> dict[str, Any]:
        """Which conditions the category takes; empty when eBay lists none."""
        answer = self._call(
            "getItemConditionPolicies",
            "GET",
            f"{self._hosts.api}/sell/metadata/v1/marketplace/{MARKETPLACE}"
            "/get_item_condition_policies",
            params={"filter": f"categoryIds:{{{category}}}"},
        )
        for policy in answer.get("itemConditionPolicies") or []:
            if str(policy.get("categoryId")) == category:
                found: dict[str, Any] = policy
                return found
        return {}

    def _category_aspects(self, category: str) -> list[dict[str, Any]]:
        """The item specifics the category asks for or takes."""
        answer = self._call(
            "getItemAspectsForCategory",
            "GET",
            f"{self._tree_url()}/get_item_aspects_for_category",
            params={"category_id": category},
            app=True,
        )
        listed: list[dict[str, Any]] = answer.get("aspects") or []
        return listed

    def _tree_url(self) -> str:
        """The address of the US category tree."""
        root = f"{self._hosts.api}/commerce/taxonomy/v1"
        answer = self._call(
            "getDefaultCategoryTreeId",
            "GET",
            f"{root}/get_default_category_tree_id",
            params={"marketplace_id": MARKETPLACE},
            app=True,
        )
        tree = str(answer.get("categoryTreeId") or "")
        if not tree.isdigit():
            raise MarketplaceError("eBay did not name its category tree")
        return f"{root}/category_tree/{tree}"

    def _categories(self) -> list[tuple[int, str]]:
        """Every category that takes a listing, read once a day."""
        environment = self._config.ebay_env
        with _trees_lock:
            kept = _trees.get(environment)
        if kept is not None and self._now() - kept[0] < _TREE_LIFETIME:
            return kept[1]
        answer = self._call(
            "getCategoryTree", "GET", self._tree_url(), app=True, timeout=_TREE_TIMEOUT
        )
        leaves = _leaves(answer.get("rootCategoryNode") or {}, ())
        if not leaves:
            raise MarketplaceError("eBay answered with no categories")
        with _trees_lock:
            _trees[environment] = (self._now(), leaves)
        return leaves

    # --- tokens -------------------------------------------------------------------

    @property
    def _hosts(self) -> Hosts:
        """The addresses of the environment `EBAY_ENV` names."""
        return hosts(self._config.ebay_env)

    def _token(self, operation: str, form: dict[str, str]) -> dict[str, Any]:
        """Ask the token endpoint, as the app; `SignedOut` for a dead grant."""
        client, secret = self._config.ebay_client_id, self._config.ebay_client_secret
        if not client or not secret:
            raise MarketplaceError("EBAY_CLIENT_ID and EBAY_CLIENT_SECRET are not set")
        request = self._http.build_request(
            "POST", f"{self._hosts.api}/identity/v1/oauth2/token", data=form
        )
        authorize = httpx.BasicAuth(client, secret)
        request = next(authorize.auth_flow(request))
        response = self._send(request, operation)
        if (
            form["grant_type"] == "refresh_token"
            and response.status_code in (400, 401)
            and self._oauth_error(response) == "invalid_grant"
        ):
            raise SignedOut(
                "eBay refused the stored sign-in (invalid_grant); "
                "connect eBay again on the Marketplaces page"
            )
        self._check(response, operation)
        return self._json(response, operation)

    def _refresh(self) -> None:
        """Trade the refresh token for a new access token."""
        connection = self._connection
        try:
            data = self._token(
                "token refresh",
                {
                    "grant_type": "refresh_token",
                    "refresh_token": self._unseal(connection.refresh_token_enc or ""),
                    "scope": SCOPES,
                },
            )
        except SignedOut:
            connection.signed_out = True
            raise
        self._keep_tokens(data, "token refresh", new=False)

    def _application_token(self) -> str:
        """The app's own token, for calls that are not about the seller."""
        if self._app_token is None or self._app_token[1] <= self._now():
            data = self._token(
                "app sign-in", {"grant_type": "client_credentials", "scope": _API}
            )
            token = str(data.get("access_token") or "")
            if not token:
                raise MarketplaceError(
                    "eBay app sign-in answered without an access token"
                )
            self._secrets.add(token)
            lasts = timedelta(seconds=max(self._lifetime(data) - 60, 0))
            self._app_token = (token, self._now() + lasts)
        return self._app_token[0]

    # --- HTTP ---------------------------------------------------------------------

    def _call(
        self,
        operation: str,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        app: bool = False,
        refusable: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Call one operation; refresh once on a 401; errors raise MarketplaceError.

        With `app` the call carries the app's own token rather than the
        seller's. With `refusable`, a 4xx answer to this call itself (not
        401, 403 or 429) raises `Refused`.
        """

        def attempt(force_refresh: bool) -> httpx.Response:
            token = (
                self._application_token()
                if app
                else self._access_token(force_refresh=force_refresh)
            )
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Accept-Language": _LANGUAGE,
            }
            content: bytes | None = None
            if json_body is not None:
                content = json.dumps(json_body).encode()
                headers["Content-Type"] = "application/json"
                headers["Content-Language"] = _LANGUAGE
            request = self._http.build_request(
                method,
                url,
                params=params,
                files=files,
                content=content,
                headers=headers,
                timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
            )
            return self._send(request, operation)

        response = attempt(force_refresh=False)
        if response.status_code == 401 and not app:
            response = attempt(force_refresh=True)
        self._check(response, operation, refusable=refusable)
        return self._json(response, operation)

    @staticmethod
    def _oauth_error(response: httpx.Response) -> str:
        """The token endpoint's `error` word; '' when there is none."""
        try:
            data = response.json()
        except ValueError:
            return ""
        error = data.get("error") if isinstance(data, dict) else None
        return error if isinstance(error, str) else ""

    def _errors_text(self, data: dict[str, Any]) -> str:
        """The messages of eBay's `errors`, each once, safe and bounded."""
        messages: list[str] = []
        for error in data.get("errors") or []:
            if not isinstance(error, dict):
                continue
            message = str(error.get("longMessage") or error.get("message") or "")
            message = re.sub(r"<[^>]*>", " ", message)
            if message and message not in messages:
                messages.append(message)
        return self._short("; ".join(messages), limit=400)

    def _error_field(self, response: httpx.Response) -> str:
        """EBay's error messages, or the token endpoint's error word."""
        try:
            data = response.json()
        except ValueError:
            return ""
        if not isinstance(data, dict):
            return ""
        return self._errors_text(data) or self._short(self._oauth_error(response))
