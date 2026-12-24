# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An in-memory eBay sandbox behind `httpx.MockTransport`: no test reaches eBay.

`FakeEbay` answers the REST calls `app.marketplaces.ebay` makes, with the
field names of eBay's OpenAPI documents. It checks the host, the bearer token
(the seller's or the app's, whichever the call takes) and the language header
of every JSON body, and keeps each call in `requests`.

Every id it hands out, the condition descriptors' included, is made up: the
client must find each by its name.

Switches: `fail_next(operation, status, message)` refuses the next call of one
operation, `lose_next(operation)` does the work and then drops the
connection, `rate_limit_next` answers 429, `refuse_refresh` refuses the
refresh token and `refuse_zero_quantity` refuses a listing quantity of 0.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs

import httpx

CLIENT_ID = "FakeApp-ccweb-SBX-1"
CLIENT_SECRET = "SBX-fake-client-secret"
RUNAME = "Fake_Seller-FakeApp-ccweb-abcde"
USER_ID = "FakeUserId01"
USERNAME = "fakecoinseller"
COINS = 501
PAPER = 502
SETTINGS: dict[str, Any] = {
    "categories": {"coin": COINS},
    "fulfillment_policy_id": 61,
    "return_policy_id": 62,
    "payment_policy_id": 63,
    "postal_code": "06001",
}

_API = "api.sandbox.ebay.com"
_APIZ = "apiz.sandbox.ebay.com"
_APIM = "apim.sandbox.ebay.com"
_OFFER_REQUIRED = {
    "availableQuantity",
    "categoryId",
    "listingDescription",
    "listingPolicies",
    "merchantLocationKey",
    "pricingSummary",
}


def _descriptor(
    key: str, name: str, values: dict[str, str], *, required: bool = True
) -> dict[str, Any]:
    """An ItemConditionDescriptor whose values are id -> name."""
    constraint: dict[str, Any] = {"cardinality": "SINGLE"}
    if required:
        constraint["usage"] = "REQUIRED"
    return {
        "conditionDescriptorId": key,
        "conditionDescriptorName": name,
        "conditionDescriptorConstraint": constraint,
        "conditionDescriptorValues": [
            {
                "conditionDescriptorValueId": value,
                "conditionDescriptorValueName": label,
            }
            for value, label in values.items()
        ],
    }


COIN_CONDITIONS: dict[str, Any] = {
    "categoryId": str(COINS),
    "itemConditionRequired": True,
    "itemConditions": [
        {
            "conditionId": "2750",
            "conditionDescription": "Graded",
            "conditionDescriptors": [
                _descriptor("g", "Grader", {"g1": "PCGS", "g2": "NGC", "g9": "Other"}),
                _descriptor(
                    "l",
                    "Letter Grade",
                    {"l1": "MS/PR", "l2": "AU", "l3": "XF", "l4": "F", "l5": "VF"},
                ),
                _descriptor(
                    "n",
                    "Numerical Grade",
                    {str(1000 + n): str(n) for n in (12, 40, 58, 64, 65)},
                ),
                _descriptor("c", "Certification Number", {}, required=False),
            ],
        },
        {
            "conditionId": "4000",
            "conditionDescription": "Ungraded",
            "conditionDescriptors": [
                _descriptor(
                    "u",
                    "Coin Condition",
                    {
                        "u1": "Uncirculated",
                        "u2": "Extremely Fine to About Uncirculated",
                        "u3": "Fine to Very Fine",
                        "u4": "Below Fine",
                    },
                )
            ],
        },
    ],
}


@dataclass
class FakeOffer:
    """One offer as the fake keeps it; a listing while it has a number."""

    offer_id: str
    sku: str
    fields: dict[str, Any]
    listing_id: str | None = None
    #: The ended listing eBay goes on calling PUBLISHED, where it does.
    stuck: str | None = None

    @property
    def price(self) -> str:
        """The price now, as eBay writes it."""
        value: str = self.fields["pricingSummary"]["price"]["value"]
        return value

    @property
    def quantity(self) -> int:
        """The quantity on offer now."""
        quantity: int = self.fields["availableQuantity"]
        return quantity


