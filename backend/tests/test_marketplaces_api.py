# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Connecting a platform to an Etsy shop (`app.routers.marketplaces`).

The spec's *Secrets* and *Signing in (Etsy)*
(`docs/specs/marketplace-listings-design.md`). Etsy is `etsy_fake.FakeEtsy`
behind the router's transport seam; no request leaves the test.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from app import offering_writes
from app.config import settings
from app.main import app
from app.marketplaces import oauth, sealing
from app.models import (
    InventoryItem,
    ListingFormat,
    MarketplaceConnection,
    MarketplaceOrder,
    SalesVenue,
    SalesVenueKind,
    User,
    UserRole,
    utcnow,
)
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.security import hash_password
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from tests.conftest import ADMIN_PASSWORD
from tests.etsy_fake import API_KEY, SHARED_SECRET, SHOP_ID, SHOP_NAME, FakeEtsy

SITE = "shop.example.com"
CALLBACK = "/api/marketplaces/etsy/callback"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEtsy]:
    """Etsy keys, a sealing key and a site set; the router talks to a fake Etsy."""
    monkeypatch.setattr(settings, "etsy_api_key", API_KEY)
    monkeypatch.setattr(settings, "etsy_shared_secret", SHARED_SECRET)
    monkeypatch.setattr(settings, "market_token_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "ccweb_site_domain", SITE)
    etsy = FakeEtsy()
    app.dependency_overrides[marketplaces_router.market_transport] = lambda: (
        etsy.transport
    )
    oauth.clear()
    yield etsy
    oauth.clear()


@pytest.fixture
def venue(db: Session) -> SalesVenue:
    """A marketplace platform, not yet connected."""
    made = SalesVenue(
        code="etsy",
        name="Etsy",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
    )
    db.add(made)
    db.commit()
    return made


def _hand_listing(db: Session, item: InventoryItem, venue: SalesVenue) -> None:
    """An active listing recorded by hand on the platform."""
    offering_writes.offer(
        db,
        item=item,
        venue=venue,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("100.00"),
        title="1881-S Morgan Dollar",
        description="",
        external_id="hand-1",
    )
    db.commit()


def _create(client: TestClient, headers: dict[str, str], venue: SalesVenue) -> int:
    """Connect the platform to Etsy; the connection's id."""
    response = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": venue.id, "provider": "etsy"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    created: int = response.json()["id"]
    return created


@dataclass
class _Started:
    """A sign-in started by the API: Etsy's consent page and the cookie."""

    state: str
    challenge: str
    redirect_uri: str
    cookie: str


def _connect(
    client: TestClient, headers: dict[str, str], connection_id: int
) -> _Started:
    """Start the sign-in for a connection."""
    response = client.post(
        f"/api/marketplaces/{connection_id}/connect", headers=headers
    )
    assert response.status_code == 200, response.text
    url = urlsplit(response.json()["authorize_url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == oauth.AUTHORIZE_URL
    query = {key: values[0] for key, values in parse_qs(url.query).items()}
    assert query["response_type"] == "code"
    assert query["client_id"] == API_KEY
    assert query["scope"] == "listings_r listings_w listings_d shops_r transactions_r"
    assert query["code_challenge_method"] == "S256"
    assert query["redirect_uri"] == f"https://{SITE}{CALLBACK}"
    assert "%20" in url.query
    cookie = response.cookies.get(oauth.COOKIE)
    assert cookie
    return _Started(
        query["state"], query["code_challenge"], query["redirect_uri"], cookie
    )


def _callback(
    client: TestClient, code: str, state: str, cookie: str | None
) -> Response:
    """Etsy returning the browser to the callback."""
    client.cookies.clear()
    headers = {"Cookie": f"{oauth.COOKIE}={cookie}"} if cookie else {}
    return client.get(
        CALLBACK,
        params={"code": code, "state": state},
        headers=headers,
        follow_redirects=False,
    )


def _second_admin(client: TestClient, db: Session) -> tuple[User, dict[str, str]]:
    """Another administrator, signed in."""
    other = User(
        email="other-admin@example.com",
        full_name="Other Admin",
        hashed_password=hash_password(ADMIN_PASSWORD),
        role=UserRole.manager,
    )
    db.add(other)
    db.commit()
    response = client.post(
        "/api/auth/login", data={"username": other.email, "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return other, {"Authorization": f"Bearer {response.json()['access_token']}"}


def _signed_in(db: Session, connection_id: int, fake: FakeEtsy) -> None:
    """Mark the connection signed in with the fake's tokens, as a callback would."""
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    connection.shop_id = str(SHOP_ID)
    connection.shop_name = SHOP_NAME
    connection.signed_out = False
    connection.access_token_enc = sealing.seal(fake.access_token)
    connection.refresh_token_enc = sealing.seal(fake.refresh_token)
    connection.access_expires_at = datetime.now(UTC) + timedelta(hours=1)
    db.commit()


def _version(client: TestClient, headers: dict[str, str], connection_id: int) -> int:
    """The connection's version as the page sees it."""
    rows = client.get("/api/marketplaces", headers=headers).json()
    found: int = next(row["version"] for row in rows if row["id"] == connection_id)
    return found


def test_non_admin_forbidden(
    client: TestClient,
    customer_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Every administrator route answers a customer 403."""
    calls = [
        ("GET", "/api/marketplaces", None),
        ("POST", "/api/marketplaces", {"sales_venue_id": venue.id, "provider": "etsy"}),
        ("POST", "/api/marketplaces/1/connect", None),
        ("GET", "/api/marketplaces/1/choices", None),
        ("GET", "/api/marketplaces/1/categories?q=coins", None),
        ("PATCH", "/api/marketplaces/1", {"is_enabled": True, "version": 1}),
        ("POST", "/api/marketplace-orders/1/dismiss", None),
    ]
    for method, path, body in calls:
        response = client.request(method, path, json=body, headers=customer_headers)
        assert response.status_code == 403, (method, path, response.text)
    assert fake.requests == []


def test_connect_refused_with_active_listings(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    received_item: InventoryItem,
    fake: FakeEtsy,
) -> None:
    """A platform holding a hand-recorded listing cannot be connected."""
    _hand_listing(db, received_item, venue)
    response = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": venue.id, "provider": "etsy"},
        headers=admin_headers,
    )
    assert response.status_code == 409
    assert "end its listings first" in response.json()["detail"]


def test_sign_in_refused_once_a_hand_listing_appears(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    received_item: InventoryItem,
    fake: FakeEtsy,
) -> None:
    """Until enabled the platform is hand-managed; a listing made then blocks it."""
    connection_id = _create(client, admin_headers, venue)
    _hand_listing(db, received_item, venue)
    response = client.post(
        f"/api/marketplaces/{connection_id}/connect", headers=admin_headers
    )
    assert response.status_code == 409
    assert "end its listings first" in response.json()["detail"]


def test_create_refuses_the_store_and_a_second_connection(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """The web store is never a marketplace; one connection per platform."""
    store = db.query(SalesVenue).filter(SalesVenue.is_own_store.is_(True)).one()
    refused = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": store.id, "provider": "etsy"},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    _create(client, admin_headers, venue)
    again = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": venue.id, "provider": "etsy"},
        headers=admin_headers,
    )
    assert again.status_code == 409


def test_create_refuses_a_platform_that_is_not_etsy(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    """Only an Etsy platform can be added as an Etsy shop."""
    ebay = SalesVenue(
        code="ebay",
        name="eBay",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
    )
    db.add(ebay)
    db.commit()
    refused = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": ebay.id, "provider": "etsy"},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert "eBay" in refused.json()["detail"]
    assert "Etsy" in refused.json()["detail"]


def test_callback_stores_sealed_tokens_and_shop(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """The callback trades the code, seals the tokens and reads the shop."""
    connection_id = _create(client, admin_headers, venue)
    started = _connect(client, admin_headers, connection_id)
    code = fake.authorize(started.challenge, started.redirect_uri)

    response = _callback(client, code, started.state, started.cookie)

    assert response.status_code == 303
    assert response.headers["location"] == "/management/marketplaces?etsy=connected"
    assert fake.operations() == ["token", "getMe", "getShop"]
    db.expire_all()
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    assert connection.signed_out is False
    assert connection.shop_id == str(SHOP_ID)
    assert connection.shop_name == SHOP_NAME
    assert connection.access_token_enc and connection.refresh_token_enc
    assert sealing.unseal(connection.access_token_enc) == fake.access_token
    assert sealing.unseal(connection.refresh_token_enc) == fake.refresh_token
    assert fake.access_token not in connection.access_token_enc

    token_body = parse_qs(fake.requests[0][2])
    verifier = token_body["code_verifier"][0]
    listed = client.get("/api/marketplaces", headers=admin_headers)
    assert listed.status_code == 200
    text = listed.text
    for secret in (
        fake.access_token,
        fake.refresh_token,
        connection.access_token_enc,
        connection.refresh_token_enc,
        code,
        verifier,
        SHARED_SECRET,
    ):
        assert secret not in text
    row = listed.json()[0]
    assert row["shop_name"] == SHOP_NAME
    assert row["signed_out"] is False
    assert row["is_enabled"] is False
    assert "token" not in " ".join(row)


def test_first_sign_in_starts_the_order_check_now(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A fresh connection reads receipts from its sign-in on; a later one keeps it."""
    connection_id = _create(client, admin_headers, venue)
    before = utcnow()
    started = _connect(client, admin_headers, connection_id)
    code = fake.authorize(started.challenge, started.redirect_uri)

    assert _callback(client, code, started.state, started.cookie).status_code == 303

    db.expire_all()
    connection = db.get_one(MarketplaceConnection, connection_id)
    first = connection.orders_checked_until
    assert first is not None
    assert before <= first <= utcnow()

    again = _connect(client, admin_headers, connection_id)
    code = fake.authorize(again.challenge, again.redirect_uri)
    assert _callback(client, code, again.state, again.cookie).status_code == 303

    db.expire_all()
    assert (
        db.get_one(MarketplaceConnection, connection_id).orders_checked_until == first
    )


def test_callback_wrong_user_or_stale_state_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A state comes back once, in the browser of the one who started it."""
    connection_id = _create(client, admin_headers, venue)
    _other, other_headers = _second_admin(client, db)

    # Another administrator's browser.
    started = _connect(client, admin_headers, connection_id)
    other = _connect(client, other_headers, connection_id)
    code = fake.authorize(started.challenge, started.redirect_uri)
    refused = _callback(client, code, started.state, other.cookie)
    assert refused.status_code == 303
    assert refused.headers["location"] == "/management/marketplaces?etsy=refused"
    # The state is spent: not even the right browser may use it now.
    again = _callback(client, code, started.state, started.cookie)
    assert again.headers["location"] == "/management/marketplaces?etsy=refused"

    # No cookie at all.
    started = _connect(client, admin_headers, connection_id)
    code = fake.authorize(started.challenge, started.redirect_uri)
    bare = _callback(client, code, started.state, None)
    assert bare.headers["location"] == "/management/marketplaces?etsy=refused"

    # An access token presented as the cookie is not one.
    started = _connect(client, admin_headers, connection_id)
    access = admin_headers["Authorization"].removeprefix("Bearer ")
    wrong_kind = _callback(client, code, started.state, access)
    assert wrong_kind.headers["location"] == "/management/marketplaces?etsy=refused"

    assert fake.requests == []
    db.expire_all()
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    assert connection.signed_out is True
    assert connection.refresh_token_enc is None

    # A state older than ten minutes.
    now = datetime.now(UTC)
    oauth.start("etsy", 1, connection_id, now=now)
    state = next(iter(oauth._pending))
    with pytest.raises(oauth.OAuthRefused, match="10 minutes"):
        oauth.finish("etsy", state, 1, now=now + oauth.LIFETIME + timedelta(seconds=1))
    with pytest.raises(oauth.OAuthRefused):
        oauth.finish("etsy", state, 1, now=now)


def test_callback_records_an_etsy_refusal(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A code Etsy refuses leaves the connection signed out, with the reason."""
    connection_id = _create(client, admin_headers, venue)
    started = _connect(client, admin_headers, connection_id)
    code = fake.authorize(started.challenge, started.redirect_uri)
    fake.fail_next("getShop", 500, "shop lookup broke")

    response = _callback(client, code, started.state, started.cookie)

    assert response.headers["location"] == "/management/marketplaces?etsy=failed"
    db.expire_all()
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    assert connection.signed_out is True
    assert connection.refresh_token_enc is None
    assert connection.last_error == "Etsy getShop failed: HTTP 500 shop lookup broke"


def test_enable_requires_all_choices(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Enabled only when signed in with every listing choice made."""
    connection_id = _create(client, admin_headers, venue)
    path = f"/api/marketplaces/{connection_id}"

    signed_out = client.patch(
        path,
        json={
            "is_enabled": True,
            "version": _version(client, admin_headers, connection_id),
        },
        headers=admin_headers,
    )
    assert signed_out.status_code == 409
    _signed_in(db, connection_id, fake)

    choices = {
        "shipping_profile_id": 11,
        "return_policy_id": 21,
        "readiness_state_id": 31,
        "categories": {"coin": 3},
    }
    labels = {
        "shipping_profile_id": "Shipping profile",
        "return_policy_id": "Return policy",
        "readiness_state_id": "Processing profile",
        "categories": "Category for at least one Type",
    }
    chosen: dict[str, Any] = {}
    for name, value in choices.items():
        refused = client.patch(
            path,
            json={
                "is_enabled": True,
                "settings": chosen,
                "version": _version(client, admin_headers, connection_id),
            },
            headers=admin_headers,
        )
        assert refused.status_code == 409, name
        assert labels[name] in refused.json()["detail"], name
        assert name not in refused.json()["detail"]
        chosen[name] = value

    stale = client.patch(
        path,
        json={"is_enabled": True, "settings": chosen, "version": 0},
        headers=admin_headers,
    )
    assert stale.status_code == 409
    enabled = client.patch(
        path,
        json={
            "is_enabled": True,
            "settings": chosen,
            "version": _version(client, admin_headers, connection_id),
        },
        headers=admin_headers,
    )
    assert enabled.status_code == 200, enabled.text
    body = enabled.json()
    assert body["is_enabled"] is True
    made = {key: value for key, value in body["settings"].items() if value}
    assert made == choices

    # Clearing a choice while enabled is refused.
    cleared = client.patch(
        path,
        json={"settings": {"categories": {"coin": None}}, "version": body["version"]},
        headers=admin_headers,
    )
    assert cleared.status_code == 409
    db.expire_all()
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    assert connection.settings["categories"] == {"coin": 3}


def test_an_order_check_does_not_make_the_page_stale(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """The server's own writes leave the page's version alone; a choice moves it."""
    connection_id = _create(client, admin_headers, venue)
    path = f"/api/marketplaces/{connection_id}"
    loaded = _version(client, admin_headers, connection_id)
    connection = db.get_one(MarketplaceConnection, connection_id)
    row_version = connection.version
    connection.last_checked_at = datetime.now(UTC)
    connection.access_token_enc = "renewed"
    db.commit()
    assert connection.version > row_version

    def save(category: int) -> Response:
        return client.patch(
            path,
            json={"settings": {"categories": {"coin": category}}, "version": loaded},
            headers=admin_headers,
        )

    saved = save(3)
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] != loaded
    # Another window still holding the first version is refused.
    assert save(4).status_code == 409


def test_settings_refuse_unknown_choices(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Only the four listing choices, each a positive id."""
    connection_id = _create(client, admin_headers, venue)
    for settings_body in (
        {"colour": 1},
        {"categories": {"coin": 0}},
        {"taxonomy_id": 3},
    ):
        response = client.patch(
            f"/api/marketplaces/{connection_id}",
            json={"settings": settings_body, "version": 1},
            headers=admin_headers,
        )
        assert response.status_code == 422


def test_categories_are_chosen_per_item_kind(
    client: TestClient,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Categories merge by item kind; a null clears one; an unknown kind is 422."""
    connection_id = _create(client, admin_headers, venue)
    path = f"/api/marketplaces/{connection_id}"

    def patch(categories: dict[str, int | None]) -> Response:
        return client.patch(
            path,
            json={
                "settings": {"categories": categories},
                "version": _version(client, admin_headers, connection_id),
            },
            headers=admin_headers,
        )

    assert patch({"coin": 3, "currency": 4}).json()["settings"]["categories"] == {
        "coin": 3,
        "currency": 4,
    }
    assert patch({"currency": None, "medal": 5}).json()["settings"]["categories"] == {
        "coin": 3,
        "medal": 5,
    }
    assert patch({"spaceship": 1}).status_code == 422
    # A group within a Type: a coin's series, a note's type, bullion's metal.
    finer: dict[str, int | None] = {"coin/morgan_dollar": 6, "bullion/gold": 7}
    assert patch(finer).json()["settings"]["categories"] == {
        "coin": 3,
        "medal": 5,
        **finer,
    }
    assert (
        "coin/morgan_dollar"
        not in (patch({"coin/morgan_dollar": None}).json()["settings"]["categories"])
    )
    for unknown in ("coin/spaceship", "medal/gold", "coin/gold", "coin/"):
        assert patch({unknown: 1}).status_code == 422, unknown


def test_choices_and_categories(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """The shop's profiles and Etsy's categories, the chosen one by its name."""
    connection_id = _create(client, admin_headers, venue)
    db.get_one(MarketplaceConnection, connection_id).settings = {
        "categories": {"coin": 3, "currency": 3, "bullion": 999}
    }
    db.commit()
    before = client.get(
        f"/api/marketplaces/{connection_id}/choices", headers=admin_headers
    )
    assert before.status_code == 409
    _signed_in(db, connection_id, fake)

    choices = client.get(
        f"/api/marketplaces/{connection_id}/choices", headers=admin_headers
    )
    assert choices.status_code == 200, choices.text
    assert choices.json() == {
        "shipping_profiles": [{"id": "11", "label": "Coins, first class"}],
        "return_policies": [
            {"id": "21", "label": "Returns within 30 days"},
            {"id": "22", "label": "No returns or exchanges"},
        ],
        "readiness_states": [{"id": "31", "label": "Ready to ship, 1-2 days"}],
        "payment_policies": [],
        "categories": [{"id": 3, "path": "Collectibles > Coins & Money > Coins"}],
    }
    categories = client.get(
        f"/api/marketplaces/{connection_id}/categories",
        params={"q": "coins"},
        headers=admin_headers,
    )
    assert categories.status_code == 200
    assert categories.json() == [
        {"id": 2, "path": "Collectibles > Coins & Money"},
        {"id": 3, "path": "Collectibles > Coins & Money > Coins"},
        {"id": 4, "path": "Collectibles > Coins & Money > Paper Money"},
    ]


def test_signed_out_by_etsy_is_recorded(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Etsy refusing the stored sign-in marks the connection signed out."""
    connection_id = _create(client, admin_headers, venue)
    _signed_in(db, connection_id, fake)
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    connection.access_expires_at = datetime.now(UTC)
    db.commit()
    fake.refuse_refresh = True

    response = client.get(
        f"/api/marketplaces/{connection_id}/choices", headers=admin_headers
    )

    assert response.status_code == 409
    db.expire_all()
    connection = db.get(MarketplaceConnection, connection_id)
    assert connection is not None
    assert connection.signed_out is True
    assert connection.last_error is not None
    assert "connect Etsy again" in connection.last_error


def test_dismiss_order(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A dismissed order no longer needs attention on the page."""
    connection_id = _create(client, admin_headers, venue)
    order = MarketplaceOrder(
        connection_id=connection_id,
        external_order_id="R-1",
        external_status="paid",
        needs_attention=True,
        note="no listing matched",
    )
    db.add(order)
    db.commit()
    listed = client.get("/api/marketplaces", headers=admin_headers).json()
    assert [row["external_order_id"] for row in listed[0]["attention"]] == ["R-1"]

    response = client.post(
        f"/api/marketplace-orders/{order.id}/dismiss", headers=admin_headers
    )

    assert response.status_code == 200, response.text
    assert (
        client.get("/api/marketplaces", headers=admin_headers).json()[0]["attention"]
        == []
    )
    db.expire_all()
    dismissed = db.get(MarketplaceOrder, order.id)
    assert dismissed is not None
    assert dismissed.dismissed_at is not None
    missing = client.post(
        "/api/marketplace-orders/999999/dismiss", headers=admin_headers
    )
    assert missing.status_code == 404


def test_access_log_hides_the_callback_query() -> None:
    """The access line uvicorn writes for the callback carries no code or state."""
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5", "GET", f"{CALLBACK}?code=secret-code&state=s", "1.1", 303),
        None,
    )
    assert oauth.AccessLogFilter().filter(record) is True
    assert "secret-code" not in record.getMessage()
    assert CALLBACK in record.getMessage()
