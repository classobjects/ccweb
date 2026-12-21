# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An in-memory Etsy behind `httpx.MockTransport`, so no test reaches Etsy.

`FakeEtsy` answers the Open API v3 calls `app.marketplaces.etsy` makes, with
the field names of Etsy's OpenAPI document: the token endpoint, draft
listings, images, listing updates, inventory, receipts, the shop's shipping
profiles, return policies and processing profiles, and the seller taxonomy.
It checks the `x-api-key` header and the bearer token on every call and keeps
each request in `requests`.

Switches: `fail_next(operation, status, error)` refuses the next call of one
operation, `rate_limit_next(retry_after)` answers the next call 429,
`refuse_refresh` makes the token endpoint refuse the refresh token, and
`refuse_zero_quantity` makes the inventory refuse a quantity of 0.

Signing in: `authorize(challenge, redirect_uri)` is the seller approving the
app on Etsy's consent page; it returns the one-time code the token endpoint
trades, with the matching PKCE verifier, for new tokens. `getMe` and
`getShop` then name the seller's shop.
"""

from __future__ import annotations

import base64
import email.parser
import email.policy
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs

import httpx
from app.marketplaces.base import MarketplaceClient, RateLimited
from app.models import MarketplaceConnection

API_KEY = "fake-keystring"
SHARED_SECRET = "fake-shared-secret-value"
SHOP_ID = 5550001
SHOP_NAME = "FakeCoinShop"
USER_ID = 777

_CREATE_REQUIRED = (
    "quantity",
    "title",
    "description",
    "price",
    "who_made",
    "when_made",
    "taxonomy_id",
)
_OFFERING_KEYS = {"price", "quantity", "is_enabled", "readiness_state_id"}
_PRODUCT_KEYS = {"sku", "property_values", "offerings"}
_INVENTORY_KEYS = {
    "products",
    "price_on_property",
    "quantity_on_property",
    "sku_on_property",
    "readiness_state_on_property",
}


def _snake(operation: str) -> str:
    """The method name part for an Etsy operationId."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", operation).lower()


def no_marketplace(connection: MarketplaceConnection) -> MarketplaceClient:
    """A `sync.ClientFor` for a test with no marketplace: any send fails it."""
    raise AssertionError(f"no marketplace in this test ({connection.provider})")


def hold_sends(connection: MarketplaceConnection) -> MarketplaceClient:
    """A `sync.ClientFor` whose marketplace asks ccweb to wait.

    Nothing is sent and every listing stays as its route left it: for a
    test of what a route marks pending, not of the send that follows.
    """
    raise RateLimited(f"{connection.provider} held by the test", retry_after=60)


def unreachable_transport() -> httpx.MockTransport:
    """A transport that answers nothing, as a network with no Etsy on it."""

    def refuse(request: httpx.Request) -> httpx.Response:
        """Fail like a connection that cannot be made."""
        raise httpx.ConnectError("no network in the tests", request=request)

    return httpx.MockTransport(refuse)


def money(value: Decimal | str) -> dict[str, Any]:
    """An Etsy Money object for `value` in USD, divisor 100."""
    cents = int(Decimal(value) * 100)
    return {"amount": cents, "divisor": 100, "currency_code": "USD"}


@dataclass
class FakeListing:
    """One listing as the fake keeps it."""

    listing_id: int
    fields: dict[str, Any]
    price: Decimal
    quantity: int
    state: str = "draft"
    images: list[tuple[int, bytes]] = field(default_factory=list)
    renewals: int = 0
    readiness_state_id: int | None = None


@dataclass
class _Failure:
    """A refusal queued for the next call of one operation."""

    status: int
    error: str


