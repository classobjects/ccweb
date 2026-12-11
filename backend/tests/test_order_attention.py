# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The console's payment block and Mark handled: what an order shows, what clears."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest
from app import paypal
from app.config import settings
from app.models import (
    Listing,
    PaymentDispute,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
)
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_refunds import RefundPayPal, paid_order, refund

_NOTE = "Dispute opened on PayPal"


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[RefundPayPal]:
    """Payments on, the owner's address set, and PayPal faked."""
    fake = RefundPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "shop_owner_email", "owner@example.com")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def _flag(db: Session, order_id: int, text: str = _NOTE) -> None:
    """Leave `text` on the order as attention."""
    order = db.get_one(SalesOrder, order_id)
    order.attention = text
    db.commit()


def _read(
    client: TestClient, headers: dict[str, str], order_id: int
) -> dict[str, object]:
    """The order as the console reads it."""
    body: dict[str, object] = client.get(
        f"/api/orders/{order_id}", headers=headers
    ).json()
    return body


def _clear(
    client: TestClient, headers: dict[str, str], order_id: int, version: object
) -> Response:
    """PATCH the order's attention clear at `version`."""
    return client.patch(
        f"/api/orders/{order_id}/attention", json={"version": version}, headers=headers
    )


def test_mark_handled_clears_attention_and_writes_history(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    _flag(db, order_id)
    version = _read(client, admin_headers, order_id)["version"]

    response = _clear(client, admin_headers, order_id, version)

    assert response.status_code == 200, response.text
    assert response.json()["attention"] is None
    db.expire_all()
    assert db.get_one(SalesOrder, order_id).attention is None
    rows = db.scalars(
        select(SalesOrderChange).where(
            SalesOrderChange.sales_order_id == order_id,
            SalesOrderChange.change == SalesOrderChangeKind.attention,
        )
    ).all()
    assert [(r.from_value, r.to_value) for r in rows] == [(_NOTE, None)]
    assert rows[0].changed_by_id is not None


def test_a_stale_version_is_a_409_and_leaves_the_attention(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    _flag(db, order_id)
    version = _read(client, admin_headers, order_id)["version"]

    response = _clear(client, admin_headers, order_id, 0)

    assert response.status_code == 409, response.text
    assert version != 0
    db.expire_all()
    assert db.get_one(SalesOrder, order_id).attention == _NOTE


def test_nothing_to_clear_is_a_422(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    version = _read(client, admin_headers, order_id)["version"]

    response = _clear(client, admin_headers, order_id, version)

    assert response.status_code == 422, response.text


def test_a_buyer_cannot_clear_attention(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    _flag(db, order_id)

    response = _clear(client, customer_headers, order_id, 1)

    assert response.status_code == 403, response.text


def test_an_unknown_order_is_a_404(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert _clear(client, admin_headers, 999999, 1).status_code == 404


def test_the_console_sees_payments_refunds_and_disputes_and_the_buyer_does_not(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert refund(client, admin_headers, order_id, "50.00").status_code == 200
    db.add(
        PaymentDispute(
            payment_id=payment.id,
            paypal_dispute_id="PP-D-9",
            reason="ITEM_NOT_RECEIVED",
            status="OPEN",
        )
    )
    db.commit()
    _flag(db, order_id)

    seen = _read(client, admin_headers, order_id)

    assert seen["attention"] == _NOTE
    assert seen["paid_by_paypal"] is True
    payments = seen["payments"]
    assert isinstance(payments, list) and len(payments) == 1
    one = payments[0]
    assert one["status"] == "captured"
    assert Decimal(one["amount"]) == payment.amount
    assert Decimal(one["refundable"]) == payment.amount - Decimal("50.00")
    assert [Decimal(r["amount"]) for r in one["refunds"]] == [Decimal("50.00")]
    assert one["refunds"][0]["source"] == "console"
    assert [(d["reason"], d["status"]) for d in one["disputes"]] == [
        ("ITEM_NOT_RECEIVED", "OPEN")
    ]
    listed = client.get("/api/orders", headers=admin_headers).json()
    assert [p["status"] for p in listed[0]["payments"]] == ["captured"]

    mine = _read(client, customer_headers, order_id)
    assert mine["payments"] == []
    assert mine["attention"] is None


def test_a_buyer_cannot_narrow_the_list_by_attention(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)

    listed = client.get("/api/orders?attention=true", headers=customer_headers)

    assert [o["id"] for o in listed.json()] == [order_id]
    assert listed.headers["X-Total-Count"] == "1"


def test_the_list_narrows_to_orders_needing_attention(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)

    none = client.get("/api/orders?attention=true", headers=admin_headers)
    assert none.status_code == 200
    assert none.json() == []
    assert none.headers["X-Total-Count"] == "0"

    _flag(db, order_id)

    some = client.get("/api/orders?attention=true", headers=admin_headers)
    assert [o["id"] for o in some.json()] == [order_id]
    assert some.headers["X-Total-Count"] == "1"