class FakeEbay:
    """An in-memory eBay seller and the APIs ccweb calls."""

    def __init__(self) -> None:
        """Start with valid tokens, one policy of each kind and no listings."""
        self.access_token = "fake-ebay-access-1"
        self.refresh_token = "fake-ebay-refresh-1"
        self.app_token = "fake-ebay-app-token"
        self.refresh_count = 0
        self.refuse_refresh = False
        self.refuse_zero_quantity = False
        #: Keep calling a withdrawn offer PUBLISHED, as eBay has been seen to.
        self.stuck_on_withdraw = False
        self.items: dict[str, dict[str, Any]] = {}
        self.offers: dict[str, FakeOffer] = {}
        self.locations: dict[str, dict[str, Any]] = {}
        self.photos: list[bytes] = []
        self.orders: list[dict[str, Any]] = []
        self.conditions = [COIN_CONDITIONS]
        self.aspects: list[dict[str, Any]] = [
            {
                "localizedAspectName": "Year",
                "aspectConstraint": {
                    "aspectRequired": False,
                    "aspectMode": "FREE_TEXT",
                },
            }
        ]
        #: Each call: its operation, query and body.
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self._codes: set[str] = set()
        self._failures: dict[str, list[tuple[int, str]]] = {}
        self._lost: set[str] = set()
        self._rate_limit: float | None = None
        self._next_id = 7000

    # --- switches ---------------------------------------------------------

    @property
    def transport(self) -> httpx.MockTransport:
        """The transport to hand to `EbayClient`."""
        return httpx.MockTransport(self.handle)

    def fail_next(
        self, operation: str, status: int = 400, message: str = "refused"
    ) -> None:
        """Refuse the next call of `operation`."""
        self._failures.setdefault(operation, []).append((status, message))

    def lose_next(self, operation: str) -> None:
        """Do the next call of `operation`, but lose its answer."""
        self._lost.add(operation)

    def rate_limit_next(self, retry_after: float = 7) -> None:
        """Answer the next call 429 with this `retry-after`."""
        self._rate_limit = retry_after

    def operations(self) -> list[str]:
        """The operations called so far, in order."""
        return [operation for operation, _query, _body in self.requests]

    def authorize(self) -> str:
        """The seller approves the app: a one-time code."""
        code = f"v^1.1#fake-code-{len(self._codes) + 1}"
        self._codes.add(code)
        return code

    def only_offer(self) -> FakeOffer:
        """The one offer there is."""
        [offer] = self.offers.values()
        return offer

    # --- routing ----------------------------------------------------------

    _ROUTES: tuple[tuple[str, str, str, str], ...] = (
        ("POST", _API, r"/identity/v1/oauth2/token", "token"),
        ("GET", _APIZ, r"/commerce/identity/v1/user/", "user"),
        ("PUT", _API, r"/sell/inventory/v1/inventory_item/(\w+)", "put_item"),
        ("DELETE", _API, r"/sell/inventory/v1/inventory_item/(\w+)", "delete_item"),
        ("POST", _API, r"/sell/inventory/v1/location/([\w-]+)", "create_location"),
        ("GET", _API, r"/sell/inventory/v1/offer", "get_offers"),
        ("POST", _API, r"/sell/inventory/v1/offer", "create_offer"),
        ("PUT", _API, r"/sell/inventory/v1/offer/(\w+)", "update_offer"),
        ("DELETE", _API, r"/sell/inventory/v1/offer/(\w+)", "delete_offer"),
        ("POST", _API, r"/sell/inventory/v1/offer/(\w+)/publish", "publish"),
        ("POST", _API, r"/sell/inventory/v1/offer/(\w+)/withdraw", "withdraw"),
        ("POST", _API, r"/sell/inventory/v1/bulk_update_price_quantity", "bulk"),
        (
            "POST",
            _APIM,
            r"/commerce/media/v1_beta/image/create_image_from_file",
            "upload",
        ),
        ("GET", _API, r"/sell/account/v1/(\w+)_policy", "policies"),
        ("GET", _API, r"/sell/fulfillment/v1/order", "get_orders"),
        (
            "GET",
            _API,
            r"/sell/metadata/v1/marketplace/EBAY_US/get_item_condition_policies",
            "conditions",
        ),
        (
            "GET",
            _API,
            r"/commerce/taxonomy/v1/get_default_category_tree_id",
            "default_tree",
        ),
        ("GET", _API, r"/commerce/taxonomy/v1/category_tree/0", "tree"),
        (
            "GET",
            _API,
            r"/commerce/taxonomy/v1/category_tree/0/get_item_aspects_for_category",
            "aspects",
        ),
    )
    #: The calls about eBay itself, which carry the app's own token.
    _APP = frozenset({"default_tree", "tree", "aspects"})

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as eBay would."""
        operation, args = self._route(request)
        self.requests.append((operation, dict(request.url.params), request.content))
        if self._rate_limit is not None:
            wait, self._rate_limit = self._rate_limit, None
            return httpx.Response(429, headers={"retry-after": str(int(wait))})
        queued = self._failures.get(operation)
        if queued:
            status, message = queued.pop(0)
            return self._error(status, message)
        if operation != "token":
            token = self.app_token if operation in self._APP else self.access_token
            if request.headers.get("authorization") != f"Bearer {token}":
                return self._error(401, "Invalid access token")
        if request.headers.get("content-type") == "application/json":
            assert request.headers["content-language"] == "en-US"
        handler: Callable[..., httpx.Response] = getattr(self, f"_{operation}")
        response = handler(request, *args)
        if operation in self._lost:
            self._lost.discard(operation)
            raise httpx.ReadTimeout("the answer was lost", request=request)
        return response

    def _route(self, request: httpx.Request) -> tuple[str, tuple[str, ...]]:
        """The operation and path parameters of a request."""
        for method, host, pattern, operation in self._ROUTES:
            match = re.fullmatch(pattern, request.url.path)
            if method == request.method and host == request.url.host and match:
                return operation, match.groups()
        raise AssertionError(f"no fake for {request.method} {request.url}")

    @staticmethod
    def _error(status: int, message: str) -> httpx.Response:
        """An eBay error answer."""
        return httpx.Response(
            status, json={"errors": [{"errorId": 25001, "message": message}]}
        )

    def _new_id(self) -> str:
        """The next id eBay gives out."""
        self._next_id += 1
        return str(self._next_id)

    # --- sign-in ----------------------------------------------------------

    def _token(self, request: httpx.Request) -> httpx.Response:
        """The three grants, each proved by the app's id and secret."""
        proof = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if request.headers.get("authorization") != f"Basic {proof}":
            return httpx.Response(401, json={"error": "invalid_client"})
        form = {
            key: values[0] for key, values in parse_qs(request.content.decode()).items()
        }
        grant = form["grant_type"]
        if grant == "client_credentials":
            return httpx.Response(
                200, json={"access_token": self.app_token, "expires_in": 7200}
            )
        if grant == "refresh_token":
            if self.refuse_refresh or form["refresh_token"] != self.refresh_token:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.refresh_count += 1
            self.access_token = f"fake-ebay-access-{self.refresh_count + 1}"
            # eBay does not send the refresh token again.
            return httpx.Response(
                200, json={"access_token": self.access_token, "expires_in": 7200}
            )
        assert grant == "authorization_code"
        if form["code"] not in self._codes or form["redirect_uri"] != RUNAME:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self._codes.discard(form["code"])
        self.access_token = "fake-ebay-signed-in-access"
        self.refresh_token = "fake-ebay-signed-in-refresh"
        return httpx.Response(
            200,
            json={
                "access_token": self.access_token,
                "expires_in": 7200,
                "refresh_token": self.refresh_token,
                "refresh_token_expires_in": 47304000,
            },
        )

    def _user(self, _request: httpx.Request) -> httpx.Response:
        """Who signed in."""
        return httpx.Response(200, json={"userId": USER_ID, "username": USERNAME})

    # --- listings ---------------------------------------------------------

    def _put_item(self, request: httpx.Request, sku: str) -> httpx.Response:
        """Create or replace an inventory item."""
        self.items[sku] = json.loads(request.content)
        return httpx.Response(204)

    def _delete_item(self, _request: httpx.Request, sku: str) -> httpx.Response:
        """Delete an inventory item and its offers."""
        if self.items.pop(sku, None) is None:
            return self._error(404, "no such item")
        self.offers = {k: v for k, v in self.offers.items() if v.sku != sku}
        return httpx.Response(204)

    def _create_location(self, request: httpx.Request, key: str) -> httpx.Response:
        """Make an inventory location, once."""
        if key in self.locations:
            return self._error(409, "merchantLocationKey already exists")
        self.locations[key] = json.loads(request.content)
        return httpx.Response(204)

    def _get_offers(self, request: httpx.Request) -> httpx.Response:
        """The offers of one SKU; 404 when there is none."""
        found = [o for o in self.offers.values() if o.sku == request.url.params["sku"]]
        if not found:
            return self._error(404, "This Offer is not available.")
        return httpx.Response(
            200, json={"offers": [self._offer_json(o) for o in found]}
        )

    @staticmethod
    def _offer_json(offer: FakeOffer) -> dict[str, Any]:
        """An offer as eBay answers it."""
        shown = offer.listing_id or offer.stuck
        body = {
            **offer.fields,
            "offerId": offer.offer_id,
            "sku": offer.sku,
            "status": "PUBLISHED" if shown else "UNPUBLISHED",
        }
        if shown:
            body["listing"] = {"listingId": shown, "listingStatus": "ACTIVE"}
        return body

    def _create_offer(self, request: httpx.Request) -> httpx.Response:
        """Make an unpublished offer, one per SKU."""
        body = json.loads(request.content)
        sku = body.pop("sku")
        assert body.pop("marketplaceId") == "EBAY_US"
        assert body.pop("format") == "FIXED_PRICE"
        if any(offer.sku == sku for offer in self.offers.values()):
            return self._error(400, "Offer entity already exists.")
        offer = FakeOffer(self._new_id(), sku, body)
        self.offers[offer.offer_id] = offer
        return httpx.Response(201, json={"offerId": offer.offer_id})

    def _update_offer(self, request: httpx.Request, offer_id: str) -> httpx.Response:
        """Replace an offer whole."""
        self.offers[offer_id].fields = json.loads(request.content)
        return httpx.Response(200, json={"offerId": offer_id})

    def _delete_offer(self, _request: httpx.Request, offer_id: str) -> httpx.Response:
        """Delete an offer, freeing its SKU for another."""
        del self.offers[offer_id]
        return httpx.Response(204)

    def _publish(self, _request: httpx.Request, offer_id: str) -> httpx.Response:
        """Turn an offer into a listing with a new item number."""
        offer = self.offers[offer_id]
        if offer.stuck:
            return httpx.Response(200, json={"listingId": offer.stuck})
        assert offer.fields.keys() >= _OFFER_REQUIRED, offer.fields.keys()
        assert offer.fields["merchantLocationKey"] in self.locations
        item = self.items[offer.sku]
        stock = item["availability"]["shipToLocationAvailability"]["quantity"]
        if min(offer.quantity, stock) < 1:
            return self._error(400, "Available quantity must be 1 or more.")
        offer.listing_id = f"1100{self._new_id()}"
        return httpx.Response(200, json={"listingId": offer.listing_id})

    def _withdraw(self, _request: httpx.Request, offer_id: str) -> httpx.Response:
        """End a listing; the offer stays, unpublished."""
        offer = self.offers[offer_id]
        if offer.listing_id is None:
            return self._error(400, "The offer is not published.")
        ended, offer.listing_id = offer.listing_id, None
        if self.stuck_on_withdraw:
            offer.stuck = ended
        return httpx.Response(200, json={"listingId": ended})

    def _bulk(self, request: httpx.Request) -> httpx.Response:
        """Change a live offer's price or quantity, and its item's stock."""
        [change] = json.loads(request.content)["requests"]
        offers = change.get("offers") or []
        stock = change.get("shipToLocationAvailability")
        if self.refuse_zero_quantity and stock and stock["quantity"] == 0:
            return httpx.Response(
                207,
                json={
                    "responses": [
                        {
                            "statusCode": 400,
                            "errors": [{"message": "Invalid quantity."}],
                        }
                    ]
                },
            )
        for each in offers:
            offer = self.offers[each["offerId"]]
            assert offer.listing_id or offer.stuck, (
                "only a published offer is changed in bulk"
            )
            if "availableQuantity" in each:
                offer.fields["availableQuantity"] = each["availableQuantity"]
            if "price" in each:
                offer.fields["pricingSummary"] = {"price": each["price"]}
        if stock:
            self.items[change["sku"]]["availability"] = {
                "shipToLocationAvailability": stock
            }
        return httpx.Response(200, json={"responses": [{"statusCode": 200}]})

    def _upload(self, request: httpx.Request) -> httpx.Response:
        """Take one photograph, sent as the form's `image`."""
        assert b'name="image"' in request.content
        self.photos.append(request.content)
        return httpx.Response(
            201, json={"imageUrl": f"https://i.ebayimg.test/{len(self.photos)}.jpg"}
        )

    # --- what there is to choose from -------------------------------------

    def _policies(self, _request: httpx.Request, kind: str) -> httpx.Response:
        """The seller's one business policy of this kind."""
        ids = {"fulfillment": "61", "return": "62", "payment": "63"}
        return httpx.Response(
            200,
            json={
                f"{kind}Policies": [
                    {f"{kind}PolicyId": ids[kind], "name": f"My {kind} policy"}
                ]
            },
        )

    def _conditions(self, _request: httpx.Request) -> httpx.Response:
        """The conditions each category takes."""
        return httpx.Response(200, json={"itemConditionPolicies": self.conditions})

    def _aspects(self, _request: httpx.Request) -> httpx.Response:
        """The item specifics of a category."""
        return httpx.Response(200, json={"aspects": self.aspects})

    def _default_tree(self, _request: httpx.Request) -> httpx.Response:
        """The US category tree's id."""
        return httpx.Response(200, json={"categoryTreeId": "0"})

    def _tree(self, _request: httpx.Request) -> httpx.Response:
        """A small category tree: only its leaves take a listing."""

        def node(key: int, name: str, *children: dict[str, Any]) -> dict[str, Any]:
            made: dict[str, Any] = {
                "category": {"categoryId": str(key), "categoryName": name}
            }
            if children:
                made["childCategoryTreeNodes"] = list(children)
            else:
                made["leafCategoryTreeNode"] = True
            return made

        money = node(
            500,
            "Coins & Paper Money",
            node(COINS, "Morgan Dollars"),
            node(PAPER, "Paper Money: US"),
        )
        return httpx.Response(
            200,
            json={
                "categoryTreeId": "0",
                "rootCategoryNode": node(0, "Root", money, node(900, "Toys")),
            },
        )

    # --- orders -----------------------------------------------------------

    def _get_orders(self, request: httpx.Request) -> httpx.Response:
        """One page of the orders."""
        offset, limit = (int(request.url.params[k]) for k in ("offset", "limit"))
        return httpx.Response(
            200,
            json={
                "orders": self.orders[offset : offset + limit],
                "total": len(self.orders),
            },
        )


def usd(value: str) -> dict[str, str]:
    """An eBay Amount in dollars."""
    return {"value": value, "currency": "USD"}


def order(order_id: str, sku: str | None, **changes: object) -> dict[str, Any]:
    """A paid eBay Order for one item, in eBay's field names."""
    line: dict[str, Any] = {
        "legacyItemId": "110099",
        "ebayCollectAndRemitTaxes": [{"amount": usd("8.79"), "taxType": "STATE"}],
    }
    if sku:
        line["sku"] = sku
    made: dict[str, Any] = {
        "orderId": order_id,
        "orderPaymentStatus": "PAID",
        "lastModifiedDate": "2026-12-20T15:00:00.000Z",
        "cancelStatus": {"cancelState": "NONE_REQUESTED"},
        "buyer": {"username": "private-buyer"},
        "lineItems": [line],
        "pricingSummary": {
            "priceSubtotal": usd("125.50"),
            "deliveryCost": usd("5.00"),
            "deliveryDiscount": usd("-1.00"),
        },
        "totalMarketplaceFee": usd("17.25"),
    }
    made.update(changes)
    return made
