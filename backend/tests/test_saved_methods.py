# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Buyers save, list and remove payment methods without a purchase (PayPal faked)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from app import paypal
from app.config import settings
from app.models import Customer, PaymentMethodKind, SavedPaymentMethod, User, UserRole
from app.order_writes import customer_for_user
from app.paypal import Kind, PayPalError
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session

BASE = "/api/account/payment-methods"


class FakeVault:
    """Stands in for `paypal.client()`: records calls, answers as scripted."""

    def __init__(self) -> None:
        """Script the defaults: a Visa, then deletes that succeed."""
        self.setups: list[tuple[Kind, str | None, str]] = []
        self.payment_tokens: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.id_tokens: list[str | None] = []
        self.delete_error: PayPalError | None = None
        self.during_delete: Callable[[], None] | None = None
        self.token_error: PayPalError | None = None
        self.token_id = "TOK-1"
        self.paypal_customer = "PPCUST-1"
        self.payment_source: dict[str, Any] = {
            "card": {"brand": "VISA", "last_digits": "4242"}
        }

    def create_setup_token(
        self, *, kind: Kind, paypal_customer_id: str | None, request_id: str
    ) -> dict[str, Any]:
        """Record the call and name a setup token."""
        self.setups.append((kind, paypal_customer_id, request_id))
        return {"id": f"SETUP-{len(self.setups)}"}

    def create_payment_token(
        self, setup_token_id: str, *, request_id: str
    ) -> dict[str, Any]:
        """Record the call; answer with the scripted token, or fail."""
        self.payment_tokens.append((setup_token_id, request_id))
        if self.token_error is not None:
            raise self.token_error
        return {
            "id": self.token_id,
            "customer": {"id": self.paypal_customer},
            "payment_source": self.payment_source,
        }

    def delete_payment_token(self, token_id: str) -> None:
        """Record the call; run the scripted interleaving; fail when scripted to."""
        if self.during_delete is not None:
            self.during_delete()
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(token_id)

    def id_token(self, *, paypal_customer_id: str | None = None) -> str:
        """Record the call and answer with a token."""
        self.id_tokens.append(paypal_customer_id)
        return "the-id-token"


