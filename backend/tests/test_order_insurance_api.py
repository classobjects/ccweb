# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""USPS insurance on store orders: quoted, charged, revised, and refused."""

from __future__ import annotations

from decimal import Decimal

import pytest
from app import buyer_offers
from app.account_state import add_shipping_address
from app.config import settings
from app.models import Listing, OutboundMail, SalesOrder, User
from app.order_writes import Line, customer_for_user, place_order
from app.schemas import ShipToIn
from app.store_checkout import _queue_mails
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import build_listing

D = Decimal
CT = {"line1": "1 Main St", "city": "Hartford", "state": "CT", "postal_code": "06103"}


@pytest.fixture(autouse=True)
def _insured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Flat shipping of 5.00, USPS insurance on, 10% tax in CT on both."""
    monkeypatch.setattr(settings, "shop_shipping_flat", D("5.00"))
    monkeypatch.setattr(settings, "shop_usps_insurance", True)
    monkeypatch.setattr(settings, "shop_tax_state", "CT")
    monkeypatch.setattr(settings, "shop_tax_rate", D("0.10"))
    monkeypatch.setattr(settings, "shop_tax_shipping", True)


@pytest.fixture(autouse=True)
def _ships_to_ct(db: Session, customer_user: User) -> None:
    """The buyer has a CT address."""
    customer = customer_for_user(db, customer_user)
    add_shipping_address(db, customer, ShipToIn(**CT))
    db.commit()


def _cart(listing: Listing, quantity: int = 1) -> dict[str, object]:
    return {"items": [{"listing_id": listing.id, "quantity": quantity}]}


def test_the_quote_and_the_order_carry_the_insurance(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    listing = build_listing(db, price=D("250.00"))

    quoted = client.post(
        "/api/orders/quote", json=_cart(listing), headers=customer_headers
    ).json()
    assert quoted["insurance"] == "4.55"
    assert quoted["shipping"] == "9.55"  # 5.00 flat and the insurance
    assert quoted["tax"] == "25.96"  # (250.00 + 9.55) x 0.10
    assert quoted["total"] == "285.51"

    placed = client.post(
        "/api/orders",
        json={**_cart(listing), "expected_total": quoted["total"]},
        headers=customer_headers,
    )
    assert placed.status_code == 201, placed.text
    body = placed.json()
    assert body["insurance_amount"] == "4.55"
    assert body["shipping_amount"] == "9.55"
    assert body["total_amount"] == "285.51"


def test_the_value_covered_is_the_whole_orders(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    listing = build_listing(db, price=D("60.00"), quantity_available=5)
    one = client.post(
        "/api/orders/quote", json=_cart(listing), headers=customer_headers
    ).json()
    two = client.post(
        "/api/orders/quote", json=_cart(listing, 2), headers=customer_headers
    ).json()
    assert (one["insurance"], one["shipping"]) == ("0.00", "5.00")
    assert (two["insurance"], two["shipping"]) == ("4.50", "9.50")


def test_off_nothing_is_added(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "shop_usps_insurance", False)
    listing = build_listing(db, price=D("60000.00"))
    quoted = client.post(
        "/api/orders/quote", json=_cart(listing), headers=customer_headers
    ).json()
    assert (quoted["insurance"], quoted["shipping"]) == ("0.00", "5.00")


def test_revising_the_lines_changes_the_insurance_and_notes_do_not(
    client: TestClient,
    db: Session,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listing = build_listing(db, price=D("250.00"))
    placed = client.post(
        "/api/orders", json=_cart(listing), headers=customer_headers
    ).json()

    def revise(version: int, price: str, notes: str) -> dict[str, object]:
        answer = client.put(
            f"/api/orders/{placed['id']}",
            json={
                "version": version,
                "customer_id": placed["customer_id"],
                "items": [
                    {"listing_id": listing.id, "quantity": 1, "unit_price": price}
                ],
                "notes": notes,
            },
            headers=admin_headers,
        )
        assert answer.status_code == 200, answer.text
        body: dict[str, object] = answer.json()
        return body

    dearer = revise(placed["version"], "550.00", "")
    assert dearer["insurance_amount"] == "9.05"
    assert dearer["shipping_amount"] == "14.05"

    monkeypatch.setattr(settings, "shop_usps_insurance", False)
    noted = revise(int(str(dearer["version"])), "550.00", "gift wrap")
    assert noted["insurance_amount"] == "9.05"
    assert noted["shipping_amount"] == "14.05"


def test_an_order_too_large_to_insure_is_refused_and_takes_nothing(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    listing = build_listing(db, price=D("50000.01"))
    stock = listing.quantity_available
    for path in ("/api/orders/quote", "/api/orders"):
        answer = client.post(path, json=_cart(listing), headers=customer_headers)
        assert answer.status_code == 409, path
        assert "over $50,000 cannot be insured by mail" in answer.json()["detail"]
    db.refresh(listing)
    assert listing.quantity_available == stock
    assert db.scalars(select(SalesOrder)).all() == []


def test_the_largest_order_insured_is_taken(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    listing = build_listing(db, price=D("50000.00"))
    answer = client.post(
        "/api/orders/quote", json=_cart(listing), headers=customer_headers
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["insurance"] == "180.00"


def test_an_offer_carries_the_insurance_and_is_refused_when_too_large(
    db: Session, customer_user: User
) -> None:
    listing = build_listing(db, price=D("60000.00"))
    listing.accepts_offers = True
    db.commit()
    figures = buyer_offers.quote(db, customer_user, listing.id, D("250.00"))
    assert figures.insurance == D("4.55")
    assert figures.shipping == D("9.55")
    with pytest.raises(buyer_offers.OfferRefused) as refused:
        buyer_offers.quote(db, customer_user, listing.id, D("50000.01"))
    assert refused.value.status == 409


@pytest.mark.parametrize(("price", "named"), [("250.00", True), ("50.00", False)])
def test_the_receipt_names_the_insurance_only_when_charged(
    db: Session, customer_user: User, price: str, named: bool
) -> None:
    listing = build_listing(db, price=D(price))
    customer = customer_for_user(db, customer_user)
    address = add_shipping_address(db, customer, ShipToIn(**CT))
    db.flush()
    order = place_order(
        db, customer, [Line(listing.id, 1)], customer_user, ship_to=address
    )
    _queue_mails(db, order, "Visa")
    db.flush()
    mail = db.scalars(
        select(OutboundMail).where(OutboundMail.subject.contains("is paid"))
    ).first()
    assert mail is not None
    assert "Shipping: 5.00\n" in mail.body
    assert ("Insurance: 4.55\n" in mail.body) is named
    assert ("Insurance" in mail.body) is named
