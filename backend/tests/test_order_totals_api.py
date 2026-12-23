# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Checkout and revision store an order's subtotal, shipping and sales tax."""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.account_state import add_address, add_shipping_address, us_ship_to
from app.config import settings
from app.models import (
    AddressKind,
    Customer,
    Listing,
    SalesOrder,
    SalesVenue,
    User,
    UserRole,
)
from app.order_writes import Line, customer_for_user, place_order
from app.routers.offers import sale_recorded
from app.schemas import ShipToIn
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import CUSTOMER_PASSWORD, _token_headers, build_listing

CT = {"line1": "1 Main St", "city": "Hartford", "state": "CT", "postal_code": "06103"}


@pytest.fixture(autouse=True)
def _shipping_and_tax(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flat shipping of 5.00 and 6.35% tax in CT, shipping taxed."""
    monkeypatch.setattr(settings, "shop_shipping_flat", Decimal("5.00"))
    monkeypatch.setattr(settings, "shop_tax_state", "CT")
    monkeypatch.setattr(settings, "shop_tax_rate", Decimal("0.0635"))
    monkeypatch.setattr(settings, "shop_tax_shipping", True)


@pytest.fixture
def hundred(db: Session) -> Listing:
    """One listing priced 100.00."""
    return build_listing(db, price=Decimal("100.00"))


def _ship_to(db: Session, user: User, state: str) -> None:
    """Make `state` the buyer's shipping address."""
    customer = customer_for_user(db, user)
    add_shipping_address(db, customer, ShipToIn(**{**CT, "state": state}))
    db.commit()


def _cart(listing: Listing, quantity: int = 1, **extra: object) -> dict[str, object]:
    return {"items": [{"listing_id": listing.id, "quantity": quantity}], **extra}


def _only_order(db: Session) -> SalesOrder:
    return db.scalars(select(SalesOrder)).one()


def test_checkout_stores_the_four_figures(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    response = client.post("/api/orders", json=_cart(hundred), headers=customer_headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["subtotal_amount"] == "100.00"
    assert body["shipping_amount"] == "5.00"
    assert body["tax_amount"] == "6.67"
    assert body["total_amount"] == "111.67"
    assert body["shipping_address"]["state"] == "CT"
    assert body["shipping_address"]["city"] == "Hartford"
    stored = _only_order(db)
    assert stored.shipping_address_id is not None
    assert (stored.subtotal_amount, stored.shipping_amount, stored.tax_amount) == (
        Decimal("100.00"),
        Decimal("5.00"),
        Decimal("6.67"),
    )


def test_checkout_in_another_state_charges_shipping_but_no_tax(
    client: TestClient,
    customer_headers: dict[str, str],
    hundred: Listing,
) -> None:
    response = client.post("/api/orders", json=_cart(hundred), headers=customer_headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["shipping_amount"], body["tax_amount"]) == ("5.00", "0.00")
    assert body["total_amount"] == "105.00"


def test_checkout_refuses_an_incomplete_account(
    client: TestClient, db: Session, hundred: Listing
) -> None:
    db.add(
        User(
            email="new@example.com",
            full_name="New Buyer",
            hashed_password=hash_password(CUSTOMER_PASSWORD),
            role=UserRole.customer,
        )
    )
    db.commit()
    headers = _token_headers(client, "new@example.com", CUSTOMER_PASSWORD)
    response = client.post("/api/orders", json=_cart(hundred), headers=headers)
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Complete your account first",
        "missing": ["email_verified", "phone", "shipping_address"],
    }
    assert db.scalars(select(SalesOrder)).all() == []
    db.refresh(hundred)
    assert hundred.quantity_available == 5


def test_checkout_refuses_a_total_the_buyer_did_not_see(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    response = client.post(
        "/api/orders",
        json=_cart(hundred, expected_total="105.00"),
        headers=customer_headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The total has changed to 111.67; review your cart"
    )
    assert db.scalars(select(SalesOrder)).all() == []
    db.refresh(hundred)
    assert hundred.quantity_available == 5
    agreed = client.post(
        "/api/orders",
        json=_cart(hundred, expected_total="111.67"),
        headers=customer_headers,
    )
    assert agreed.status_code == 201, agreed.text


def test_the_quote_matches_checkout(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    cart = _cart(hundred, 2)
    quoted = client.post("/api/orders/quote", json=cart, headers=customer_headers)
    assert quoted.status_code == 200, quoted.text
    placed = client.post("/api/orders", json=cart, headers=customer_headers).json()
    assert quoted.json() == {
        "subtotal": placed["subtotal_amount"],
        "shipping": placed["shipping_amount"],
        "insurance": placed["insurance_amount"],
        "tax": placed["tax_amount"],
        "total": placed["total_amount"],
        "missing": [],
    }
    assert placed["total_amount"] == "218.02"


def test_the_quote_names_what_the_account_lacks(
    client: TestClient, db: Session, hundred: Listing
) -> None:
    db.add(
        User(
            email="new@example.com",
            full_name="New Buyer",
            hashed_password=hash_password(CUSTOMER_PASSWORD),
            role=UserRole.customer,
        )
    )
    db.commit()
    headers = _token_headers(client, "new@example.com", CUSTOMER_PASSWORD)
    quoted = client.post("/api/orders/quote", json=_cart(hundred), headers=headers)
    assert quoted.status_code == 200, quoted.text
    assert quoted.json()["missing"] == ["email_verified", "phone", "shipping_address"]
    assert quoted.json()["tax"] == "0.00"


def test_a_managers_quote_lacks_nothing_as_checkout_asks_nothing_of_them(
    client: TestClient, admin_headers: dict[str, str], hundred: Listing
) -> None:
    quoted = client.post(
        "/api/orders/quote", json=_cart(hundred), headers=admin_headers
    )
    assert quoted.status_code == 200, quoted.text
    assert quoted.json()["missing"] == []


def test_an_outside_sale_has_no_shipping_or_tax(
    db: Session,
    customer_user: User,
    admin_user: User,
    ebay_venue: SalesVenue,
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    customer = customer_for_user(db, customer_user)
    order = place_order(
        db,
        customer,
        [Line(hundred.id, 1)],
        admin_user,
        venue=ebay_venue,
        status_code="paid",
        ship_to=us_ship_to(db, customer),
    )
    assert order.shipping_address_id is None
    assert (order.subtotal_amount, order.shipping_amount, order.tax_amount) == (
        Decimal("100.00"),
        Decimal("0.00"),
        Decimal("0.00"),
    )
    assert order.total_amount == Decimal("100.00")


def _walk_in(db: Session) -> Customer:
    customer = Customer(display_name="Walk-in")
    db.add(customer)
    db.commit()
    return customer


def test_a_console_order_without_an_address_has_none(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    customer = _walk_in(db)
    response = client.post(
        f"/api/customers/{customer.id}/orders",
        json={"items": [{"listing_id": hundred.id, "quantity": 1}]},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["shipping_amount"], body["tax_amount"]) == ("0.00", "0.00")
    assert body["total_amount"] == "100.00"
    assert body["shipping_address"] is None


def test_a_console_order_for_a_customer_with_an_address_is_priced_for_it(
    client: TestClient,
    db: Session,
    customer_user: User,
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    customer = customer_for_user(db, customer_user)
    response = client.post(
        f"/api/customers/{customer.id}/orders",
        json={"items": [{"listing_id": hundred.id, "quantity": 1}]},
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["total_amount"] == "111.67"


def test_an_address_without_a_state_is_no_address(db: Session) -> None:
    customer = _walk_in(db)
    add_address(
        db,
        customer,
        kind=AddressKind.shipping,
        line1="9 Old Rd",
        line2=None,
        city="Hartford",
        region=None,
        postal_code=None,
        country="US",
        is_default=True,
    )
    db.commit()
    assert us_ship_to(db, customer) is None
    add_shipping_address(db, customer, ShipToIn(**CT))
    db.commit()
    address = us_ship_to(db, customer)
    assert address is not None
    assert address.region == "CT"


def _console_address(
    db: Session, customer: Customer, *, country: str | None, state: str = "NY"
) -> None:
    """A default shipping address entered in the console, as typed there."""
    add_address(
        db,
        customer,
        kind=AddressKind.shipping,
        line1="9 Old Rd",
        line2=None,
        city="Albany",
        region=state,
        postal_code="10001" if state == "NY" else "M5V 2T6",
        country=country,
        is_default=True,
    )
    db.commit()


def test_a_non_us_console_address_is_not_a_ship_to(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    customer = customer_for_user(db, customer_user)
    _console_address(db, customer, country="CA", state="ON")
    assert us_ship_to(db, customer) is None
    quoted = client.post(
        "/api/orders/quote", json=_cart(hundred), headers=customer_headers
    )
    assert quoted.json()["missing"] == ["shipping_address"]
    placed = client.post(
        f"/api/customers/{customer.id}/orders",
        json={"items": [{"listing_id": hundred.id, "quantity": 1}]},
        headers=admin_headers,
    ).json()
    assert (placed["shipping_amount"], placed["tax_amount"]) == ("0.00", "0.00")
    assert placed["total_amount"] == "100.00"
    assert placed["shipping_address"] is None


@pytest.mark.parametrize("country", [None, "", "US"])
def test_a_us_console_address_without_a_country_still_is(
    db: Session, country: str | None
) -> None:
    customer = _walk_in(db)
    _console_address(db, customer, country=country)
    address = us_ship_to(db, customer)
    assert address is not None
    assert address.region == "NY"


def test_the_ship_to_reports_the_country_stored(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = customer_for_user(db, customer_user)
    _console_address(db, customer, country=None)
    shown = client.get("/api/account", headers=customer_headers).json()
    assert shown["shipping_address"]["state"] == "NY"
    assert shown["shipping_address"]["country"] == ""


def test_an_address_that_is_not_a_us_state_and_zip_is_not_a_ship_to(
    db: Session,
) -> None:
    customer = _walk_in(db)
    add_address(
        db,
        customer,
        kind=AddressKind.shipping,
        line1="9 Old Rd",
        line2=None,
        city="Albany",
        region="Ontario",
        postal_code="M5V 2T6",
        country=None,
        is_default=True,
    )
    db.commit()
    assert us_ship_to(db, customer) is None


def test_a_revision_recomputes_shipping_and_tax(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    placed = client.post(
        "/api/orders", json=_cart(hundred), headers=customer_headers
    ).json()
    revised = client.put(
        f"/api/orders/{placed['id']}",
        json={
            "version": placed["version"],
            "customer_id": placed["customer_id"],
            "items": [
                {"listing_id": hundred.id, "quantity": 2, "unit_price": "100.00"}
            ],
        },
        headers=admin_headers,
    )
    assert revised.status_code == 200, revised.text
    body = revised.json()
    assert body["subtotal_amount"] == "200.00"
    assert body["shipping_amount"] == "5.00"
    assert body["tax_amount"] == "13.02"
    assert body["total_amount"] == "218.02"


def test_a_revision_without_line_changes_keeps_shipping_and_tax(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    hundred: Listing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ship_to(db, customer_user, "CT")
    placed = client.post(
        "/api/orders", json=_cart(hundred), headers=customer_headers
    ).json()
    assert placed["total_amount"] == "111.67"
    client.patch(
        f"/api/orders/{placed['id']}",
        json={"status": "paid", "version": placed["version"]},
        headers=admin_headers,
    )
    paid = client.get(f"/api/orders/{placed['id']}", headers=admin_headers).json()
    # The owner changes the shop's charges after the order was agreed.
    monkeypatch.setattr(settings, "shop_shipping_flat", Decimal("9.00"))
    monkeypatch.setattr(settings, "shop_tax_rate", Decimal("0.10"))
    revised = client.put(
        f"/api/orders/{placed['id']}",
        json={
            "version": paid["version"],
            "customer_id": paid["customer_id"],
            "items": [
                {"listing_id": hundred.id, "quantity": 1, "unit_price": "100.00"}
            ],
            "notes": "gift wrap",
        },
        headers=admin_headers,
    )
    assert revised.status_code == 200, revised.text
    body = revised.json()
    assert body["notes"] == "gift wrap"
    assert body["subtotal_amount"] == "100.00"
    assert body["shipping_amount"] == "5.00"
    assert body["tax_amount"] == "6.67"
    assert body["total_amount"] == "111.67"
    assert body["payment_adjustment_due"] is False


def test_reassigning_an_order_does_not_show_the_old_customers_address(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    placed = client.post(
        "/api/orders", json=_cart(hundred), headers=customer_headers
    ).json()
    assert placed["shipping_address"]["state"] == "CT"
    other = _walk_in(db)
    revised = client.put(
        f"/api/orders/{placed['id']}",
        json={
            "version": placed["version"],
            "customer_id": other.id,
            "items": [
                {"listing_id": hundred.id, "quantity": 1, "unit_price": "100.00"}
            ],
        },
        headers=admin_headers,
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["shipping_address"] is None
    stored = _only_order(db)
    assert stored.shipping_address_id is None
    # Nothing is shipped now, so nothing is charged for shipping or tax.
    assert placed["total_amount"] == "111.67"
    assert (stored.shipping_amount, stored.tax_amount) == (Decimal("0"), Decimal("0"))
    assert stored.total_amount == stored.subtotal_amount == Decimal("100.00")
    # The old address never reaches an order of another customer, even if a
    # row still names it.
    old = us_ship_to(db, customer_for_user(db, customer_user))
    assert old is not None
    stored.shipping_address_id = old.id
    db.commit()
    shown = client.get(f"/api/orders/{stored.id}", headers=admin_headers).json()
    assert shown["shipping_address"] is None


def test_reassigning_to_a_customer_with_an_address_reprices_for_it(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    placed = client.post(
        "/api/orders", json=_cart(hundred), headers=customer_headers
    ).json()
    other = _walk_in(db)
    add_shipping_address(db, other, ShipToIn(**{**CT, "state": "NY"}))
    db.commit()
    revised = client.put(
        f"/api/orders/{placed['id']}",
        json={
            "version": placed["version"],
            "customer_id": other.id,
            "items": [
                {"listing_id": hundred.id, "quantity": 1, "unit_price": "100.00"}
            ],
        },
        headers=admin_headers,
    ).json()
    assert revised["shipping_address"]["state"] == "NY"
    assert (revised["shipping_amount"], revised["tax_amount"]) == ("5.00", "0.00")
    assert revised["total_amount"] == "105.00"


@pytest.mark.parametrize("why", ["inactive", "not_in_shop", "short_of_stock"])
def test_the_quote_refuses_a_listing_checkout_would_refuse(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    ebay_venue: SalesVenue,
    why: str,
) -> None:
    listing = {
        "inactive": lambda: build_listing(db, is_active=False),
        "not_in_shop": lambda: build_listing(db, sales_venue_id=ebay_venue.id),
        "short_of_stock": lambda: build_listing(db, quantity_available=1),
    }[why]()
    cart = _cart(listing, 2)
    quoted = client.post("/api/orders/quote", json=cart, headers=customer_headers)
    placed = client.post("/api/orders", json=cart, headers=customer_headers)
    assert placed.status_code == 409
    assert quoted.status_code == placed.status_code
    assert quoted.json() == placed.json()


def test_an_old_order_revised_keeps_zero_shipping(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    hundred: Listing,
) -> None:
    customer = _walk_in(db)
    placed = client.post(
        f"/api/customers/{customer.id}/orders",
        json={"items": [{"listing_id": hundred.id, "quantity": 1}]},
        headers=admin_headers,
    ).json()
    revised = client.put(
        f"/api/orders/{placed['id']}",
        json={
            "version": placed["version"],
            "customer_id": customer.id,
            "items": [
                {"listing_id": hundred.id, "quantity": 2, "unit_price": "100.00"}
            ],
        },
        headers=admin_headers,
    )
    assert revised.status_code == 200, revised.text
    body = revised.json()
    assert (body["shipping_amount"], body["tax_amount"]) == ("0.00", "0.00")
    assert body["subtotal_amount"] == body["total_amount"] == "200.00"


def test_the_item_net_excludes_tax(
    db: Session,
    customer_user: User,
    admin_user: User,
    hundred: Listing,
) -> None:
    _ship_to(db, customer_user, "CT")
    customer = customer_for_user(db, customer_user)
    order = place_order(
        db,
        customer,
        [Line(hundred.id, 1)],
        admin_user,
        ship_to=us_ship_to(db, customer),
    )
    shown = sale_recorded(db, order)
    assert shown.total_amount == Decimal("111.67")
    assert shown.net_amount == Decimal("105.00")
