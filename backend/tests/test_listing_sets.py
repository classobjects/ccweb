# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An item on the store and connected platforms at once (`app.listing_sets`).

The rules are the spec's *Several platforms at once*, *One price* and *Sold
everywhere, pages kept* (`docs/specs/marketplace-listings-design.md`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from decimal import Decimal

import pytest
from app import image_store, listing_sets, offering_writes
from app.config import settings
from app.listing_prices import ListingPricesRefused
from app.main import app
from app.models import (
    ClaimState,
    InventoryItem,
    ItemImage,
    Listing,
    ListingEndReason,
    ListingFormat,
    ListingStatus,
    ListingStatusHistory,
    ListingSyncState,
    MarketplaceConnection,
    OfferClaim,
    SalesLot,
    SalesLotStatus,
    SalesVenue,
    SalesVenueKind,
    User,
)
from app.offer_titles import composed_title
from app.offering_writes import OfferRefused
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.sales_venues import store_venue_id
from app.sales_writes import record_sale
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import ItemFactory, make_jpeg
from tests.etsy_fake import hold_sends

VenueFactory = Callable[..., SalesVenue]


@pytest.fixture(autouse=True)
def _sends_wait() -> Iterator[None]:
    """The routes here send nothing: what they mark pending stays pending.

    Sending is `app.marketplaces.sync`'s, tested in `test_marketplace_sync`;
    these tests are of what a route marks.
    """
    app.dependency_overrides[marketplaces_router.market_clients] = lambda: hold_sends
    yield
    app.dependency_overrides.pop(marketplaces_router.market_clients, None)


@pytest.fixture
def make_venue(db: Session) -> VenueFactory:
    """Factory for marketplace platforms, connected or hand-managed."""

    def _make(
        code: str,
        name: str,
        *,
        connected: bool = True,
        enabled: bool = True,
        signed_out: bool = False,
    ) -> SalesVenue:
        """A marketplace platform; with a connection unless `connected` is off."""
        venue = SalesVenue(
            code=code,
            name=name,
            sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
        )
        db.add(venue)
        db.flush()
        if connected:
            db.add(
                MarketplaceConnection(
                    sales_venue_id=venue.id,
                    provider="etsy",
                    is_enabled=enabled,
                    signed_out=signed_out,
                    # Ready to list: a shop and its four choices.
                    shop_id="5550001",
                    settings={
                        "categories": {"coin": 3},
                        "shipping_profile_id": 11,
                        "return_policy_id": 21,
                        "readiness_state_id": 31,
                    },
                )
            )
            db.flush()
        return venue

    return _make


@pytest.fixture
def etsy(make_venue: VenueFactory) -> SalesVenue:
    """Etsy, connected: enabled and signed in."""
    return make_venue("etsy", "Etsy")


@pytest.fixture
def store(db: Session) -> SalesVenue:
    """The web store."""
    venue = db.get(SalesVenue, store_venue_id(db))
    assert venue is not None
    return venue


def _offer(
    db: Session, item: InventoryItem, venue: SalesVenue, price: str = "100.00"
) -> Listing:
    """Offer one item at a fixed price on one platform."""
    return offering_writes.offer(
        db,
        item=item,
        venue=venue,
        listing_format=ListingFormat.fixed_price,
        price=Decimal(price),
        title="1881-S Morgan Dollar",
        description="",
        external_id=None,
    )


def _active_claims(db: Session, item: InventoryItem) -> list[OfferClaim]:
    """The item's active claims, in id order."""
    return list(
        db.scalars(
            select(OfferClaim)
            .where(
                OfferClaim.inventory_item_id == item.id,
                OfferClaim.state == ClaimState.active,
            )
            .order_by(OfferClaim.id)
        ).all()
    )


def _last_note(db: Session, listing: Listing) -> str | None:
    """The note on the listing's latest status history row."""
    return db.scalar(
        select(ListingStatusHistory.note)
        .where(ListingStatusHistory.listing_id == listing.id)
        .order_by(ListingStatusHistory.id.desc())
        .limit(1)
    )


# --------------------------------------------------------------------------
# Connected
# --------------------------------------------------------------------------


def test_connected_means_enabled_and_signed_in(
    db: Session, make_venue: VenueFactory
) -> None:
    """A connection that is off or signed out does not make a platform connected."""
    on = make_venue("etsy-on", "Etsy on")
    off = make_venue("etsy-off", "Etsy off", enabled=False)
    out = make_venue("etsy-out", "Etsy out", signed_out=True)
    none = make_venue("hand", "By hand", connected=False)

    assert listing_sets.is_connected(db, on.id)
    assert not listing_sets.is_connected(db, off.id)
    assert not listing_sets.is_connected(db, out.id)
    assert not listing_sets.is_connected(db, none.id)


# --------------------------------------------------------------------------
# Offering
# --------------------------------------------------------------------------


def test_offer_store_and_etsy_together(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """Both listings stay active, each with its own active claim, at one price."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    db.flush()
    db.refresh(in_store)

    assert in_store.status is ListingStatus.active
    assert on_etsy.status is ListingStatus.active
    assert in_store.paused_by_listing_id is None
    assert in_store.price == on_etsy.price == Decimal("100.00")
    claims = _active_claims(db, received_item)
    assert [claim.listing_id for claim in claims] == [in_store.id, on_etsy.id]
    assert on_etsy.sync_state is ListingSyncState.pending
    assert in_store.sync_state is None
    assert listing_sets.set_of(db, in_store) == [in_store, on_etsy]


def test_offer_etsy_first_then_store_joins_the_set(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """The order the platforms are offered in does not matter."""
    on_etsy = _offer(db, received_item, etsy)
    in_store = _offer(db, received_item, store, "250.00")

    assert on_etsy.status is ListingStatus.active
    assert in_store.status is ListingStatus.active
    assert in_store.price == Decimal("100.00")


def test_offer_takes_existing_set_price(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """A platform joining a set takes the set's price, not the one it was given."""
    _offer(db, received_item, store, "100.00")
    on_etsy = _offer(db, received_item, etsy, "150.00")

    assert on_etsy.price == Decimal("100.00")


def test_a_second_listing_on_one_connected_platform_is_refused(
    db: Session, received_item: InventoryItem, etsy: SalesVenue
) -> None:
    """One active listing per platform, connected or not."""
    first = _offer(db, received_item, etsy)

    with pytest.raises(OfferRefused) as refused:
        _offer(db, received_item, etsy)
    assert refused.value.reason == f"is already offered on Etsy, listing #{first.id}"


def test_hand_managed_refused_while_on_connected(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    ebay_venue: SalesVenue,
) -> None:
    """A hand-managed platform waits until every connected listing has ended."""
    _offer(db, received_item, store)
    _offer(db, received_item, etsy)

    with pytest.raises(OfferRefused) as refused:
        _offer(db, received_item, ebay_venue)
    assert "end it everywhere first" in refused.value.reason
    assert refused.value.reason == "is for sale on Etsy: end it everywhere first"


def test_connected_refused_while_on_hand_managed(
    db: Session, received_item: InventoryItem, etsy: SalesVenue, ebay_venue: SalesVenue
) -> None:
    """An item on a hand-managed platform joins no set until that offer ends."""
    on_ebay = _offer(db, received_item, ebay_venue)

    with pytest.raises(OfferRefused) as refused:
        _offer(db, received_item, etsy)
    assert (
        refused.value.reason
        == f"is active on eBay, listing #{on_ebay.id}: end it first"
    )


def test_hand_managed_still_pauses_the_store_listing(
    db: Session, received_item: InventoryItem, store: SalesVenue, ebay_venue: SalesVenue
) -> None:
    """Today's rule for a hand-managed platform is unchanged."""
    in_store = _offer(db, received_item, store)
    on_ebay = _offer(db, received_item, ebay_venue, "130.00")
    db.refresh(in_store)

    assert in_store.status is ListingStatus.paused
    assert in_store.paused_by_listing_id == on_ebay.id
    assert on_ebay.price == Decimal("130.00")
    assert on_ebay.sync_state is None


def test_a_signed_out_platform_is_hand_managed(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    make_venue: VenueFactory,
) -> None:
    """Without a usable connection, a platform pauses the store listing as today."""
    signed_out = make_venue("etsy", "Etsy", signed_out=True)
    in_store = _offer(db, received_item, store)
    elsewhere = _offer(db, received_item, signed_out)
    db.refresh(in_store)

    assert in_store.status is ListingStatus.paused
    assert elsewhere.sync_state is None


# --------------------------------------------------------------------------
# One price
# --------------------------------------------------------------------------


def test_set_price_changes_all_and_marks_pending(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """The new price lands on every listing; the connected one waits to be sent."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    on_etsy.sync_state = ListingSyncState.ok
    db.flush()

    changed = listing_sets.set_price(db, in_store, Decimal("120.00"))

    assert changed == [in_store, on_etsy]
    assert in_store.price == on_etsy.price == Decimal("120.00")
    assert on_etsy.sync_state is ListingSyncState.pending
    assert in_store.sync_state is None


def test_set_price_refuses_a_price_another_listing_cannot_take(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """The store's minimum offer still has to sit below the set's price."""
    in_store = offering_writes.offer(
        db,
        item=received_item,
        venue=store,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("100.00"),
        minimum_offer=Decimal("90.00"),
        title="",
        description="",
        external_id=None,
    )
    on_etsy = _offer(db, received_item, etsy)

    with pytest.raises(ListingPricesRefused) as refused:
        listing_sets.set_price(db, on_etsy, Decimal("80.00"))
    assert str(refused.value).startswith(f"listing #{in_store.id}: ")


def test_patch_price_changes_the_set(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> None:
    """`PATCH /api/listings/{id}` with a price sets it on the whole set."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    db.commit()

    response = client.patch(
        f"/api/listings/{in_store.id}",
        headers=admin_headers,
        json={"price": "140.00", "title": "Better", "version": in_store.version},
    )
    assert response.status_code == 200, response.text
    assert response.json()["price"] == "140.00"
    assert response.json()["title"] == "Better"
    db.refresh(on_etsy)
    assert on_etsy.price == Decimal("140.00")
    assert on_etsy.sync_state is ListingSyncState.pending
    assert on_etsy.title == "1881-S Morgan Dollar"


# --------------------------------------------------------------------------
# Ending together
# --------------------------------------------------------------------------


def test_sale_ends_set_as_sold(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    make_venue: VenueFactory,
    admin_user: User,
) -> None:
    """A sale on one platform ends the rest as sold through it, pages kept."""
    other = make_venue("whatnot-connected", "Whatnot")
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    on_other = _offer(db, received_item, other)
    on_etsy.sync_state = ListingSyncState.ok
    on_other.sync_state = ListingSyncState.ok
    db.flush()

    record_sale(
        db,
        on_other,
        price=Decimal("100.00"),
        buyer_username="coinfan88",
        external_order_id="R-1",
        fees=[],
        recorded_by=admin_user,
    )
    db.refresh(in_store)
    db.refresh(on_etsy)

    assert on_other.status is ListingStatus.ended
    assert on_other.end_reason is ListingEndReason.sold
    # The platform that sold already knows; nothing to send.
    assert on_other.sync_state is ListingSyncState.ok
    for ended in (in_store, on_etsy):
        assert ended.status is ListingStatus.ended
        assert ended.end_reason is ListingEndReason.sold
        assert _last_note(db, ended) == f"ended: sold through listing #{on_other.id}"
    assert on_etsy.sync_state is ListingSyncState.pending
    assert in_store.sync_state is None
    assert _active_claims(db, received_item) == []
    assert received_item.disposition.code == "sold"


def test_end_one_keeps_others(
    db: Session, received_item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> None:
    """Ending one listing withdraws it alone; the item stays listed."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    on_etsy.sync_state = ListingSyncState.ok
    db.flush()

    offering_writes.end_offer(db, in_store)
    db.refresh(on_etsy)

    assert in_store.status is ListingStatus.ended
    assert in_store.end_reason is ListingEndReason.withdrawn
    assert on_etsy.status is ListingStatus.active
    assert on_etsy.end_reason is None
    assert on_etsy.sync_state is ListingSyncState.ok
    assert [claim.listing_id for claim in _active_claims(db, received_item)] == [
        on_etsy.id
    ]
    db.refresh(received_item)
    assert received_item.disposition.code == "listed"


def test_end_everywhere_ends_set_withdrawn(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    admin_user: User,
) -> None:
    """End everywhere withdraws the whole set, and the item goes back to held."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    on_etsy.sync_state = ListingSyncState.ok
    db.flush()

    ended = listing_sets.end_everywhere(db, on_etsy, by=admin_user)

    assert ended == [in_store, on_etsy]
    for row in (in_store, on_etsy):
        assert row.status is ListingStatus.ended
        assert row.end_reason is ListingEndReason.withdrawn
    assert on_etsy.sync_state is ListingSyncState.pending
    assert _active_claims(db, received_item) == []
    db.refresh(received_item)
    assert received_item.disposition.code == "held"


def test_end_everywhere_on_an_ended_listing_leaves_the_new_set(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    admin_user: User,
) -> None:
    """An old, ended listing is no door onto the item's current set."""
    old = _offer(db, received_item, store)
    offering_writes.end_offer(db, old)
    in_store = _offer(db, received_item, store, "200.00")
    on_etsy = _offer(db, received_item, etsy)

    assert listing_sets.set_of(db, old) == [old]
    assert listing_sets.end_everywhere(db, old, by=admin_user) == []
    assert in_store.status is ListingStatus.active
    assert on_etsy.status is ListingStatus.active


def test_patch_price_of_a_paused_store_listing_leaves_the_other_offer(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    ebay_venue: SalesVenue,
) -> None:
    """A store listing paused for eBay is in no set: its price is its own."""
    in_store = _offer(db, received_item, store)
    on_ebay = _offer(db, received_item, ebay_venue, "130.00")
    db.commit()
    db.refresh(in_store)
    assert in_store.status is ListingStatus.paused

    response = client.patch(
        f"/api/listings/{in_store.id}",
        headers=admin_headers,
        json={"price": "90.00", "version": in_store.version},
    )

    assert response.status_code == 200, response.text
    assert response.json()["price"] == "90.00"
    db.refresh(on_ebay)
    assert on_ebay.price == Decimal("130.00")


def test_patch_of_an_ended_listing_leaves_the_new_set(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> None:
    """Resending an ended listing's price with a new number changes nothing else."""
    old = _offer(db, received_item, store)
    offering_writes.end_offer(db, old)
    in_store = _offer(db, received_item, store, "200.00")
    on_etsy = _offer(db, received_item, etsy)
    db.commit()
    db.refresh(old)

    response = client.patch(
        f"/api/listings/{old.id}",
        headers=admin_headers,
        json={"price": "100.00", "external_id": "X1", "version": old.version},
    )

    assert response.status_code == 200, response.text
    assert response.json()["external_id"] == "X1"
    db.refresh(in_store)
    db.refresh(on_etsy)
    assert in_store.price == on_etsy.price == Decimal("200.00")


def test_end_everywhere_route(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> None:
    """End everywhere's route ends the set and answers with the listing named."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    db.commit()

    response = client.post(
        f"/api/listings/{in_store.id}/end-everywhere", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["id"] == in_store.id
    assert response.json()["status"] == "ended"
    db.refresh(on_etsy)
    assert on_etsy.status is ListingStatus.ended
    assert on_etsy.end_reason is ListingEndReason.withdrawn


def test_end_everywhere_is_admin_only(
    client: TestClient, customer_headers: dict[str, str]
) -> None:
    """The route answers only an administrator."""
    assert client.post("/api/listings/1/end-everywhere").status_code == 401
    assert (
        client.post(
            "/api/listings/1/end-everywhere", headers=customer_headers
        ).status_code
        == 403
    )


# --------------------------------------------------------------------------
# The offers endpoint
# --------------------------------------------------------------------------


def test_offers_endpoint_takes_several_venues(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> None:
    """`venue_ids` offers one item on the store and Etsy in one request."""
    # Etsy takes an item with a photograph (`sync.cannot_take`).
    image = image_store.ingest(db, make_jpeg(color=(9, 9, 9)), "coin.jpg")
    db.add(
        ItemImage(
            inventory_item_id=received_item.id, image_id=image.id, is_primary=True
        )
    )
    db.commit()
    response = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [store.id, etsy.id],
            "items": [{"item_id": received_item.id, "price": "75.00"}],
        },
    )
    assert response.status_code == 201, response.text
    rows = response.json()["listings"]
    assert sorted(row["venue"] for row in rows) == ["etsy", "store"]
    assert {row["price"] for row in rows} == {"75.00"}
    assert {row["status"] for row in rows} == {"active"}


def test_offers_endpoint_refuses_several_venues_with_a_hand_managed_one(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    ebay_venue: SalesVenue,
) -> None:
    """Only connected platforms join the store in one request."""
    db.commit()
    response = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [store.id, ebay_venue.id],
            "items": [{"item_id": received_item.id, "price": "75.00"}],
        },
    )
    assert response.status_code == 422, response.text
    assert "eBay is not connected" in response.json()["detail"]


def test_listing_list_names_the_rest_of_the_set_and_its_sync(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
) -> None:
    """Each row names the other platforms in its set, and how its send went."""
    in_store = _offer(db, received_item, store)
    on_etsy = _offer(db, received_item, etsy)
    on_etsy.sync_state = ListingSyncState.failed
    on_etsy.sync_error = "Etsy answered 503"
    db.commit()

    response = client.get(
        "/api/listings", headers=admin_headers, params={"item_id": received_item.id}
    )
    assert response.status_code == 200, response.text
    rows = {row["id"]: row for row in response.json()}
    assert rows[in_store.id]["set_venue_names"] == ["Etsy"]
    assert rows[on_etsy.id]["set_venue_names"] == ["Web store"]
    assert rows[in_store.id]["sync_state"] is None
    assert rows[on_etsy.id]["sync_state"] == "failed"
    assert rows[on_etsy.id]["sync_error"] == "Etsy answered 503"
    assert rows[on_etsy.id]["end_reason"] is None

    offering_writes.end_offer(db, on_etsy)
    db.commit()
    rows = {
        row["id"]: row
        for row in client.get(
            "/api/listings",
            headers=admin_headers,
            params={"item_id": received_item.id, "status": "all"},
        ).json()
    }
    # Ended, it is in no set, and the store listing is alone again.
    assert rows[on_etsy.id]["set_venue_names"] == []
    assert rows[on_etsy.id]["end_reason"] == "withdrawn"
    assert rows[in_store.id]["set_venue_names"] == []


def test_platform_list_says_which_platforms_are_connected(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    store: SalesVenue,
    etsy: SalesVenue,
    make_venue: VenueFactory,
) -> None:
    """The dialog offers by id, and beside the store only a connected platform."""
    signed_out = make_venue("etsy-two", "Etsy two", signed_out=True)
    db.commit()

    venues = {
        row["code"]: row
        for row in client.get("/api/sales-venues", headers=admin_headers).json()
    }
    assert venues["store"]["id"] == store.id
    assert venues["store"]["connected"] is False
    assert venues["store"]["connection_id"] is None
    assert venues["etsy"]["connected"] is True
    assert venues["etsy"]["connection_id"] is not None
    assert venues["etsy-two"]["id"] == signed_out.id
    assert venues["etsy-two"]["connected"] is False
    assert venues["etsy-two"]["connection_id"] is not None
    # The longest title a connected marketplace takes; no other has one.
    assert venues["etsy"]["title_max"] == 140
    assert venues["store"]["title_max"] is None
    assert venues["etsy-two"]["title_max"] is None


def test_offer_titles_carry_the_price_divisor(
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dialog's suggested price is the target / `MARKET_PRICE_DIVISOR`."""
    monkeypatch.setattr(settings, "market_price_divisor", Decimal("0.85"))
    response = client.get(
        "/api/offers/titles",
        headers=admin_headers,
        params={"item_ids": [received_item.id]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["market_price_divisor"] == "0.85"


def test_offer_titles_carry_a_short_title(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    received_item: InventoryItem,
) -> None:
    """The title built from the facts, for where the longer one does not fit."""
    received_item.description = "The owner's own long wording. " * 5
    db.commit()
    answer = client.get(
        "/api/offers/titles",
        headers=admin_headers,
        params={"item_ids": [received_item.id]},
    ).json()
    key = str(received_item.id)
    assert answer["titles"][key] == received_item.description.strip()
    assert answer["short_titles"][key] == composed_title(db, received_item)


def test_offer_titles_carry_the_set_price_of_an_item_for_sale(
    db: Session,
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    store: SalesVenue,
    etsy: SalesVenue,
    ebay_venue: SalesVenue,
) -> None:
    """The price an offer joining the set takes; absent for an item in none."""
    in_set = make_item()
    _offer(db, in_set, store, "117.65")
    _offer(db, in_set, etsy, "117.65")
    alone = make_item()
    # On a hand-managed platform only: no set to join, nothing shown.
    _offer(db, alone, ebay_venue, "50.00")
    ended = make_item()
    offering_writes.end_offer(db, _offer(db, ended, store, "30.00"))
    db.commit()

    response = client.get(
        "/api/offers/titles",
        headers=admin_headers,
        params={"item_ids": [in_set.id, alone.id, ended.id]},
    )
    assert response.status_code == 200, response.text
    sets = response.json()["set_prices"]
    assert sets == {
        str(in_set.id): {"price": "117.65", "venue_names": ["Web store", "Etsy"]}
    }


def test_offers_endpoint_names_venues_by_id_only(
    client: TestClient, admin_headers: dict[str, str], store: SalesVenue
) -> None:
    """The old single `venue` code is refused, and so is naming no platform."""
    item = {"item_id": 1, "price": "1.00"}
    old = client.post(
        "/api/offers",
        headers=admin_headers,
        json={"venue": "store", "venue_ids": [store.id], "items": [item]},
    )
    neither = client.post("/api/offers", headers=admin_headers, json={"items": [item]})
    empty = client.post(
        "/api/offers", headers=admin_headers, json={"venue_ids": [], "items": [item]}
    )
    assert old.status_code == 422
    assert neither.status_code == 422
    assert empty.status_code == 422


# --------------------------------------------------------------------------
# Lots
# --------------------------------------------------------------------------


def test_lot_listing_unchanged(
    db: Session,
    lot_of_three: SalesLot,
    store: SalesVenue,
    etsy: SalesVenue,
    admin_user: User,
) -> None:
    """A lot is still offered on one platform; its set is itself."""
    on_etsy = offering_writes.offer(
        db,
        lot=lot_of_three,
        venue=etsy,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("1000.00"),
        title="Three Morgan Dollars",
        description="",
        external_id=None,
    )
    member = lot_of_three.members[0].item

    assert listing_sets.set_of(db, on_etsy) == [on_etsy]
    with pytest.raises(OfferRefused) as refused:
        _offer(db, member, store)
    assert "end or dissolve the lot" in refused.value.reason

    ended = listing_sets.end_everywhere(db, on_etsy, by=admin_user)

    assert ended == [on_etsy]
    assert on_etsy.end_reason is ListingEndReason.withdrawn
    assert lot_of_three.status is SalesLotStatus.dissolved
