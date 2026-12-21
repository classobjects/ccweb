# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Sending listings to Etsy after ccweb's own commit (`app.marketplaces.sync`).

The spec's *Sending a listing (Etsy)* and *Sold everywhere, pages kept*
(`docs/specs/marketplace-listings-design.md`). Etsy is `etsy_fake.FakeEtsy`
behind the routers' transport seam; no request leaves the test.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from app import image_store, offering_writes
from app.config import settings
from app.main import app
from app.marketplaces import sealing, sync
from app.marketplaces.base import (
    ListingPayload,
    MarketplaceClient,
    RemoteListing,
    RemoteOrder,
    ShopChoices,
)
from app.marketplaces.etsy import EtsyClient
from app.marketplaces.text import plain_text
from app.models import (
    Customer,
    DerivativeKind,
    ImageDerivative,
    InventoryItem,
    ItemImage,
    Listing,
    ListingEndReason,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    SalesLot,
    SalesLotStatus,
    SalesVenue,
    SalesVenueKind,
    User,
)
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.routers.customers import place_order_for_customer
from app.sales_venues import store_venue_id
from app.schemas import AdminOrderCreate, AdminOrderLineIn
from app.storage import get_storage
from cryptography.fernet import Fernet
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from tests.builders import make_jpeg
from tests.etsy_fake import API_KEY, SHARED_SECRET, SHOP_ID, FakeEtsy

SALES_HTML = "<p>A <b>lustrous</b> Morgan dollar.</p><p>Struck at San Francisco.</p>"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEtsy]:
    """Etsy keys and a sealing key set; every router talks to a fake Etsy."""
    monkeypatch.setattr(settings, "etsy_api_key", API_KEY)
    monkeypatch.setattr(settings, "etsy_shared_secret", SHARED_SECRET)
    monkeypatch.setattr(settings, "market_token_key", Fernet.generate_key().decode())
    etsy = FakeEtsy()
    app.dependency_overrides[marketplaces_router.etsy_transport] = lambda: (
        etsy.transport
    )
    yield etsy
    app.dependency_overrides.pop(marketplaces_router.etsy_transport, None)


@pytest.fixture
def etsy(db: Session, fake: FakeEtsy) -> SalesVenue:
    """Etsy, connected: enabled, signed in with the fake's tokens, choices made."""
    venue = SalesVenue(
        code="etsy",
        name="Etsy",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
    )
    db.add(venue)
    db.flush()
    db.add(
        MarketplaceConnection(
            sales_venue_id=venue.id,
            provider="etsy",
            is_enabled=True,
            signed_out=False,
            shop_id=str(SHOP_ID),
            shop_name="Fake shop",
            access_token_enc=sealing.seal(fake.access_token),
            refresh_token_enc=sealing.seal(fake.refresh_token),
            access_expires_at=datetime.now(UTC) + timedelta(hours=1),
            settings={
                "taxonomy_id": 3,
                "shipping_profile_id": 11,
                "return_policy_id": 21,
                "readiness_state_id": 31,
            },
        )
    )
    db.commit()
    return venue


@pytest.fixture
def store(db: Session) -> SalesVenue:
    """The web store."""
    venue = db.get(SalesVenue, store_venue_id(db))
    assert venue is not None
    return venue


@pytest.fixture
def coin(db: Session, received_item: InventoryItem) -> InventoryItem:
    """An 1881 coin with a sales description and two photographs."""
    received_item.sales_description = SALES_HTML
    for rank, color in enumerate(((200, 30, 30), (30, 30, 200))):
        image = image_store.ingest(db, make_jpeg(color=color), f"coin-{rank}.jpg")
        db.add(
            ItemImage(
                inventory_item_id=received_item.id,
                image_id=image.id,
                is_primary=rank == 1,
                sort_order=rank,
            )
        )
    db.commit()
    return received_item


def _web_bytes(db: Session, item: InventoryItem) -> list[bytes]:
    """The item's web renditions, primary first then by sort order."""
    keys = db.scalars(
        select(ImageDerivative.storage_key)
        .join(ItemImage, ItemImage.image_id == ImageDerivative.image_id)
        .where(
            ItemImage.inventory_item_id == item.id,
            ImageDerivative.kind == DerivativeKind.web,
        )
        .order_by(ItemImage.is_primary.desc(), ItemImage.sort_order)
    ).all()
    storage = get_storage()
    return [storage.get(key) for key in keys]