class FakeEtsy:
    """An in-memory Etsy shop and its Open API."""

    def __init__(self) -> None:
        """Start with one shop, valid tokens and no listings or receipts."""
        self.access_token = f"{USER_ID}.access-token-1"
        self.refresh_token = f"{USER_ID}.refresh-token-1"
        self.refresh_count = 0
        self.refuse_refresh = False
        self.refuse_zero_quantity = False
        self.listings: dict[int, FakeListing] = {}
        self.receipts: list[dict[str, Any]] = []
        self.requests: list[tuple[str, str, str]] = []
        self.queries: list[dict[str, str]] = []
        self.shipping_profiles = [
            {
                "shipping_profile_id": 11,
                "title": "Coins, first class",
                "is_deleted": False,
            },
            {"shipping_profile_id": 12, "title": "Old profile", "is_deleted": True},
        ]
        self.return_policies = [
            {
                "return_policy_id": 21,
                "shop_id": SHOP_ID,
                "accepts_returns": True,
                "accepts_exchanges": False,
                "return_deadline": 30,
            },
            {
                "return_policy_id": 22,
                "shop_id": SHOP_ID,
                "accepts_returns": False,
                "accepts_exchanges": False,
                "return_deadline": None,
            },
        ]
        self.readiness_states = [
            {
                "shop_id": SHOP_ID,
                "readiness_state_id": 31,
                "readiness_state": "ready_to_ship",
                "min_processing_days": 1,
                "max_processing_days": 2,
                "processing_days_display_label": "1-2 days",
            }
        ]
        self.taxonomy: list[dict[str, Any]] = [
            {
                "id": 1,
                "level": 0,
                "name": "Collectibles",
                "parent_id": None,
                "children": [
                    {
                        "id": 2,
                        "level": 1,
                        "name": "Coins & Money",
                        "parent_id": 1,
                        "children": [
                            {
                                "id": 3,
                                "level": 2,
                                "name": "Coins",
                                "parent_id": 2,
                                "children": [],
                            },
                            {
                                "id": 4,
                                "level": 2,
                                "name": "Paper Money",
                                "parent_id": 2,
                                "children": [],
                            },
                        ],
                    }
                ],
            },
            {"id": 9, "level": 0, "name": "Toys", "parent_id": None, "children": []},
        ]
        self._next_listing = 900000001
        self._failures: dict[str, list[_Failure]] = {}
        self._rate_limit: float | None = None
        # One-time codes: code -> (PKCE challenge, redirect URI).
        self._codes: dict[str, tuple[str, str]] = {}
        self._issued = 0

    # --- switches ---------------------------------------------------------

    @property
    def transport(self) -> httpx.MockTransport:
        """The transport to hand to `EtsyClient`."""
        return httpx.MockTransport(self.handle)

    def fail_next(
        self, operation: str, status: int = 400, error: str = "refused"
    ) -> None:
        """Refuse the next call of `operation` (an Etsy operationId)."""
        self._failures.setdefault(operation, []).append(_Failure(status, error))

    def rate_limit_next(self, retry_after: float = 7) -> None:
        """Answer the next call 429 with this `retry-after`."""
        self._rate_limit = retry_after

    def operations(self) -> list[str]:
        """The operationIds called so far, in order."""
        return [operation for operation, _path, _body in self.requests]

    def add_receipt(self, receipt: dict[str, Any]) -> None:
        """Add a ShopReceipt (Etsy's field names) to the shop."""
        self.receipts.append(receipt)

    def authorize(self, challenge: str, redirect_uri: str) -> str:
        """The seller approves the app: a one-time code for this challenge."""
        self._issued += 1
        code = f"fake-auth-code-{self._issued}"
        self._codes[code] = (challenge, redirect_uri)
        return code

    # --- routing ----------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer one request as Etsy would."""
        operation, params = self._route(request)
        self.requests.append(
            (operation, request.url.path, request.content.decode("latin-1"))
        )
        self.queries.append(dict(request.url.params))
        if self._rate_limit is not None:
            wait, self._rate_limit = self._rate_limit, None
            return httpx.Response(
                429, headers={"retry-after": str(int(wait))}, json={"error": "Too many"}
            )
        if request.headers.get("x-api-key") != f"{API_KEY}:{SHARED_SECRET}":
            return httpx.Response(403, json={"error": "Invalid API key"})
        queued = self._failures.get(operation)
        if queued:
            failure = queued.pop(0)
            return httpx.Response(failure.status, json={"error": failure.error})
        if operation == "token":
            return self._token(request)
        bearer = request.headers.get("authorization")
        if (
            operation != "getSellerTaxonomyNodes"
            and bearer != f"Bearer {self.access_token}"
        ):
            return httpx.Response(401, json={"error": "invalid_token"})
        handler = getattr(self, "_op_" + _snake(operation))
        response: httpx.Response = handler(request, *params)
        return response

    _ROUTES: tuple[tuple[str, str, str], ...] = (
        ("POST", r"/v3/public/oauth/token", "token"),
        ("POST", r"/v3/application/shops/(\d+)/listings", "createDraftListing"),
        (
            "POST",
            r"/v3/application/shops/(\d+)/listings/(\d+)/images",
            "uploadListingImage",
        ),
        ("PATCH", r"/v3/application/shops/(\d+)/listings/(\d+)", "updateListing"),
        ("GET", r"/v3/application/listings/(\d+)", "getListing"),
        ("DELETE", r"/v3/application/listings/(\d+)", "deleteListing"),
        ("GET", r"/v3/application/listings/(\d+)/inventory", "getListingInventory"),
        ("PUT", r"/v3/application/listings/(\d+)/inventory", "updateListingInventory"),
        ("GET", r"/v3/application/shops/(\d+)/receipts", "getShopReceipts"),
        (
            "GET",
            r"/v3/application/shops/(\d+)/shipping-profiles",
            "getShopShippingProfiles",
        ),
        (
            "GET",
            r"/v3/application/shops/(\d+)/policies/return",
            "getShopReturnPolicies",
        ),
        (
            "GET",
            r"/v3/application/shops/(\d+)/readiness-state-definitions",
            "getShopReadinessStateDefinitions",
        ),
        ("GET", r"/v3/application/seller-taxonomy/nodes", "getSellerTaxonomyNodes"),
        ("GET", r"/v3/application/users/me", "getMe"),
        ("GET", r"/v3/application/shops/(\d+)", "getShop"),
    )

    def _route(self, request: httpx.Request) -> tuple[str, tuple[int, ...]]:
        """The operationId and integer path parameters of a request."""
        assert request.url.host == "openapi.etsy.com", request.url.host
        for method, pattern, operation in self._ROUTES:
            match = re.fullmatch(pattern, request.url.path)
            if method == request.method and match:
                return operation, tuple(int(group) for group in match.groups())
        raise AssertionError(f"no fake for {request.method} {request.url.path}")

    @staticmethod
    def _form(request: httpx.Request) -> dict[str, str]:
        """A form-encoded body as single values."""
        assert request.headers["content-type"].startswith(
            "application/x-www-form-urlencoded"
        )
        parsed = parse_qs(request.content.decode(), keep_blank_values=True)
        return {key: values[-1] for key, values in parsed.items()}

    @staticmethod
    def _multipart(request: httpx.Request) -> dict[str, bytes]:
        """A multipart body as name -> bytes."""
        header = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
        message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            header + request.content
        )
        parts: dict[str, bytes] = {}
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            payload = part.get_payload(decode=True)
            assert isinstance(name, str) and isinstance(payload, bytes)
            parts[name] = payload
        return parts

    def _shop(self, shop_id: int) -> httpx.Response | None:
        """A 404 for any shop but this one."""
        if shop_id != SHOP_ID:
            return httpx.Response(404, json={"error": "shop not found"})
        return None

    def _listing(self, listing_id: int) -> FakeListing | httpx.Response:
        """The listing, or a 404."""
        found = self.listings.get(listing_id)
        if found is None:
            return httpx.Response(404, json={"error": "listing not found"})
        return found

    def _listing_json(self, listing: FakeListing) -> dict[str, Any]:
        """A ShopListing for one listing."""
        return {
            **listing.fields,
            "listing_id": listing.listing_id,
            "shop_id": SHOP_ID,
            "user_id": USER_ID,
            "state": listing.state,
            "quantity": listing.quantity,
            "price": money(listing.price),
            "url": f"https://www.etsy.com/listing/{listing.listing_id}/fake",
        }

    # --- operations -------------------------------------------------------

    def _token(self, request: httpx.Request) -> httpx.Response:
        """The authorization_code and refresh_token grants."""
        form = self._form(request)
        if form.get("client_id") != API_KEY:
            return httpx.Response(400, json={"error": "invalid_request"})
        if form.get("grant_type") == "authorization_code":
            return self._code_grant(form)
        if form.get("grant_type") != "refresh_token":
            return httpx.Response(400, json={"error": "invalid_request"})
        if self.refuse_refresh or form.get("refresh_token") != self.refresh_token:
            return httpx.Response(
                400,
                json={
                    "error": "invalid_grant",
                    "error_description": f"{form.get('refresh_token')} is invalid",
                },
            )
        self.refresh_count += 1
        self.access_token = f"{USER_ID}.access-token-{self.refresh_count + 1}"
        self.refresh_token = f"{USER_ID}.refresh-token-{self.refresh_count + 1}"
        return self._tokens()

    def _code_grant(self, form: dict[str, str]) -> httpx.Response:
        """Trade a one-time code and its PKCE verifier for new tokens."""
        found = self._codes.pop(form.get("code", ""), None)
        if found is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        challenge, redirect_uri = found
        verifier = form.get("code_verifier", "")
        made = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        if made != challenge or form.get("redirect_uri") != redirect_uri:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.access_token = f"{USER_ID}.signed-in-access-{self._issued}"
        self.refresh_token = f"{USER_ID}.signed-in-refresh-{self._issued}"
        return self._tokens()

    def _tokens(self) -> httpx.Response:
        """The token endpoint's answer with the current tokens."""
        return httpx.Response(
            200,
            json={
                "access_token": self.access_token,
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": self.refresh_token,
            },
        )

    def _op_get_me(self, request: httpx.Request) -> httpx.Response:
        """Answer getMe: the signed-in seller and their shop."""
        return httpx.Response(200, json={"user_id": USER_ID, "shop_id": SHOP_ID})

    def _op_get_shop(self, request: httpx.Request, shop_id: int) -> httpx.Response:
        """Answer getShop."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        return httpx.Response(
            200,
            json={"shop_id": SHOP_ID, "shop_name": SHOP_NAME, "user_id": USER_ID},
        )

    def _op_create_draft_listing(
        self, request: httpx.Request, shop_id: int
    ) -> httpx.Response:
        """Answer createDraftListing."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        form = self._form(request)
        absent = [name for name in _CREATE_REQUIRED if not form.get(name)]
        if absent:
            return httpx.Response(400, json={"error": f"missing {', '.join(absent)}"})
        listing = FakeListing(
            listing_id=self._next_listing,
            fields={
                key: value
                for key, value in form.items()
                if key not in ("price", "quantity")
            },
            price=Decimal(form["price"]),
            quantity=int(form["quantity"]),
            readiness_state_id=int(form["readiness_state_id"])
            if form.get("readiness_state_id")
            else None,
        )
        self._next_listing += 1
        self.listings[listing.listing_id] = listing
        return httpx.Response(201, json=self._listing_json(listing))

    def _op_upload_listing_image(
        self, request: httpx.Request, shop_id: int, listing_id: int
    ) -> httpx.Response:
        """Answer uploadListingImage."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        parts = self._multipart(request)
        rank = int(parts.get("rank", b"1"))
        listing.images.append((rank, parts["image"]))
        image_id = 100 * listing_id + len(listing.images)
        return httpx.Response(
            201,
            json={"listing_id": listing_id, "listing_image_id": image_id, "rank": rank},
        )

    def _op_update_listing(
        self, request: httpx.Request, shop_id: int, listing_id: int
    ) -> httpx.Response:
        """Answer updateListing: `state` active or inactive."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        form = self._form(request)
        state = form.get("state")
        if state == "active":
            if listing.state == "draft" and not listing.images:
                return httpx.Response(400, json={"error": "a listing needs an image"})
            if listing.state == "sold_out":
                # Etsy: activating a sold-out listing sets quantity 1 and renews it.
                listing.quantity = 1
                listing.renewals += 1
            listing.state = "active"
        elif state == "inactive":
            listing.state = "inactive"
        elif state is not None:
            return httpx.Response(400, json={"error": f"bad state {state}"})
        return httpx.Response(200, json=self._listing_json(listing))

    def _op_get_listing(
        self, request: httpx.Request, listing_id: int
    ) -> httpx.Response:
        """Answer getListing."""
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        return httpx.Response(200, json=self._listing_json(listing))

    def _op_delete_listing(
        self, request: httpx.Request, listing_id: int
    ) -> httpx.Response:
        """Answer deleteListing: 204 and the listing is gone."""
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        del self.listings[listing_id]
        return httpx.Response(204)

    def _op_get_listing_inventory(
        self, request: httpx.Request, listing_id: int
    ) -> httpx.Response:
        """Answer getListingInventory: one product with one offering."""
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        return httpx.Response(
            200,
            json={
                "products": [
                    {
                        "product_id": 10 * listing_id,
                        "sku": "",
                        "is_deleted": False,
                        "offerings": [
                            {
                                "offering_id": 20 * listing_id,
                                "quantity": listing.quantity,
                                "is_enabled": True,
                                "is_deleted": False,
                                "price": money(listing.price),
                                # Etsy returns it only for an active listing.
                                "readiness_state_id": listing.readiness_state_id
                                if listing.state == "active"
                                else None,
                            }
                        ],
                        "property_values": [],
                    }
                ],
                "price_on_property": [],
                "quantity_on_property": [],
                "sku_on_property": [],
                "readiness_state_on_property": [],
            },
        )

    def _op_update_listing_inventory(
        self, request: httpx.Request, listing_id: int
    ) -> httpx.Response:
        """Answer updateListingInventory, refusing fields Etsy's schema lacks."""
        listing = self._listing(listing_id)
        if isinstance(listing, httpx.Response):
            return listing
        assert request.headers["content-type"].startswith("application/json")
        body = json.loads(request.content)
        unknown = set(body) - _INVENTORY_KEYS
        products = body.get("products")
        if unknown or not isinstance(products, list) or len(products) != 1:
            return httpx.Response(
                400, json={"error": f"bad inventory {sorted(unknown)}"}
            )
        product = products[0]
        offerings = product.get("offerings")
        if (
            set(product) - _PRODUCT_KEYS
            or not isinstance(offerings, list)
            or len(offerings) != 1
        ):
            return httpx.Response(400, json={"error": "bad product"})
        offering = offerings[0]
        if set(offering) - _OFFERING_KEYS or not isinstance(
            offering.get("price"), int | float
        ):
            return httpx.Response(400, json={"error": "bad offering"})
        if not isinstance(offering.get("readiness_state_id"), int):
            return httpx.Response(400, json={"error": "readiness_state_id is required"})
        if self.refuse_zero_quantity and int(offering["quantity"]) == 0:
            return httpx.Response(
                400, json={"error": "Offering quantity must be greater than 0"}
            )
        listing.readiness_state_id = offering["readiness_state_id"]
        listing.price = Decimal(str(offering["price"]))
        listing.quantity = int(offering["quantity"])
        if listing.quantity == 0 and listing.state == "active":
            listing.state = "sold_out"
        return httpx.Response(200, json=body)

    def _op_get_shop_receipts(
        self, request: httpx.Request, shop_id: int
    ) -> httpx.Response:
        """Answer getShopReceipts: was_paid, min_last_modified, by update, paged."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        query = request.url.params
        rows = list(self.receipts)
        if query.get("was_paid") == "true":
            rows = [row for row in rows if row["is_paid"]]
        if "min_last_modified" in query:
            floor = int(query["min_last_modified"])
            rows = [row for row in rows if row["updated_timestamp"] >= floor]
        assert query.get("sort_on") == "updated" and query.get("sort_order") == "asc"
        rows.sort(key=lambda row: row["updated_timestamp"])
        limit = int(query.get("limit", "25"))
        offset = int(query.get("offset", "0"))
        assert 1 <= limit <= 100
        return httpx.Response(
            200, json={"count": len(rows), "results": rows[offset : offset + limit]}
        )

    def _op_get_shop_shipping_profiles(
        self, request: httpx.Request, shop_id: int
    ) -> httpx.Response:
        """Answer getShopShippingProfiles."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        rows = self.shipping_profiles
        return httpx.Response(200, json={"count": len(rows), "results": rows})

    def _op_get_shop_return_policies(
        self, request: httpx.Request, shop_id: int
    ) -> httpx.Response:
        """Answer getShopReturnPolicies."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        rows = self.return_policies
        return httpx.Response(200, json={"count": len(rows), "results": rows})

    def _op_get_shop_readiness_state_definitions(
        self, request: httpx.Request, shop_id: int
    ) -> httpx.Response:
        """Answer getShopReadinessStateDefinitions, paged."""
        missing = self._shop(shop_id)
        if missing:
            return missing
        limit = int(request.url.params.get("limit", "25"))
        offset = int(request.url.params.get("offset", "0"))
        rows = self.readiness_states
        return httpx.Response(
            200, json={"count": len(rows), "results": rows[offset : offset + limit]}
        )

    def _op_get_seller_taxonomy_nodes(self, request: httpx.Request) -> httpx.Response:
        """Answer getSellerTaxonomyNodes."""
        return httpx.Response(
            200, json={"count": len(self.taxonomy), "results": self.taxonomy}
        )
