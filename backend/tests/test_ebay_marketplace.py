# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""eBay through ccweb: connecting, choosing, listing and finding a sale.

The spec is `docs/specs/marketplace-listings-design.md`. eBay is
`ebay_fake.FakeEbay` behind the routers' transport seam; no request leaves
the test.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from app import image_store, lot_writes, offering_writes
from app.config import settings
from app.main import app
from app.marketplaces import ebay, oauth, sealing, sync
from app.marketplaces.order_check import check_once
from app.models import (
    Grade,
    GradingService,
    InventoryItem,
    ItemCertification,
    ItemImage,
    Listing,
    ListingEndReason,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    SalesLot,
    SalesLotStatus,
    SalesOrder,
    SalesVenue,
    SalesVenueKind,
)
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.routers.marketplaces import choices_version
from app.sales_venues import store_venue_id
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import make_jpeg
from tests.ebay_fake import (
    CLIENT_ID,
    CLIENT_SECRET,
    COINS,
    RUNAME,
    SETTINGS,
    USER_ID,
    USERNAME,
    FakeEbay,
    order,
)

SITE = "shop.example.com"
CALLBACK = "/api/marketplaces/ebay/callback"
DELETION = "/api/marketplaces/ebay/account-deletion"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEbay]:
    """EBay's settings, a sealing key and a site; the routers talk to a fake eBay."""
    monkeypatch.setattr(settings, "ebay_env", "sandbox")
    monkeypatch.setattr(settings, "ebay_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "ebay_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(settings, "ebay_runame", RUNAME)
    monkeypatch.setattr(settings, "market_token_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "ccweb_site_domain", SITE)
    made = FakeEbay()
    app.dependency_overrides[marketplaces_router.market_transport] = lambda: (
        made.transport
    )
    oauth.clear()
    ebay.forget_categories()
    yield made
    oauth.clear()
    ebay.forget_categories()
    app.dependency_overrides.pop(marketplaces_router.market_transport, None)


@pytest.fixture
def venue(db: Session) -> SalesVenue:
    """An eBay platform, not yet connected."""
    made = SalesVenue(
        code="ebay",
        name="eBay",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
        commission_rate=Decimal("0.1325"),
    )
    db.add(made)
    db.commit()
    return made


@pytest.fixture
def connected(db: Session, fake: FakeEbay, venue: SalesVenue) -> SalesVenue:
    """The platform signed in, its choices made, and on."""
    db.add(
        MarketplaceConnection(
            sales_venue_id=venue.id,
            provider="ebay",
            is_enabled=True,
            signed_out=False,
            shop_id=USER_ID,
            shop_name=USERNAME,
            access_token_enc=sealing.seal(fake.access_token),
            refresh_token_enc=sealing.seal(fake.refresh_token),
            access_expires_at=datetime.now(UTC) + timedelta(hours=1),
            settings=dict(SETTINGS),
        )
    )
    db.commit()
    return venue


@pytest.fixture
def coin(db: Session, received_item: InventoryItem) -> InventoryItem:
    """A PCGS MS64 coin with its certificate number and one photograph."""
    received_item.grade_id = db.scalars(
        select(Grade.id).where(Grade.numeric_value == 64, Grade.is_plus.is_(False))
    ).first()
    received_item.grading_service_id = db.scalar(
        select(GradingService.id).where(GradingService.code == "PCGS")
    )
    assert received_item.grade_id
    assert received_item.grading_service_id
    db.add(ItemCertification(inventory_item_id=received_item.id, cert_number="0012345"))
    image = image_store.ingest(db, make_jpeg(color=(200, 30, 30)), "coin.jpg")
    db.add(
        ItemImage(
            inventory_item_id=received_item.id,
            image_id=image.id,
            is_primary=True,
            sort_order=0,
        )
    )
    db.commit()
    return received_item


def _create(client: TestClient, headers: dict[str, str], venue: SalesVenue) -> int:
    """Add the platform as an eBay marketplace; the connection's id."""
    response = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": venue.id, "provider": "ebay"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    made: int = response.json()["id"]
    return made


def _connection(db: Session, venue: SalesVenue) -> MarketplaceConnection:
    """The venue's connection as the database holds it now."""
    db.expire_all()
    return db.scalars(
        select(MarketplaceConnection).where(
            MarketplaceConnection.sales_venue_id == venue.id
        )
    ).one()


def _offer(
    client: TestClient,
    headers: dict[str, str],
    item: InventoryItem,
    *venue_ids: int,
    title: str = "1881-S Morgan Dollar MS64",
) -> Response:
    """Offer the item on these platforms; the response."""
    return client.post(
        "/api/offers",
        json={
            "venue_ids": list(venue_ids),
            "items": [{"item_id": item.id, "price": "125.00", "title": title}],
        },
        headers=headers,
    )


# --- connecting -------------------------------------------------------------------


def test_sign_in_through_the_browser(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEbay,
) -> None:
    """Connect goes to eBay with the RuName; its return signs the platform in."""
    connection_id = _create(client, admin_headers, venue)
    started = client.post(
        f"/api/marketplaces/{connection_id}/connect", headers=admin_headers
    )
    assert started.status_code == 200, started.text
    url = urlsplit(started.json()["authorize_url"])
    assert url.netloc == "auth.sandbox.ebay.com"
    query = {key: values[0] for key, values in parse_qs(url.query).items()}
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == RUNAME
    assert "sell.inventory" in query["scope"]
    assert "code_challenge" not in query
    assert f"Path={CALLBACK}" in started.headers["set-cookie"]

    back = client.get(
        CALLBACK,
        params={"code": fake.authorize(), "state": query["state"]},
        headers={"cookie": started.headers["set-cookie"].split(";")[0]},
        follow_redirects=False,
    )

    assert back.status_code == 303
    assert back.headers["location"].endswith("?ebay=connected")
    connection = _connection(db, venue)
    assert (connection.shop_id, connection.shop_name) == (USER_ID, USERNAME)
    assert connection.signed_out is False


def test_a_sign_in_returns_only_to_its_own_marketplace(
    client: TestClient,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEbay,
) -> None:
    """A state started for eBay is refused at Etsy's callback."""
    connection_id = _create(client, admin_headers, venue)
    started = client.post(
        f"/api/marketplaces/{connection_id}/connect", headers=admin_headers
    )
    state = parse_qs(urlsplit(started.json()["authorize_url"]).query)["state"][0]
    back = client.get(
        "/api/marketplaces/etsy/callback",
        params={"code": fake.authorize(), "state": state},
        headers={"cookie": started.headers["set-cookie"].split(";")[0]},
        follow_redirects=False,
    )
    assert back.headers["location"].endswith("?etsy=refused")


def test_the_platform_must_be_ebay(
    client: TestClient, admin_headers: dict[str, str], venue: SalesVenue
) -> None:
    """An eBay platform is not added as an Etsy shop."""
    refused = client.post(
        "/api/marketplaces",
        json={"sales_venue_id": venue.id, "provider": "etsy"},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert "eBay is not Etsy" in refused.json()["detail"]


def test_connect_names_the_missing_settings(
    client: TestClient,
    admin_headers: dict[str, str],
    venue: SalesVenue,
    fake: FakeEbay,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the RuName nothing is started."""
    monkeypatch.setattr(settings, "ebay_runame", None)
    connection_id = _create(client, admin_headers, venue)
    refused = client.post(
        f"/api/marketplaces/{connection_id}/connect", headers=admin_headers
    )
    assert refused.status_code == 409
    assert "EBAY_RUNAME" in refused.json()["detail"]


def test_choices_come_with_names(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    connected: SalesVenue,
) -> None:
    """The policies, and the chosen category by its path."""
    connection_id = _connection(db, connected).id
    answer = client.get(
        f"/api/marketplaces/{connection_id}/choices", headers=admin_headers
    )
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "shipping_profiles": [{"id": "61", "label": "My fulfillment policy"}],
        "return_policies": [{"id": "62", "label": "My return policy"}],
        "readiness_states": [],
        "payment_policies": [{"id": "63", "label": "My payment policy"}],
        "categories": [{"id": COINS, "path": "Coins & Paper Money > Morgan Dollars"}],
    }


def test_turning_on_needs_ebays_choices(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    connected: SalesVenue,
) -> None:
    """EBay's four, not Etsy's; and a ZIP code is five digits."""
    connection = _connection(db, connected)
    connection.is_enabled = False
    connection.settings = {"categories": {"coin": COINS}}
    db.commit()
    path = f"/api/marketplaces/{connection.id}"

    refused = client.patch(
        path,
        json={"is_enabled": True, "version": choices_version(connection)},
        headers=admin_headers,
    )
    assert refused.status_code == 409
    for label in ("Shipping policy", "Return policy", "Payment policy", "ZIP code"):
        assert label in refused.json()["detail"]
    assert "Processing profile" not in refused.json()["detail"]

    malformed = client.patch(
        path,
        json={
            "settings": {"postal_code": "6001"},
            "version": choices_version(connection),
        },
        headers=admin_headers,
    )
    assert malformed.status_code == 422

    choices = {key: value for key, value in SETTINGS.items() if key != "categories"}
    made = client.patch(
        path,
        json={
            "is_enabled": True,
            "settings": choices,
            "version": choices_version(connection),
        },
        headers=admin_headers,
    )
    assert made.status_code == 200, made.text
    assert made.json()["settings"]["postal_code"] == "06001"


# --- listing and selling -------------------------------------------------------------


def test_offered_on_ebay(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The listing carries the item's grade, grader and certificate number."""
    response = _offer(client, admin_headers, coin, store_venue_id(db), connected.id)

    assert response.status_code == 201, response.text
    [sent] = response.json()["sync"]
    assert sent == {"listing_id": sent["listing_id"], "ok": True, "error": None}
    listing = db.get_one(Listing, sent["listing_id"])
    offer = fake.only_offer()
    assert listing.external_id == f"CCWEB{listing.id}" == offer.sku
    assert (
        listing.external_url == f"https://www.sandbox.ebay.com/itm/{offer.listing_id}"
    )
    assert offer.price == "125.00"
    descriptors = {
        each["name"]: each.get("additionalInfo") or each["values"][0]
        for each in fake.items[offer.sku]["conditionDescriptors"]
    }
    assert descriptors == {"g": "g1", "l": "l1", "n": "1064", "c": "0012345"}


@pytest.mark.parametrize(("fineness", "sent"), [("0.0001", None), ("0.9000", ["0.9"])])
def test_a_token_fineness_is_not_sent(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
    fineness: str,
    sent: list[str] | None,
) -> None:
    """0.0001 stands for no precious metal, so eBay is told no fineness."""
    fake.aspects = [{"localizedAspectName": "Fineness"}]
    coin.fineness = Decimal(fineness)
    db.commit()

    response = _offer(client, admin_headers, coin, store_venue_id(db), connected.id)

    assert response.status_code == 201, response.text
    product = fake.items[fake.only_offer().sku]["product"]
    assert product["aspects"].get("Fineness") == sent


def test_a_self_graded_coin_is_ungraded(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The owner's own opinion is not a grading service's."""
    coin.grading_service_id = db.scalar(
        select(GradingService.id).where(GradingService.code == "SELF")
    )
    db.commit()
    _offer(client, admin_headers, coin, connected.id)
    [item] = fake.items.values()
    assert item["condition"] == "USED_VERY_GOOD"


def test_ebay_limits_are_checked_before_offering(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """A title over 80 characters is refused; no year is not."""
    refused = _offer(client, admin_headers, coin, connected.id, title="x" * 81)
    assert refused.status_code == 409
    assert "eBay allows 80" in refused.text

    coin.year_start = None
    coin.year_end = None
    db.commit()
    assert _offer(client, admin_headers, coin, connected.id).status_code == 201


def test_ebays_refusal_ends_the_listing(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The reason is shown, and nothing is left on eBay."""
    fake.fail_next("publish", 400, "This category is closed.")
    [sent] = _offer(client, admin_headers, coin, connected.id).json()["sync"]
    assert sent["ok"] is False
    assert "This category is closed." in sent["error"]
    listing = db.get_one(Listing, sent["listing_id"])
    assert listing.end_reason is ListingEndReason.withdrawn
    assert fake.items == {}


def test_relisted_at_a_new_address(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """Stock back on a listing eBay ended keeps its SKU and learns its new page."""
    [sent] = _offer(client, admin_headers, coin, connected.id).json()["sync"]
    listing = db.get_one(Listing, sent["listing_id"])
    before = listing.external_url
    fake.only_offer().listing_id = None
    listing.sync_state = ListingSyncState.pending
    db.commit()

    [result] = sync.push(db, [listing.id], client_for=sync.clients_over(fake.transport))

    assert result.ok
    db.expire_all()
    after = db.get_one(Listing, listing.id)
    assert after.external_id == f"CCWEB{listing.id}"
    assert after.external_url != before
    assert after.external_url is not None
    assert after.external_url.endswith(f"/{fake.only_offer().listing_id}")


def test_a_sale_on_ebay_is_recorded(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The order check records it with eBay's own fee, and ends the store's listing."""
    store_id = store_venue_id(db)
    body = _offer(client, admin_headers, coin, store_id, connected.id).json()
    ids = {row["venue"]: row["id"] for row in body["listings"]}
    fake.orders = [order("27-1", f"CCWEB{ids['ebay']}")]

    result = check_once(
        lambda: nullcontext(db),
        _connection(db, connected).id,
        client_for=sync.clients_over(fake.transport),
        now=datetime(2026, 12, 21, tzinfo=UTC),
    )

    assert (result.recorded, result.attention, result.error) == (1, 0, None)
    db.expire_all()
    sale = db.scalars(
        select(SalesOrder).where(SalesOrder.external_order_id == "27-1")
    ).one()
    assert sale.shipping_amount == Decimal("4.00")
    assert sale.tax_amount == Decimal("0")
    assert [fee.amount for fee in sale.fees] == [Decimal("17.25")]
    for listing_id in ids.values():
        assert db.get_one(Listing, listing_id).status is ListingStatus.ended


# --- sales lots ---------------------------------------------------------------------

LOT_HTML = (
    '<p>Three <strong>Morgans</strong>, <a href="https://example.com/">more</a>.</p>'
)


@pytest.fixture
def lot(db: Session, lot_of_three: SalesLot, venue: SalesVenue) -> SalesLot:
    """Three MS64 coins with one photograph, a text and a price of the lot's own."""
    grade_id = db.scalars(
        select(Grade.id).where(Grade.numeric_value == 64, Grade.is_plus.is_(False))
    ).first()
    for row in lot_of_three.members:
        row.item.grade_id = grade_id
    image = image_store.ingest(db, make_jpeg(color=(1, 2, 200)), "lot.jpg")
    lot_writes.set_photos(db, lot_of_three, [image.id])
    lot_of_three.sales_description = LOT_HTML
    db.commit()
    return lot_of_three


def _offer_lot(
    client: TestClient, headers: dict[str, str], lot: SalesLot, *venue_ids: int
) -> Response:
    """Offer the lot on these platforms at 900.00; the response."""
    return client.post(
        "/api/offers",
        json={
            "venue_ids": list(venue_ids),
            "lot_id": lot.id,
            "price": "900.00",
            "title": "Three Morgan Dollars",
        },
        headers=headers,
    )


def test_a_lot_on_the_store_and_ebay(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """One price on two platforms: eBay gets the lot's formatted text and photo."""
    response = _offer_lot(client, admin_headers, lot, store_venue_id(db), connected.id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["ok"] for row in body["sync"]] == [True]
    assert [row["set_venue_names"] for row in body["listings"]] == [
        ["eBay"],
        [body["listings"][0]["venue_name"]],
    ]
    offer = fake.only_offer()
    assert (offer.price, offer.quantity) == ("900.00", 1)
    assert offer.fields["listingDescription"] == (
        "<p>Three <strong>Morgans</strong>, more.</p>"
    )
    product = fake.items[offer.sku]["product"]
    assert product["title"] == "Three Morgan Dollars"
    assert product["description"] == "Three Morgans, more."
    assert len(product["imageUrls"]) == len(fake.photos) == 1

    shown = client.get(f"/api/sales-lots/{lot.id}", headers=admin_headers).json()
    assert shown["status"] == "offered"
    assert len(shown["offered_on"]) == 2
    assert shown["offered_price"] == "900.00"


def test_a_lot_joins_a_second_platform_at_its_price(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """Offered in the store first, then eBay; the same platform twice is refused."""
    store_id = store_venue_id(db)
    assert _offer_lot(client, admin_headers, lot, store_id).status_code == 201
    joined = client.post(
        "/api/offers",
        json={
            "venue_ids": [connected.id],
            "lot_id": lot.id,
            "price": "1.00",
            "title": "Three Morgan Dollars",
        },
        headers=admin_headers,
    )
    assert joined.status_code == 201, joined.text
    assert fake.only_offer().price == "900.00"

    again = _offer_lot(client, admin_headers, lot, store_id)
    assert again.status_code == 409
    assert "already offered" in again.json()["detail"]


def test_a_price_change_reaches_every_platform_of_a_lot(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The store's price is changed and eBay's follows."""
    body = _offer_lot(
        client, admin_headers, lot, store_venue_id(db), connected.id
    ).json()
    listing = body["listings"][0]
    changed = client.patch(
        f"/api/listings/{listing['id']}",
        json={"price": "850.00", "version": listing["version"]},
        headers=admin_headers,
    )
    assert changed.status_code == 200, changed.text
    assert fake.only_offer().price == "850.00"


def test_a_lot_dissolves_with_its_last_listing(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
) -> None:
    """Ended on one platform it is still on offer; a piece's own listing waits."""
    alone = client.post(
        "/api/offers",
        json={
            "venue_ids": [store_venue_id(db)],
            "items": [
                {
                    "item_id": lot.members[0].inventory_item_id,
                    "price": "400.00",
                    "title": "One coin",
                }
            ],
        },
        headers=admin_headers,
    ).json()["listings"][0]["id"]
    body = _offer_lot(
        client, admin_headers, lot, store_venue_id(db), connected.id
    ).json()
    first, second = (row["id"] for row in body["listings"])

    assert client.post(f"/api/listings/{first}/end", headers=admin_headers).is_success
    db.expire_all()
    assert lot.status.value == "offered"
    paused = db.get_one(Listing, alone)
    assert paused.status is ListingStatus.paused
    assert paused.paused_by_listing_id == second

    assert client.post(f"/api/listings/{second}/end", headers=admin_headers).is_success
    db.expire_all()
    assert lot.status is SalesLotStatus.dissolved
    assert db.get_one(Listing, alone).status is ListingStatus.active


def test_a_lot_ebay_refuses_can_be_offered_again(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """No buyer saw it, so it goes back to assembling with its pieces."""
    fake.fail_next("publish", 400, "This category is closed.")
    [sent] = _offer_lot(client, admin_headers, lot, connected.id).json()["sync"]
    assert sent["ok"] is False

    shown = client.get(f"/api/sales-lots/{lot.id}", headers=admin_headers).json()
    assert shown["status"] == "assembling"
    assert len(shown["members"]) == 3
    assert _offer_lot(client, admin_headers, lot, connected.id).json()["sync"][0]["ok"]


def test_a_refused_lot_is_dissolved_not_deleted(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """Discarding it frees its pieces and keeps the record of the refusal."""
    fake.fail_next("publish", 400, "This category is closed.")
    _offer_lot(client, admin_headers, lot, connected.id)
    gone = client.delete(f"/api/sales-lots/{lot.id}", headers=admin_headers)
    assert gone.status_code == 204, gone.text
    db.expire_all()
    assert lot.status is SalesLotStatus.dissolved
    assert all(row.released_at is not None for row in lot.members)


def test_a_mixed_lot_uses_the_sales_lot_category(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The category chosen for sales lots, and nothing said of a shared grade."""
    lot.members[0].item.grade_id = None
    connection = _connection(db, connected)
    version = choices_version(connection)
    saved = client.patch(
        f"/api/marketplaces/{connection.id}",
        json={"version": version, "settings": {"categories": {"sales_lot": 777}}},
        headers=admin_headers,
    )
    assert saved.status_code == 200, saved.text
    lot.members[0].item.grade_id = None
    db.commit()
    fake.conditions = []
    fake.aspects = [
        {"localizedAspectName": "Certification"},
        {"localizedAspectName": "Grade"},
    ]
    response = _offer_lot(client, admin_headers, lot, connected.id)
    assert response.json()["sync"][0]["ok"], response.text
    offer = fake.only_offer()
    assert offer.fields["categoryId"] == "777"
    assert fake.items[offer.sku]["product"]["aspects"] == {}


def test_a_lot_sold_on_ebay_ends_everywhere(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """The sale is recorded, and the store's listing and the lot are sold with it."""
    body = _offer_lot(
        client, admin_headers, lot, store_venue_id(db), connected.id
    ).json()
    ids = {row["venue"]: row["id"] for row in body["listings"]}
    fake.orders = [order("27-9", f"CCWEB{ids['ebay']}")]

    result = check_once(
        lambda: nullcontext(db),
        _connection(db, connected).id,
        client_for=sync.clients_over(fake.transport),
        now=datetime(2026, 12, 21, tzinfo=UTC),
    )

    assert (result.recorded, result.attention, result.error) == (1, 0, None)
    db.expire_all()
    assert lot.status is SalesLotStatus.sold
    for listing_id in ids.values():
        assert db.get_one(Listing, listing_id).end_reason is ListingEndReason.sold


def test_a_lot_bought_in_the_store_leaves_ebay(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    lot: SalesLot,
    connected: SalesVenue,
    fake: FakeEbay,
) -> None:
    """Ending the store's listing as sold marks eBay's to be told."""
    body = _offer_lot(
        client, admin_headers, lot, store_venue_id(db), connected.id
    ).json()
    in_store, on_ebay = (row["id"] for row in body["listings"])
    offering_writes.end_offer(db, db.get_one(Listing, in_store), sold=True)
    db.commit()
    assert sync.pending_beside(db, [in_store]) == [on_ebay]
    [sent] = sync.push(db, [on_ebay], client_for=sync.clients_over(fake.transport))
    assert sent.ok


# --- eBay's account-deletion notices ---


def test_deletion_address_proves_itself(
    client: TestClient, fake: FakeEbay, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answer is SHA-256 of the code, the token and the public address."""
    assert client.get(DELETION, params={"challenge_code": "abc"}).status_code == 503
    token = "t" * 40
    monkeypatch.setattr(settings, "ebay_verification_token", token)

    answer = client.get(DELETION, params={"challenge_code": "abc"})

    expected = hashlib.sha256(f"abc{token}https://{SITE}{DELETION}".encode())
    assert answer.json() == {"challengeResponse": expected.hexdigest()}


def test_deletion_notice_is_acknowledged(client: TestClient) -> None:
    """No buyer is kept, so a notice is answered 200 and does nothing."""
    assert client.post(DELETION, json={"notification": {}}).status_code == 200