def _offer_both(
    client: TestClient,
    headers: dict[str, str],
    item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> tuple[dict[str, Any], int, int]:
    """Offer the item on the store and Etsy; the body, store and Etsy listing ids."""
    response = client.post(
        "/api/offers",
        json={
            "venue_ids": [store.id, etsy.id],
            "items": [
                {
                    "item_id": item.id,
                    "price": "125.00",
                    "title": "1881-S Morgan Dollar MS64",
                    "description": "Listing wording",
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    by_venue = {row["venue"]: row["id"] for row in body["listings"]}
    return body, by_venue[store.code], by_venue["etsy"]


def _listing(db: Session, listing_id: int) -> Listing:
    """The listing as the database holds it now."""
    db.expire_all()
    found = db.get(Listing, listing_id)
    assert found is not None
    return found


def _connection(db: Session, venue: SalesVenue) -> MarketplaceConnection:
    """The venue's connection as the database holds it now."""
    db.expire_all()
    found = db.scalar(
        select(MarketplaceConnection).where(
            MarketplaceConnection.sales_venue_id == venue.id
        )
    )
    assert found is not None
    return found


def _price(
    client: TestClient, headers: dict[str, str], db: Session, listing_id: int, to: str
) -> dict[str, Any]:
    """Change a listing's price through the console; the response body."""
    version = _listing(db, listing_id).version
    response = client.patch(
        f"/api/listings/{listing_id}",
        json={"price": to, "version": version},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_offer_creates_on_etsy(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """The Etsy listing is created, active, with ccweb's wording, year and photos."""
    body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)

    assert body["sync"] == [{"listing_id": etsy_id, "ok": True, "error": None}]
    [remote] = fake.listings.values()
    assert remote.state == "active"
    assert remote.price == Decimal("125.00")
    assert remote.quantity == 1
    assert remote.fields["title"] == "1881-S Morgan Dollar MS64"
    assert remote.fields["description"] == plain_text(SALES_HTML)
    assert "\n" in remote.fields["description"]
    assert remote.fields["who_made"] == "someone_else"
    assert remote.fields["when_made"] == "1800s"
    assert [photo for _rank, photo in remote.images] == _web_bytes(db, coin)

    on_etsy = _listing(db, etsy_id)
    assert on_etsy.external_id == str(remote.listing_id)
    assert (
        on_etsy.external_url == f"https://www.etsy.com/listing/{remote.listing_id}/fake"
    )
    assert on_etsy.sync_state is ListingSyncState.ok
    assert on_etsy.sync_error is None
    assert on_etsy.synced_at is not None
    assert _listing(db, store_id).sync_state is None


def test_create_refused_ends_etsy_listing_store_stands(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Etsy refuses: the Etsy row ends withdrawn with the refusal; the store stays."""
    fake.fail_next("createDraftListing", 400, "Invalid taxonomy_id")

    body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)

    [result] = body["sync"]
    assert result["listing_id"] == etsy_id
    assert result["ok"] is False
    assert "Invalid taxonomy_id" in result["error"]
    on_etsy = _listing(db, etsy_id)
    assert on_etsy.status is ListingStatus.ended
    assert on_etsy.end_reason is ListingEndReason.withdrawn
    assert on_etsy.sync_state is ListingSyncState.failed
    assert on_etsy.sync_error is not None
    assert "Invalid taxonomy_id" in on_etsy.sync_error
    assert on_etsy.external_id is None
    assert _listing(db, store_id).status is ListingStatus.active
    assert fake.listings == {}

    # The order check's retry leaves it alone: nothing is on Etsy to tell,
    # and the refusal stays for the owner to read.
    refusal = on_etsy.sync_error
    before = len(fake.requests)
    again = sync.push(db, [etsy_id], client_for=_clients(fake))
    assert [(row.ok, row.error) for row in again] == [(False, refusal)]
    assert _listing(db, etsy_id).sync_state is ListingSyncState.failed
    assert fake.requests[before:] == []


def test_failed_price_then_new_price_retry_sends_current(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Review Focus 2: after a failed price push, the retry sends today's price."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()
    fake.fail_next("updateListingInventory", 503, "Service unavailable")

    failed = _price(client, admin_headers, db, store_id, "150.00")

    [result] = failed["sync"]
    assert result["ok"] is False
    assert "Service unavailable" in result["error"]
    assert _listing(db, etsy_id).sync_state is ListingSyncState.failed
    assert remote.price == Decimal("125.00")

    sent = _price(client, admin_headers, db, store_id, "175.00")

    assert sent["sync"] == [{"listing_id": etsy_id, "ok": True, "error": None}]
    assert remote.price == Decimal("175.00")
    assert remote.quantity == 1
    on_etsy = _listing(db, etsy_id)
    assert on_etsy.price == Decimal("175.00")
    assert on_etsy.sync_state is ListingSyncState.ok
    assert on_etsy.sync_error is None


def test_sold_elsewhere_sets_zero(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A store order sets Etsy to 0; cancelling it puts Etsy back at 1."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()
    buyer = Customer(display_name="Walk-in Buyer", email=None)
    db.add(buyer)
    db.commit()

    placed = client.post(
        f"/api/customers/{buyer.id}/orders",
        json={"items": [{"listing_id": store_id, "quantity": 1}]},
        headers=admin_headers,
    )

    assert placed.status_code == 201, placed.text
    assert "sync" not in placed.json()
    assert remote.quantity == 0
    assert remote.state == "sold_out"
    on_etsy = _listing(db, etsy_id)
    assert on_etsy.quantity_available == 0
    assert on_etsy.sync_state is ListingSyncState.ok

    canceled = client.patch(
        f"/api/orders/{placed.json()['id']}",
        json={"status": "canceled", "version": placed.json()["version"]},
        headers=admin_headers,
    )

    assert canceled.status_code == 200, canceled.text
    assert remote.quantity == 1
    assert remote.state == "active"
    assert _listing(db, etsy_id).sync_state is ListingSyncState.ok


def test_sold_through_another_listing_sets_zero(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Ended sold through another listing: quantity 0 on Etsy, never deleted."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()
    # As a sale recorded on the set's other listing ends this one.
    offering_writes.end_offer(db, _listing(db, store_id), sold=True)
    db.commit()
    assert _listing(db, etsy_id).sync_state is ListingSyncState.pending
    before = len(fake.requests)

    results = sync.push(db, [etsy_id], client_for=_clients(fake))

    assert [(row.listing_id, row.ok) for row in results] == [(etsy_id, True)]
    assert remote.quantity == 0
    assert remote.listing_id in fake.listings
    assert "deleteListing" not in fake.operations()[before:]
    assert "updateListingInventory" in fake.operations()[before:]
    assert _listing(db, etsy_id).sync_state is ListingSyncState.ok


def test_withdraw_sets_inactive(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """End on the Etsy listing makes it inactive and nothing else."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()
    before = len(fake.requests)

    response = client.post(f"/api/listings/{etsy_id}/end", headers=admin_headers)

    assert response.status_code == 200, response.text
    assert response.json()["sync"] == [
        {"listing_id": etsy_id, "ok": True, "error": None}
    ]
    assert remote.state == "inactive"
    # Never a price or quantity: either could put it back on sale.
    assert fake.operations()[before:] == ["updateListing"]
    assert _listing(db, etsy_id).sync_state is ListingSyncState.ok
    assert _listing(db, store_id).status is ListingStatus.active


def test_end_everywhere_sets_inactive(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """End everywhere ends the store listing and makes Etsy's inactive."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()

    response = client.post(
        f"/api/listings/{store_id}/end-everywhere", headers=admin_headers
    )

    assert response.status_code == 200, response.text
    assert response.json()["sync"] == [
        {"listing_id": etsy_id, "ok": True, "error": None}
    ]
    assert remote.state == "inactive"
    assert _listing(db, store_id).status is ListingStatus.ended


def test_signed_out_leaves_pending(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Etsy refuses the refresh token: the change waits, the connection signs out."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    connection = _connection(db, etsy)
    connection.access_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    fake.refuse_refresh = True

    body = _price(client, admin_headers, db, store_id, "150.00")

    [result] = body["sync"]
    assert result["listing_id"] == etsy_id
    assert result["ok"] is False
    assert fake.refresh_token not in result["error"]
    on_etsy = _listing(db, etsy_id)
    assert on_etsy.sync_state is ListingSyncState.pending
    assert on_etsy.sync_error is None
    assert _connection(db, etsy).signed_out is True


def test_checkout_stands_when_etsy_fails(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Etsy failing never fails the order: the Etsy listing is left failed."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    buyer = Customer(display_name="Walk-in Buyer", email=None)
    db.add(buyer)
    db.commit()
    fake.fail_next("getListingInventory", 500, "Internal error")

    placed = client.post(
        f"/api/customers/{buyer.id}/orders",
        json={"items": [{"listing_id": store_id, "quantity": 1}]},
        headers=admin_headers,
    )

    assert placed.status_code == 201, placed.text
    on_etsy = _listing(db, etsy_id)
    assert on_etsy.quantity_available == 0
    assert on_etsy.sync_state is ListingSyncState.failed
    assert on_etsy.sync_error is not None
    assert "Internal error" in on_etsy.sync_error


class _ChangesMidCall:
    """An Etsy client whose price call sees the owner change the price again."""

    def __init__(self, inner: EtsyClient, db: Session, listing_id: int) -> None:
        """Wrap `inner`; the concurrent edit writes through `db`."""
        self.inner = inner
        self.db = db
        self.listing_id = listing_id

    def create(self, payload: ListingPayload) -> RemoteListing:
        """Pass through."""
        return self.inner.create(payload)

    def set_price(self, external_id: str, price: Decimal) -> None:
        """Send the price, while another request reprices and marks pending."""
        self.inner.set_price(external_id, price)
        self.db.execute(
            update(Listing)
            .where(Listing.id == self.listing_id)
            .values(
                price=Decimal("199.00"),
                version=Listing.version + 1,
                sync_state=ListingSyncState.pending,
            )
        )
        self.db.commit()

    def set_quantity(self, external_id: str, quantity: int) -> None:
        """Pass through."""
        self.inner.set_quantity(external_id, quantity)

    def withdraw(self, external_id: str) -> None:
        """Pass through."""
        self.inner.withdraw(external_id)

    def orders_since(self, since: datetime | None) -> list[RemoteOrder]:
        """Pass through."""
        return self.inner.orders_since(since)

    def shop_choices(self) -> ShopChoices:
        """Pass through."""
        return self.inner.shop_choices()

    def search_categories(self, text: str) -> list[tuple[int, str]]:
        """Pass through."""
        return self.inner.search_categories(text)


def test_changed_during_send_stays_pending(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A listing that moved while Etsy was asked is left pending for the next send."""
    _body, _store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    on_etsy = _listing(db, etsy_id)
    on_etsy.sync_state = ListingSyncState.pending
    db.commit()

    def changing(connection: MarketplaceConnection) -> MarketplaceClient:
        """A client whose price call races an edit."""
        inner = EtsyClient(connection, transport=fake.transport)
        return _ChangesMidCall(inner, db, etsy_id)

    [result] = sync.push(db, [etsy_id], client_for=changing)

    assert result.ok is False
    after = _listing(db, etsy_id)
    assert after.sync_state is ListingSyncState.pending
    assert after.price == Decimal("199.00")

    sync.push(db, [etsy_id], client_for=_clients(fake))

    [remote] = fake.listings.values()
    assert remote.price == Decimal("199.00")
    assert _listing(db, etsy_id).sync_state is ListingSyncState.ok


def test_listing_being_sent_elsewhere_is_skipped(
    client: TestClient,
    db: Session,
    engine: Engine,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """Two senders never send one listing at once: the second leaves it pending."""
    _body, _store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    on_etsy = _listing(db, etsy_id)
    on_etsy.sync_state = ListingSyncState.pending
    db.commit()
    before = len(fake.requests)

    with engine.connect() as other:
        other.execute(select(func.pg_advisory_lock(sync.SEND_LOCK, etsy_id)))
        try:
            [result] = sync.push(db, [etsy_id], client_for=_clients(fake))
        finally:
            other.execute(select(func.pg_advisory_unlock(sync.SEND_LOCK, etsy_id)))

    assert result.ok is False
    assert fake.requests[before:] == []
    assert _listing(db, etsy_id).sync_state is ListingSyncState.pending


def _clients(fake: FakeEtsy) -> sync.ClientFor:
    """Etsy clients over the fake."""
    return sync.clients_over(fake.transport)


def test_checkout_sends_after_the_answer(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    admin_user: User,
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A store order answers without asking Etsy; the send runs afterwards."""
    _body, store_id, etsy_id = _offer_both(client, admin_headers, coin, store, etsy)
    [remote] = fake.listings.values()
    buyer = Customer(display_name="Walk-in Buyer", email=None)
    db.add(buyer)
    db.commit()
    asked: list[str] = []

    def recording(connection: MarketplaceConnection) -> MarketplaceClient:
        """The fake Etsy's client, noting that it was asked for."""
        asked.append(connection.provider)
        return EtsyClient(connection, transport=fake.transport)

    background = BackgroundTasks()
    body = AdminOrderCreate(items=[AdminOrderLineIn(listing_id=store_id, quantity=1)])

    place_order_for_customer(buyer.id, body, db, admin_user, recording, background)

    assert asked == []
    assert remote.quantity == 1
    assert _listing(db, etsy_id).sync_state is ListingSyncState.pending
    assert len(background.tasks) == 1

    for task in background.tasks:
        task.func(*task.args, **task.kwargs)

    assert asked == ["etsy"]
    assert remote.quantity == 0
    assert _listing(db, etsy_id).sync_state is ListingSyncState.ok


def _choice_missing(db: Session, venue: SalesVenue, key: str) -> None:
    """Take one shop choice off the venue's connection."""
    connection = _connection(db, venue)
    connection.settings = {
        name: value for name, value in connection.settings.items() if name != key
    }
    db.commit()


def _offer(
    client: TestClient, headers: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    """Offer through the console; the 409's body."""
    response = client.post("/api/offers", json=body, headers=headers)
    assert response.status_code == 409, response.text
    refused: dict[str, Any] = response.json()
    return refused


def _listings_of(db: Session, item: InventoryItem) -> int:
    """How many listings the item has ever had."""
    db.expire_all()
    return int(
        db.scalar(
            select(func.count(Listing.id)).where(Listing.inventory_item_id == item.id)
        )
        or 0
    )


def test_offer_refused_until_shop_choices_made(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A missing shop choice refuses the whole offer, the store's part too."""
    _choice_missing(db, etsy, "shipping_profile_id")

    refused = _offer(
        client,
        admin_headers,
        {
            "venue_ids": [store.id, etsy.id],
            "items": [{"item_id": coin.id, "price": "125.00"}],
        },
    )

    assert refused["detail"] == (
        "Choose a shipping profile for Etsy on the Marketplaces page first"
    )
    assert _listings_of(db, coin) == 0
    assert fake.requests == []


def test_offer_refused_without_a_shop(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coin: InventoryItem,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A connection with no shop signed in refuses an offer on it."""
    connection = _connection(db, etsy)
    connection.shop_id = None
    db.commit()

    refused = _offer(
        client,
        admin_headers,
        {"venue": "etsy", "items": [{"item_id": coin.id, "price": "125.00"}]},
    )

    assert "Marketplaces page" in refused["detail"]
    assert _listings_of(db, coin) == 0
    assert fake.requests == []


def test_item_without_photo_refused_whole(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """An item Etsy cannot take refuses the batch; no store listing is made."""
    refused = _offer(
        client,
        admin_headers,
        {
            "venue_ids": [store.id, etsy.id],
            "items": [{"item_id": received_item.id, "price": "125.00"}],
        },
    )

    [entry] = refused["refused"]
    assert entry["item_code"] == received_item.item_code
    assert "no photograph" in entry["reason"]
    assert _listings_of(db, received_item) == 0
    assert fake.requests == []


def test_lot_refused_on_connected_platform(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot_of_three: SalesLot,
    store: SalesVenue,
    etsy: SalesVenue,
    fake: FakeEtsy,
) -> None:
    """A lot is never listed on Etsy, so never dissolved by a refusal there."""
    lot = {"lot_id": lot_of_three.id, "price": "300.00", "title": "Lot"}
    refused = _offer(client, admin_headers, {"venue": "etsy", **lot})
    assert refused["detail"].startswith("A lot cannot be listed on Etsy")
    # With the store beside it, the request's own shape refuses it first.
    both = client.post(
        "/api/offers",
        json={"venue_ids": [store.id, etsy.id], **lot},
        headers=admin_headers,
    )
    assert both.status_code == 422, both.text

    db.expire_all()
    assert lot_of_three.status is SalesLotStatus.assembling
    assert (
        db.scalar(
            select(func.count(Listing.id)).where(
                Listing.sales_lot_id == lot_of_three.id
            )
        )
        == 0
    )
    assert fake.requests == []
