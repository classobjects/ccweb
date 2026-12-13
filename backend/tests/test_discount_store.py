# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A store discount in the catalog, the quote and checkout.

"Today" is held still by monkeypatching `local_today` in each module that
reads it, so a sale's first and last days can be crossed on purpose.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app import order_writes, sale_snapshot
from app.config import settings
from app.models import Listing, SalesLot, SalesOrderItem
from app.routers import catalog, orders
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import ListingFactory

DEC_1 = date(2026, 12, 1)
DEC_31 = date(2026, 12, 31)


class _Clock:
    """The day every reader of `local_today` is told it is."""

    def __init__(self, today: date) -> None:
        """Start the clock at `today`."""
        self.today = today

    def __call__(self) -> date:
        """Today, as this clock has it."""
        return self.today


@pytest.fixture(autouse=True)
def _payments_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Checkout without PayPal, whatever the machine running the tests has set.

    Autouse, so it is in place before the app starts for `client`.
    """
    monkeypatch.setattr(settings, "paypal_client_id", "")
    monkeypatch.setattr(settings, "paypal_client_secret", "")


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Hold "today" at Dec 13, 2026 for the catalog, the quote and checkout."""
    held = _Clock(date(2026, 12, 13))
    for module in (catalog, orders, order_writes, sale_snapshot):
        monkeypatch.setattr(module, "local_today", held)
    return held


def _on_sale(
    make_listing: ListingFactory,
    *,
    starts: date | None = DEC_1,
    ends: date | None = DEC_31,
) -> Listing:
    """A store listing priced 200.00, discounted to 150.00 on these days."""
    return make_listing(
        price=Decimal("200.00"),
        discount_price=Decimal("150.00"),
        discount_starts=starts,
        discount_ends=ends,
    )


def _entry(client: TestClient, listing: Listing) -> dict[str, object]:
    """The catalog's entry for `listing`."""
    response = client.get(f"/api/catalog/{listing.id}")
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


@pytest.mark.usefixtures("clock")
def test_the_catalog_shows_a_running_sale(
    client: TestClient, make_listing: ListingFactory
) -> None:
    listing = _on_sale(make_listing)

    entry = _entry(client, listing)

    assert (entry["price"], entry["regular_price"], entry["sale_ends"]) == (
        "150.00",
        "200.00",
        "2026-12-31",
    )
    listed = client.get("/api/catalog").json()["items"]
    assert next(row for row in listed if row["id"] == listing.id)["price"] == "150.00"


@pytest.mark.usefixtures("clock")
def test_a_sale_with_no_end_shows_no_last_day(
    client: TestClient, make_listing: ListingFactory
) -> None:
    entry = _entry(client, _on_sale(make_listing, starts=None, ends=None))

    assert (entry["price"], entry["regular_price"], entry["sale_ends"]) == (
        "150.00",
        "200.00",
        None,
    )


@pytest.mark.parametrize(
    ("starts", "ends"),
    [(date(2026, 12, 14), None), (None, date(2026, 12, 12))],
    ids=["scheduled", "ended"],
)
@pytest.mark.usefixtures("clock")
def test_the_catalog_hides_a_sale_not_running(
    client: TestClient,
    make_listing: ListingFactory,
    starts: date | None,
    ends: date | None,
) -> None:
    entry = _entry(client, _on_sale(make_listing, starts=starts, ends=ends))

    assert (entry["price"], entry["regular_price"], entry["sale_ends"]) == (
        "200.00",
        None,
        None,
    )


def test_a_store_lot_on_sale_is_priced_like_an_item(
    client: TestClient, db: Session, store_lot_listing: Listing, clock: _Clock
) -> None:
    store_lot_listing.discount_price = Decimal("1000.00")
    db.commit()
    assert isinstance(store_lot_listing.sales_lot, SalesLot)

    entry = _entry(client, store_lot_listing)

    assert (entry["price"], entry["regular_price"]) == ("1000.00", "1200.00")


def test_checkout_charges_the_discount_and_keeps_it_in_the_snapshot(
    client: TestClient,
    db: Session,
    make_listing: ListingFactory,
    customer_headers: dict[str, str],
    clock: _Clock,
) -> None:
    listing = _on_sale(make_listing)

    response = client.post(
        "/api/orders",
        json={
            "items": [
                {"listing_id": listing.id, "quantity": 1, "expected_price": "150.00"}
            ]
        },
        headers=customer_headers,
    )

    assert response.status_code == 201, response.text
    assert response.json()["subtotal_amount"] == "150.00"
    line = db.scalars(
        select(SalesOrderItem).where(SalesOrderItem.listing_id == listing.id)
    ).one()
    assert line.unit_price == Decimal("150.00")
    assert line.item_snapshot is not None
    assert line.item_snapshot["listing"]["price"] == "200.00"
    assert line.item_snapshot["listing"]["price_in_effect"] == "150.00"


def test_a_sale_that_ends_before_checkout_is_refused_not_charged(
    client: TestClient,
    db: Session,
    make_listing: ListingFactory,
    customer_headers: dict[str, str],
    clock: _Clock,
) -> None:
    """Shown 150.00 on the last day; checked out after midnight."""
    listing = _on_sale(make_listing, ends=date(2026, 12, 13))
    assert _entry(client, listing)["price"] == "150.00"
    clock.today = date(2026, 12, 14)

    response = client.post(
        "/api/orders",
        json={
            "items": [
                {"listing_id": listing.id, "quantity": 1, "expected_price": "150.00"}
            ]
        },
        headers=customer_headers,
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        f"The price of listing {listing.id} is now 200.00, not the 150.00 you "
        "were shown. Review your cart and order again."
    )
    db.refresh(listing)
    assert listing.quantity_available == 5, "a refused order takes no stock"


def test_checkout_at_the_old_price_during_a_sale_is_refused(
    client: TestClient,
    make_listing: ListingFactory,
    customer_headers: dict[str, str],
    clock: _Clock,
) -> None:
    listing = _on_sale(make_listing)

    response = client.post(
        "/api/orders",
        json={
            "items": [
                {"listing_id": listing.id, "quantity": 1, "expected_price": "200.00"}
            ]
        },
        headers=customer_headers,
    )

    assert response.status_code == 409, response.text
    assert "150.00" in response.json()["detail"]


def test_the_quote_totals_the_discount(
    client: TestClient,
    make_listing: ListingFactory,
    admin_headers: dict[str, str],
    clock: _Clock,
) -> None:
    listing = _on_sale(make_listing)

    quoted = client.post(
        "/api/orders/quote",
        json={"items": [{"listing_id": listing.id, "quantity": 2}]},
        headers=admin_headers,
    )

    assert quoted.status_code == 200, quoted.text
    assert quoted.json()["subtotal"] == "300.00"
