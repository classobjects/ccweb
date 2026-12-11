# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer's account: phone, US shipping address, what a purchase needs."""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import Address, Customer, User
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "longenough"
EMAIL = "buyer@example.com"
NON_US = "The store ships to US addresses only. Message us about shipping elsewhere."
ADDRESS = {
    "line1": "1 Main St",
    "line2": None,
    "city": "Hartford",
    "state": "CT",
    "postal_code": "06103",
}


def _register(client: TestClient) -> dict[str, str]:
    """A newly registered buyer, signed in."""
    response = client.post(
        "/api/auth/register",
        json={"email": EMAIL, "password": PASSWORD, "full_name": "Buyer"},
    )
    assert response.status_code == 201, response.text
    login = client.post(
        "/api/auth/login", data={"username": EMAIL, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _verify(db: Session) -> None:
    user = db.scalars(select(User).where(User.email == EMAIL)).one()
    user.email_verified_at = datetime.now(UTC)
    db.commit()


def test_a_new_account_is_missing_everything(client: TestClient) -> None:
    headers = _register(client)
    body = client.get("/api/account", headers=headers).json()
    assert body["email"] == EMAIL
    assert body["email_verified"] is False
    assert body["phone"] is None
    assert body["shipping_address"] is None
    assert body["missing"] == ["email_verified", "phone", "shipping_address"]


def test_completing_the_account(client: TestClient, db: Session) -> None:
    headers = _register(client)
    _verify(db)
    patched = client.patch(
        "/api/account", json={"phone": "+1 (860) 555-0100"}, headers=headers
    )
    assert patched.status_code == 200, patched.text
    put = client.put("/api/account/shipping-address", json=ADDRESS, headers=headers)
    assert put.status_code == 200, put.text
    body = client.get("/api/account", headers=headers).json()
    assert body["missing"] == []
    assert body["phone"] == "+1 (860) 555-0100"
    assert body["shipping_address"]["state"] == "CT"
    assert body["shipping_address"]["country"] == "US"


def test_the_state_is_normalized(client: TestClient) -> None:
    headers = _register(client)
    response = client.put(
        "/api/account/shipping-address",
        json={**ADDRESS, "state": " ct "},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["shipping_address"]["state"] == "CT"


def test_an_unknown_state_is_refused(client: TestClient) -> None:
    headers = _register(client)
    response = client.put(
        "/api/account/shipping-address",
        json={**ADDRESS, "state": "ZZ"},
        headers=headers,
    )
    assert response.status_code == 422


def test_a_non_us_address_is_refused(client: TestClient) -> None:
    headers = _register(client)
    response = client.put(
        "/api/account/shipping-address",
        json={**ADDRESS, "country": "CA"},
        headers=headers,
    )
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert [(e["loc"][-1], e["msg"]) for e in errors] == [("country", NON_US)]


def test_a_bad_zip_is_refused(client: TestClient) -> None:
    headers = _register(client)
    response = client.put(
        "/api/account/shipping-address",
        json={**ADDRESS, "postal_code": "6103"},
        headers=headers,
    )
    assert response.status_code == 422


def test_an_address_of_spaces_is_refused_like_an_empty_one(client: TestClient) -> None:
    headers = _register(client)

    def refusal(**changes: str) -> list[tuple[object, str]]:
        response = client.put(
            "/api/account/shipping-address",
            json={**ADDRESS, **changes},
            headers=headers,
        )
        assert response.status_code == 422
        return [(e["loc"][-1], e["msg"]) for e in response.json()["detail"]]

    for field in ("line1", "city"):
        assert refusal(**{field: "   "}) == refusal(**{field: ""})
        assert refusal(**{field: "   "})[0][0] == field


def test_the_text_of_an_address_is_stored_stripped(client: TestClient) -> None:
    headers = _register(client)
    response = client.put(
        "/api/account/shipping-address",
        json={**ADDRESS, "line1": "  1 Main St ", "city": " Hartford  "},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    shown = response.json()["shipping_address"]
    assert (shown["line1"], shown["city"]) == ("1 Main St", "Hartford")


def test_a_new_address_supersedes_the_old(client: TestClient, db: Session) -> None:
    headers = _register(client)
    for line1 in ("1 Main St", "2 Elm St"):
        response = client.put(
            "/api/account/shipping-address",
            json={**ADDRESS, "line1": line1},
            headers=headers,
        )
        assert response.status_code == 200, response.text
    customer = db.scalars(select(Customer).where(Customer.email == EMAIL)).one()
    rows = list(
        db.scalars(
            select(Address)
            .where(Address.customer_id == customer.id)
            .order_by(Address.id)
        )
    )
    assert [r.line1 for r in rows] == ["1 Main St", "2 Elm St"]
    assert rows[0].valid_to is not None
    assert rows[0].is_default is False
    assert rows[1].valid_to is None
    assert rows[1].is_default is True
    shown = client.get("/api/account", headers=headers).json()
    assert shown["shipping_address"]["line1"] == "2 Elm St"


def test_a_manager_has_no_store_account(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert client.get("/api/account", headers=admin_headers).status_code == 403
