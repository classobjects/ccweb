# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A store listing that ended sold keeps its public page; a withdrawn one does not."""

from __future__ import annotations

from collections.abc import Callable

from app import offering_writes
from app.models import Listing, ListingEndReason, SalesVenue, SalesVenueKind
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import post_order

#: Fields that would say who bought, where, or when. None may appear.
_PRIVATE = ("buyer", "platform", "venue", "ended_at", "end_reason", "sold_at")


def _ended(
    make_listing: Callable[..., Listing],
    db: Session,
    reason: ListingEndReason | None,
    **overrides: object,
) -> Listing:
    """A store listing ended for `reason`."""
    listing = make_listing(is_active=False, **overrides)
    listing.end_reason = reason
    db.commit()
    return listing


def test_sold_elsewhere_page_public(
    client: TestClient, make_listing: Callable[..., Listing], db: Session
) -> None:
    """A sold-through store listing is served to anyone, as Sold, with its price."""
    listing = _ended(make_listing, db, ListingEndReason.sold)

    response = client.get(f"/api/catalog/{listing.id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_sold"] is True
    assert body["price"] == "189.00"
    assert body["title"]
    assert not [key for key in body if any(word in key for word in _PRIVATE)]
    assert body["updated_at"] is None


def test_a_sold_entry_carries_no_date_for_a_stranger_but_does_for_the_owner(
    client: TestClient,
    make_listing: Callable[..., Listing],
    admin_headers: dict[str, str],
    db: Session,
) -> None:
    """`updated_at` is about the sale date: blank on sold entries, page and list."""
    sold_elsewhere = _ended(make_listing, db, ListingEndReason.sold)
    sold_here = make_listing(quantity_available=0)
    on_sale = make_listing(quantity_available=2)

    for sold in (sold_elsewhere, sold_here):
        assert client.get(f"/api/catalog/{sold.id}").json()["updated_at"] is None
    listed = {row["id"]: row for row in client.get("/api/catalog").json()["items"]}
    assert listed[sold_elsewhere.id]["updated_at"] is None
    assert listed[sold_here.id]["updated_at"] is None
    assert listed[on_sale.id]["updated_at"] is not None
    assert client.get(f"/api/catalog/{on_sale.id}").json()["updated_at"] is not None

    owner = client.get(f"/api/catalog/{sold_elsewhere.id}", headers=admin_headers)
    assert owner.json()["updated_at"] is not None


def test_withdrawn_page_still_410(
    client: TestClient, make_listing: Callable[..., Listing], db: Session
) -> None:
    """Only a sale keeps a page: withdrawn, or ended with no reason, is gone."""
    withdrawn = _ended(make_listing, db, ListingEndReason.withdrawn)
    unexplained = _ended(make_listing, db, None)

    for listing in (withdrawn, unexplained):
        refused = client.get(f"/api/catalog/{listing.id}")
        assert refused.status_code == 410, refused.text
        assert refused.json() == {"detail": "This listing is no longer for sale"}


def test_a_sold_page_on_another_platform_is_still_not_found(
    client: TestClient, make_listing: Callable[..., Listing], db: Session
) -> None:
    """The shop shows only its own: another venue's sold listing is a 404."""
    kind = db.scalar(
        select(SalesVenueKind.id).where(SalesVenueKind.code == "marketplace")
    )
    other = SalesVenue(
        code="sold-page-test", name="Elsewhere", sales_venue_kind_id=kind
    )
    db.add(other)
    db.commit()
    listing = _ended(make_listing, db, ListingEndReason.sold, sales_venue_id=other.id)

    assert client.get(f"/api/catalog/{listing.id}").status_code == 404
    assert client.get("/api/catalog").json()["total"] == 0


def test_list_includes_sold_unless_in_stock(
    client: TestClient, make_listing: Callable[..., Listing], db: Session
) -> None:
    """Sold shows in the list; "Hide sold items" drops it, stock count or not."""
    on_sale = make_listing(quantity_available=2)
    sold_here = make_listing(quantity_available=0)
    # Ended sold with its stock count untouched: still not for sale.
    sold_elsewhere = _ended(make_listing, db, ListingEndReason.sold)
    _ended(make_listing, db, ListingEndReason.withdrawn)

    everything = client.get("/api/catalog").json()
    assert {row["id"] for row in everything["items"]} == {
        on_sale.id,
        sold_here.id,
        sold_elsewhere.id,
    }
    flags = {row["id"]: row["is_sold"] for row in everything["items"]}
    assert flags == {on_sale.id: False, sold_here.id: True, sold_elsewhere.id: True}

    in_stock = client.get("/api/catalog?in_stock=true").json()
    assert [row["id"] for row in in_stock["items"]] == [on_sale.id]
    assert in_stock["total"] == 1


def test_visible_in_shop_is_the_python_twin_of_its_filters(
    make_listing: Callable[..., Listing], db: Session
) -> None:
    """The row-wise and SQL forms of "may be shown" agree on every ending."""
    active = make_listing()
    sold = _ended(make_listing, db, ListingEndReason.sold)
    withdrawn = _ended(make_listing, db, ListingEndReason.withdrawn)

    shown = set(
        db.scalars(select(Listing.id).where(*offering_writes.shop_visible_filters()))
    )
    for listing in (active, sold, withdrawn):
        assert offering_writes.visible_in_shop(listing) == (listing.id in shown)
    assert shown == {active.id, sold.id}
    # Showing is not selling.
    assert not offering_writes.sellable_in_shop(sold)


def test_a_sold_page_cannot_be_ordered_from(
    client: TestClient,
    make_listing: Callable[..., Listing],
    customer_headers: dict[str, str],
    db: Session,
) -> None:
    """A public sold page is not a way to buy it."""
    listing = _ended(make_listing, db, ListingEndReason.sold, quantity_available=1)

    response = post_order(client, customer_headers, listing.id, 1)

    assert response.status_code == 409, response.text
    assert "not currently for sale" in response.json()["detail"]
