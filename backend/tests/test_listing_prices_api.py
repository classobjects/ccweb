# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A listing's Buy It Now price and minimum offer, through the API.

The rules themselves are `test_listing_prices.py`; this is that every path
which writes a listing's prices applies them as a 422 a person can read,
never as a constraint violation.
"""

from __future__ import annotations

from decimal import Decimal

import httpx
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    Listing,
    SalesLot,
    SalesVenue,
    SalesVenueKind,
    User,
)
from app.order_writes import customer_for_user
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import ItemFactory, offer_venue_id, patch_current
from tests.conftest import build_listing


def _venue(db: Session, code: str, *, supports_buy_now: bool) -> SalesVenue:
    """A marketplace, committed, that does or does not offer Buy It Now."""
    kind_id = db.scalar(
        select(SalesVenueKind.id).where(SalesVenueKind.code == "marketplace")
    )
    venue = SalesVenue(
        code=code,
        name=code.title(),
        sales_venue_kind_id=kind_id,
        supports_buy_now=supports_buy_now,
    )
    db.add(venue)
    db.commit()
    return venue


def _offer(
    client: TestClient,
    headers: dict[str, str],
    venue: str,
    listing_format: str,
    line: dict[str, object],
) -> httpx.Response:
    """Offer one item, with the prices `line` carries."""
    return client.post(
        "/api/offers",
        headers=headers,
        json={
            "venue_ids": [offer_venue_id(client, headers, venue)],
            "format": listing_format,
            "items": [line],
        },
    )


def test_an_auction_keeps_its_buy_it_now(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-bin", supports_buy_now=True)

    response = _offer(
        client,
        admin_headers,
        venue.code,
        "auction",
        {"item_id": item.id, "price": "10.00", "buy_now_price": "150.00"},
    )

    assert response.status_code == 201, response.text
    listing = response.json()["listings"][0]
    assert (listing["price"], listing["buy_now_price"]) == ("10.00", "150.00")
    assert listing["minimum_offer"] is None


def test_a_fixed_price_listing_keeps_its_minimum_offer(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-min", supports_buy_now=False)

    response = _offer(
        client,
        admin_headers,
        venue.code,
        "fixed_price",
        {"item_id": item.id, "price": "200.00", "minimum_offer": "150.00"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["listings"][0]["minimum_offer"] == "150.00"


def test_buy_it_now_on_a_platform_without_it_is_refused_by_name(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "hibid-bin", supports_buy_now=False)

    response = _offer(
        client,
        admin_headers,
        venue.code,
        "auction",
        {"item_id": item.id, "price": "10.00", "buy_now_price": "150.00"},
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == (
        f"{item.item_code}: Hibid-Bin does not offer Buy It Now: tick Supports "
        "Buy It Now on its platform first"
    )
    assert (
        db.scalar(select(Listing.id).where(Listing.inventory_item_id == item.id))
        is None
    )


def test_buy_it_now_on_a_fixed_price_offer_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-fixed-bin", supports_buy_now=True)

    response = _offer(
        client,
        admin_headers,
        venue.code,
        "fixed_price",
        {"item_id": item.id, "price": "10.00", "buy_now_price": "150.00"},
    )

    assert response.status_code == 422, response.text
    assert "Buy It Now belongs only on an auction" in response.json()["detail"]


def test_a_minimum_offer_on_an_auction_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-auction-min", supports_buy_now=True)

    response = _offer(
        client,
        admin_headers,
        venue.code,
        "auction",
        {"item_id": item.id, "price": "10.00", "minimum_offer": "5.00"},
    )

    assert response.status_code == 422, response.text
    assert (
        "a minimum offer belongs only on a fixed-price listing"
        in (response.json()["detail"])
    )


def test_lowering_the_price_to_the_minimum_offer_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    """Judged on the prices as they would stand, not on the edit alone."""
    item = make_item()
    venue = _venue(db, "ebay-lower", supports_buy_now=False)
    listing = _offer(
        client,
        admin_headers,
        venue.code,
        "fixed_price",
        {"item_id": item.id, "price": "200.00", "minimum_offer": "150.00"},
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"price": "150.00"},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "the minimum offer (150.00) must be below the price (150.00)"
    )


def test_raising_the_starting_bid_to_buy_it_now_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-raise", supports_buy_now=True)
    listing = _offer(
        client,
        admin_headers,
        venue.code,
        "auction",
        {"item_id": item.id, "price": "10.00", "buy_now_price": "150.00"},
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"price": "150.00"},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "Buy It Now (150.00) must be above the starting bid (150.00)"
    )


def test_an_edit_sets_and_clears_the_minimum_offer(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "shop-min", supports_buy_now=False)
    listing = _offer(
        client,
        admin_headers,
        venue.code,
        "fixed_price",
        {"item_id": item.id, "price": "200.00"},
    ).json()["listings"][0]
    url = f"/api/listings/{listing['id']}"

    set_it = patch_current(
        client, url, headers=admin_headers, json={"minimum_offer": "120.00"}
    )
    assert set_it.status_code == 200, set_it.text
    assert set_it.json()["minimum_offer"] == "120.00"

    cleared = patch_current(
        client, url, headers=admin_headers, json={"minimum_offer": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["minimum_offer"] is None


def test_an_ended_listing_s_prices_are_frozen(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-ended-prices", supports_buy_now=False)
    listing = _offer(
        client,
        admin_headers,
        venue.code,
        "fixed_price",
        {"item_id": item.id, "price": "200.00", "minimum_offer": "150.00"},
    ).json()["listings"][0]
    client.post(f"/api/listings/{listing['id']}/end", headers=admin_headers)

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"minimum_offer": "100.00"},
    )

    assert refused.status_code == 409, refused.text
    db.expire_all()
    assert db.get_one(Listing, listing["id"]).minimum_offer == Decimal("150.00")


def test_a_platform_says_whether_it_offers_buy_it_now(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    venue = _venue(db, "ebay-setting", supports_buy_now=False)

    response = patch_current(
        client,
        f"/api/sales-venues/{venue.code}",
        headers=admin_headers,
        json={"supports_buy_now": True},
    )

    assert response.status_code == 200, response.text
    assert response.json()["supports_buy_now"] is True


def test_a_store_listing_may_accept_offers(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    response = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [offer_venue_id(client, admin_headers, "store")],
            "format": "fixed_price",
            "accepts_offers": True,
            "items": [{"item_id": item.id, "price": "200.00"}],
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["listings"][0]["accepts_offers"] is True


def test_accepting_offers_elsewhere_is_refused_with_words(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-offers", supports_buy_now=False)

    refused = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [venue.id],
            "accepts_offers": True,
            "items": [{"item_id": item.id, "price": "200.00"}],
        },
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "Ebay-Offers takes no offers through the store: only a store listing "
        "accepts offers"
    )
    assert (
        db.scalar(select(Listing.id).where(Listing.inventory_item_id == item.id))
        is None
    )


def test_a_lot_listing_cannot_accept_offers(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    lot_of_three: SalesLot,
) -> None:
    db.commit()
    refused = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [offer_venue_id(client, admin_headers, "store")],
            "lot_id": lot_of_three.id,
            "price": "500.00",
            "title": "Three coins",
            "accepts_offers": True,
        },
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == "A lot listing does not take offers"


def test_an_edit_turns_offers_on_and_off(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    customer_user: User,
) -> None:
    listing = build_listing(db, price=Decimal("100.00"), quantity_available=1)
    url = f"/api/listings/{listing.id}"

    on = patch_current(
        client, url, headers=admin_headers, json={"accepts_offers": True}
    )
    assert on.status_code == 200, on.text
    assert on.json()["accepts_offers"] is True

    offer = BuyerOffer(
        listing_id=listing.id, customer_id=customer_for_user(db, customer_user).id
    )
    db.add(offer)
    db.commit()
    off = patch_current(
        client, url, headers=admin_headers, json={"accepts_offers": False}
    )
    assert off.status_code == 200, off.text
    assert off.json()["accepts_offers"] is False
    db.expire_all()
    assert db.get_one(BuyerOffer, offer.id).status is BuyerOfferStatus.open

    null = patch_current(
        client, url, headers=admin_headers, json={"accepts_offers": None}
    )
    assert null.status_code == 422, null.text


def test_an_auction_cannot_be_edited_to_accept_offers(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _venue(db, "ebay-auction-offers", supports_buy_now=False)
    listing = _offer(
        client,
        admin_headers,
        venue.code,
        "auction",
        {"item_id": item.id, "price": "10.00"},
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"accepts_offers": True},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == "Only a fixed-price listing accepts offers"
    db.expire_all()
    assert db.get_one(Listing, listing["id"]).accepts_offers is False
