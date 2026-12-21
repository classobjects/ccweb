# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A store listing's discount price, through the console's API.

The rules themselves are `test_listing_prices.py`; this is that offering,
offering a lot and editing a listing apply them as a 422 a person can read,
and that a listing reports its discount, its state and its price in effect.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import httpx
import pytest
from app.models import Listing, SalesLot, SalesVenue, SalesVenueKind
from app.routers import offers
from app.sales_venues import STORE_CODE
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import ItemFactory, offer_venue_id, patch_current

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def _frozen_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hold the console's "today" at `TODAY`, so a state does not drift."""
    monkeypatch.setattr(offers, "local_today", lambda: TODAY)


def _offer(
    client: TestClient,
    headers: dict[str, str],
    line: dict[str, object],
    *,
    venue: str = STORE_CODE,
    listing_format: str = "fixed_price",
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


def _marketplace(db: Session, code: str) -> SalesVenue:
    """A marketplace other than the store, committed."""
    kind_id = db.scalar(
        select(SalesVenueKind.id).where(SalesVenueKind.code == "marketplace")
    )
    venue = SalesVenue(code=code, name=code.title(), sales_venue_kind_id=kind_id)
    db.add(venue)
    db.commit()
    return venue


def test_a_store_offer_keeps_its_discount_and_reports_it_on_sale(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()

    response = _offer(
        client,
        admin_headers,
        {
            "item_id": item.id,
            "price": "200.00",
            "discount_price": "150.00",
            "discount_starts": "2026-12-01",
            "discount_ends": "2026-12-31",
        },
    )

    assert response.status_code == 201, response.text
    listing = response.json()["listings"][0]
    assert listing["discount_price"] == "150.00"
    assert (listing["discount_starts"], listing["discount_ends"]) == (
        "2026-12-01",
        "2026-12-31",
    )
    assert listing["discount_state"] == "on_sale"
    assert listing["price_in_effect"] == "150.00"


@pytest.mark.parametrize(
    ("starts", "ends", "state", "in_effect"),
    [
        ("2026-12-14", None, "scheduled", "200.00"),
        (None, "2026-12-12", "ended", "200.00"),
        (None, "2026-12-13", "on_sale", "150.00"),
    ],
)
def test_a_listing_reports_its_discount_state(
    client: TestClient,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
    starts: str | None,
    ends: str | None,
    state: str,
    in_effect: str,
) -> None:
    item = make_item()
    listing = _offer(
        client,
        admin_headers,
        {
            "item_id": item.id,
            "price": "200.00",
            "discount_price": "150.00",
            "discount_starts": starts,
            "discount_ends": ends,
        },
    ).json()["listings"][0]

    assert (listing["discount_state"], listing["price_in_effect"]) == (
        state,
        in_effect,
    )


def test_a_listing_with_no_discount_has_no_state(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()
    listing = _offer(
        client, admin_headers, {"item_id": item.id, "price": "200.00"}
    ).json()["listings"][0]

    assert listing["discount_price"] is None
    assert listing["discount_state"] is None
    assert listing["price_in_effect"] == "200.00"


def test_a_discount_on_another_platform_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _marketplace(db, "ebay-sale")

    response = _offer(
        client,
        admin_headers,
        {"item_id": item.id, "price": "200.00", "discount_price": "150.00"},
        venue=venue.code,
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == (
        f"{item.item_code}: Ebay-Sale runs its own sales: a discount price "
        "belongs only in the store"
    )
    assert (
        db.scalar(select(Listing.id).where(Listing.inventory_item_id == item.id))
        is None
    )


def test_a_discount_on_an_auction_is_refused(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    venue = _marketplace(db, "hibid-sale")

    response = _offer(
        client,
        admin_headers,
        {"item_id": item.id, "price": "10.00", "discount_price": "5.00"},
        venue=venue.code,
        listing_format="auction",
    )

    assert response.status_code == 422, response.text
    assert (
        "a discount price belongs only on a fixed-price listing"
        in response.json()["detail"]
    )


def test_a_store_lot_is_discounted_like_an_item(
    client: TestClient, admin_headers: dict[str, str], lot_of_three: SalesLot
) -> None:
    response = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [offer_venue_id(client, admin_headers, STORE_CODE)],
            "lot_id": lot_of_three.id,
            "price": "1200.00",
            "discount_price": "1000.00",
            "discount_ends": "2026-12-31",
            "title": "Three Morgan Dollars",
        },
    )

    assert response.status_code == 201, response.text
    listing = response.json()["listings"][0]
    assert listing["price_in_effect"] == "1000.00"
    assert listing["discount_state"] == "on_sale"


def test_a_discount_on_a_batch_body_is_refused(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()

    response = client.post(
        "/api/offers",
        headers=admin_headers,
        json={
            "venue_ids": [offer_venue_id(client, admin_headers, STORE_CODE)],
            "items": [{"item_id": item.id, "price": "200.00"}],
            "discount_price": "150.00",
        },
    )

    assert response.status_code == 422, response.text
    assert "discount_price: belongs on each item" in response.text


def test_lowering_the_price_to_the_discount_is_refused(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()
    listing = _offer(
        client,
        admin_headers,
        {"item_id": item.id, "price": "200.00", "discount_price": "150.00"},
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"price": "150.00"},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "the discount price (150.00) must be below the price (150.00)"
    )


def test_a_minimum_offer_between_the_discount_and_the_price_is_refused(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()
    listing = _offer(
        client,
        admin_headers,
        {"item_id": item.id, "price": "200.00", "discount_price": "150.00"},
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"minimum_offer": "175.00"},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "the minimum offer (175.00) must be below the discount price (150.00)"
    )


def test_an_edit_sets_replaces_and_clears_the_discount(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()
    listing = _offer(
        client, admin_headers, {"item_id": item.id, "price": "200.00"}
    ).json()["listings"][0]
    url = f"/api/listings/{listing['id']}"

    set_it = patch_current(
        client,
        url,
        headers=admin_headers,
        json={"discount_price": "150.00", "discount_ends": "2026-12-12"},
    )
    assert set_it.status_code == 200, set_it.text
    assert set_it.json()["discount_state"] == "ended"

    replaced = patch_current(
        client, url, headers=admin_headers, json={"discount_ends": "2026-12-20"}
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["price_in_effect"] == "150.00"

    cleared = patch_current(
        client,
        url,
        headers=admin_headers,
        json={"discount_price": None, "discount_starts": None, "discount_ends": None},
    )
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert (body["discount_price"], body["discount_ends"], body["discount_state"]) == (
        None,
        None,
        None,
    )


def test_clearing_the_price_alone_leaves_a_dated_discount_refused(
    client: TestClient, admin_headers: dict[str, str], make_item: ItemFactory
) -> None:
    item = make_item()
    listing = _offer(
        client,
        admin_headers,
        {
            "item_id": item.id,
            "price": "200.00",
            "discount_price": "150.00",
            "discount_ends": "2026-12-31",
        },
    ).json()["listings"][0]

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"discount_price": None},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == "a sale date needs a discount price"


def test_an_ended_listing_s_discount_is_frozen(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    make_item: ItemFactory,
) -> None:
    item = make_item()
    listing = _offer(
        client,
        admin_headers,
        {"item_id": item.id, "price": "200.00", "discount_price": "150.00"},
    ).json()["listings"][0]
    client.post(f"/api/listings/{listing['id']}/end", headers=admin_headers)

    refused = patch_current(
        client,
        f"/api/listings/{listing['id']}",
        headers=admin_headers,
        json={"discount_price": "120.00"},
    )

    assert refused.status_code == 409, refused.text
    db.expire_all()
    assert db.get_one(Listing, listing["id"]).discount_price == Decimal("150.00")