@pytest.fixture
def vault(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeVault]:
    """Payments on, and PayPal faked."""
    fake = FakeVault()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def _save(
    client: TestClient, headers: dict[str, str], vault: FakeVault, token: str
) -> dict[str, Any]:
    """Save one method under the given PayPal token id; return its JSON."""
    vault.token_id = token
    response = client.post(BASE, json={"setup_token_id": "SETUP-9"}, headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _other_customer(db: Session) -> Customer:
    """A second buyer with a customer row."""
    user = User(
        email="other@example.com",
        full_name="Other Buyer",
        hashed_password=hash_password("longenough"),
        role=UserRole.customer,
    )
    db.add(user)
    db.commit()
    return customer_for_user(db, user)


def test_add_a_card_without_a_purchase(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    setup = client.post(
        f"{BASE}/setup-token", json={"kind": "card"}, headers=customer_headers
    )
    assert setup.status_code == 200, setup.text
    assert setup.json() == {"setup_token_id": "SETUP-1"}
    customer = customer_for_user(db, customer_user)
    kind, paypal_customer, request_id = vault.setups[0]
    assert (kind, paypal_customer) == ("card", None)
    assert request_id.startswith(f"setup-{customer.id}-")
    saved = client.post(
        BASE, json={"setup_token_id": "SETUP-1"}, headers=customer_headers
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["kind"] == "card"
    assert body["display_hint"] == "Visa ending 4242"
    assert body["is_default"] is True
    assert vault.payment_tokens == [("SETUP-1", f"ptoken-{customer.id}-SETUP-1")]
    db.expire_all()
    assert customer_for_user(db, customer_user).paypal_customer_id == "PPCUST-1"
    # Saving the same token again returns the stored row, not a second.
    again = client.post(
        BASE, json={"setup_token_id": "SETUP-1"}, headers=customer_headers
    )
    assert again.json()["id"] == body["id"]
    assert len(db.scalars(select(SavedPaymentMethod)).all()) == 1
    assert client.get(BASE, headers=customer_headers).json() == [body]


def test_setup_token_kinds(
    client: TestClient, vault: FakeVault, customer_headers: dict[str, str]
) -> None:
    for kind in ("paypal", "venmo"):
        response = client.post(
            f"{BASE}/setup-token", json={"kind": kind}, headers=customer_headers
        )
        assert response.status_code == 200, response.text
    bad = client.post(
        f"{BASE}/setup-token", json={"kind": "bitcoin"}, headers=customer_headers
    )
    assert bad.status_code == 422
    assert [s[0] for s in vault.setups] == ["paypal", "venmo"]


def test_first_method_is_default_and_default_moves(
    client: TestClient, vault: FakeVault, customer_headers: dict[str, str]
) -> None:
    first = _save(client, customer_headers, vault, "TOK-A")
    second = _save(client, customer_headers, vault, "TOK-B")
    assert first["is_default"] is True
    assert second["is_default"] is False
    moved = client.patch(
        f"{BASE}/{second['id']}", json={"is_default": True}, headers=customer_headers
    )
    assert moved.status_code == 200, moved.text
    defaults = {m["id"]: m["is_default"] for m in moved.json()}
    assert defaults == {first["id"]: False, second["id"]: True}
    refused = client.patch(
        f"{BASE}/{first['id']}", json={"is_default": False}, headers=customer_headers
    )
    assert refused.status_code == 422


def test_remove_deletes_at_paypal_too(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    first = _save(client, customer_headers, vault, "TOK-A")
    _save(client, customer_headers, vault, "TOK-B")
    third = _save(client, customer_headers, vault, "TOK-C")
    response = client.delete(f"{BASE}/{first['id']}", headers=customer_headers)
    assert response.status_code == 204
    assert vault.deleted == ["TOK-A"]
    remaining = client.get(BASE, headers=customer_headers).json()
    # The default went; the newest remaining one took its place.
    assert {m["id"]: m["is_default"] for m in remaining}[third["id"]] is True
    assert sum(m["is_default"] for m in remaining) == 1
    assert len(remaining) == 2


def test_a_lost_default_is_restored_on_delete(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    older = _save(client, customer_headers, vault, "TOK-A")
    doomed = _save(client, customer_headers, vault, "TOK-B")
    newest = _save(client, customer_headers, vault, "TOK-C")
    assert older["is_default"] and not doomed["is_default"]

    def lose_the_default() -> None:
        """The default is cleared while the route is at PayPal.

        The deleted method was not the default, yet no default is left among
        the survivors; deciding by the deleted row's flag would promote nobody.
        """
        db.execute(
            update(SavedPaymentMethod)
            .where(SavedPaymentMethod.id == older["id"])
            .values(is_default=False)
        )
        db.commit()

    vault.during_delete = lose_the_default
    response = client.delete(f"{BASE}/{doomed['id']}", headers=customer_headers)
    assert response.status_code == 204
    remaining = client.get(BASE, headers=customer_headers).json()
    assert {m["id"]: m["is_default"] for m in remaining} == {
        older["id"]: False,
        newest["id"]: True,
    }


def test_deleting_a_non_default_keeps_the_default(
    client: TestClient, vault: FakeVault, customer_headers: dict[str, str]
) -> None:
    first = _save(client, customer_headers, vault, "TOK-A")
    second = _save(client, customer_headers, vault, "TOK-B")
    assert (
        client.delete(f"{BASE}/{second['id']}", headers=customer_headers).status_code
        == 204
    )
    remaining = client.get(BASE, headers=customer_headers).json()
    assert [(m["id"], m["is_default"]) for m in remaining] == [(first["id"], True)]


def test_paypal_failures_are_logged(
    client: TestClient,
    vault: FakeVault,
    customer_headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    method = _save(client, customer_headers, vault, "TOK-SECRET")
    vault.delete_error = PayPalError(
        "boom", status=403, issue="PERMISSION_DENIED", debug_id="dbg-123"
    )
    with caplog.at_level(logging.WARNING, logger="app.routers.account"):
        response = client.delete(f"{BASE}/{method['id']}", headers=customer_headers)
    assert response.status_code == 502
    assert "PERMISSION_DENIED" in caplog.text
    assert "dbg-123" in caplog.text
    assert "403" in caplog.text
    assert "TOK-SECRET" not in caplog.text


def test_a_paypal_error_on_remove_keeps_ours(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    method = _save(client, customer_headers, vault, "TOK-A")
    vault.delete_error = PayPalError("boom", status=500)
    response = client.delete(f"{BASE}/{method['id']}", headers=customer_headers)
    assert response.status_code == 502
    assert len(client.get(BASE, headers=customer_headers).json()) == 1


def test_another_buyers_method_is_404(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    other = _other_customer(db)
    row = SavedPaymentMethod(
        customer_id=other.id,
        paypal_token_id="TOK-OTHER",
        kind=PaymentMethodKind.card,
        display_hint="Visa ending 1111",
        is_default=True,
    )
    db.add(row)
    db.commit()
    patched = client.patch(
        f"{BASE}/{row.id}", json={"is_default": True}, headers=customer_headers
    )
    deleted = client.delete(f"{BASE}/{row.id}", headers=customer_headers)
    assert patched.status_code == 404
    assert deleted.status_code == 404
    assert vault.deleted == []
    assert client.get(BASE, headers=customer_headers).json() == []


def test_a_token_stored_for_another_buyer_is_refused(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    other = _other_customer(db)
    db.add(
        SavedPaymentMethod(
            customer_id=other.id,
            paypal_token_id="TOK-1",
            kind=PaymentMethodKind.card,
            display_hint="Visa ending 1111",
            is_default=True,
        )
    )
    db.commit()
    response = client.post(
        BASE, json={"setup_token_id": "SETUP-1"}, headers=customer_headers
    )
    assert response.status_code == 409
    rows = db.scalars(select(SavedPaymentMethod)).all()
    assert [r.customer_id for r in rows] == [other.id]


def test_an_incomplete_account_cannot_save_a_method(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer_for_user(db, customer_user).phone = None
    db.commit()
    for response in (
        client.get(BASE, headers=customer_headers),
        client.post(
            f"{BASE}/setup-token", json={"kind": "card"}, headers=customer_headers
        ),
        client.post(BASE, json={"setup_token_id": "SETUP-1"}, headers=customer_headers),
        client.get("/api/account/paypal-id-token", headers=customer_headers),
    ):
        assert response.status_code == 409
        assert response.json() == {
            "detail": "Complete your account first",
            "missing": ["phone"],
        }
    assert vault.setups == []
    assert vault.payment_tokens == []


def test_payments_off_is_503(
    client: TestClient, customer_headers: dict[str, str]
) -> None:
    for response in (
        client.get(BASE, headers=customer_headers),
        client.get("/api/account/paypal-id-token", headers=customer_headers),
    ):
        assert response.status_code == 503
        assert response.json()["detail"] == "Payments are not set up"


def test_the_id_token_is_never_cached(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    response = client.get("/api/account/paypal-id-token", headers=customer_headers)
    assert response.status_code == 200
    assert response.json() == {"id_token": "the-id-token"}
    assert response.headers["cache-control"] == "no-store"
    customer_for_user(db, customer_user).paypal_customer_id = "PPCUST-7"
    db.commit()
    client.get("/api/account/paypal-id-token", headers=customer_headers)
    assert vault.id_tokens == [None, "PPCUST-7"]


def test_a_paypal_error_on_save_stores_nothing(
    client: TestClient,
    db: Session,
    vault: FakeVault,
    customer_headers: dict[str, str],
) -> None:
    vault.token_error = PayPalError("boom", status=422)
    response = client.post(
        BASE, json={"setup_token_id": "SETUP-1"}, headers=customer_headers
    )
    assert response.status_code == 502
    assert db.scalars(select(SavedPaymentMethod)).all() == []


def test_nothing_but_ids_and_hint_is_stored() -> None:
    columns = set(inspect(SavedPaymentMethod).columns.keys())
    assert columns == {
        "id",
        "customer_id",
        "paypal_token_id",
        "kind",
        "display_hint",
        "is_default",
        "created_at",
    }
