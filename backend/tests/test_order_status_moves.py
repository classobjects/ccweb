# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`order_writes.change_status`: the one function every status move goes through."""

from __future__ import annotations

from decimal import Decimal

from app.models import (
    Payment,
    PaymentRefund,
    PaymentRefundSource,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
)
from app.order_writes import change_status, has_capture
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import foreign_order


def _capture(db: Session, order: SalesOrder) -> Payment:
    """A captured payment of 1.00 on `order`."""
    payment = Payment(
        sales_order_id=order.id,
        paypal_order_id=f"PP-{order.id}",
        capture_id=f"CAP-{order.id}",
        amount=Decimal("1.00"),
        status=PaymentStatus.captured,
    )
    db.add(payment)
    db.commit()
    return payment


def _move(
    client: TestClient, headers: dict[str, str], order_id: int, status: str
) -> Response:
    """The response to moving an order to `status` from its current version."""
    version = client.get(f"/api/orders/{order_id}", headers=headers).json()["version"]
    return client.patch(
        f"/api/orders/{order_id}",
        json={"status": status, "version": version},
        headers=headers,
    )


def test_a_captured_order_cannot_be_canceled_by_hand(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    order = foreign_order(db, "cancel-captured@example.com")
    _capture(db, order)

    refused = _move(client, admin_headers, order.id, "canceled")

    assert refused.status_code == 409
    assert refused.json()["detail"] == "Paid through PayPal: refund it instead"


def test_a_fully_refunded_captured_order_can_be_canceled(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    order = foreign_order(db, "cancel-refunded@example.com")
    payment = _capture(db, order)
    db.add(
        PaymentRefund(
            payment_id=payment.id,
            paypal_refund_id="RF-1",
            amount=Decimal("1.00"),
            source=PaymentRefundSource.console,
        )
    )
    db.commit()

    moved = _move(client, admin_headers, order.id, "canceled")

    assert moved.status_code == 200, moved.text


def test_paid_and_refunded_are_paypals_for_a_captured_order(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    order = foreign_order(db, "paypal-owns@example.com")
    _capture(db, order)

    for status in ("paid", "refunded"):
        refused = _move(client, admin_headers, order.id, status)
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"] == "Paid through PayPal: use Refund"


def test_an_order_without_a_capture_sets_paid_by_hand(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    order = foreign_order(db, "by-hand@example.com")
    assert has_capture(db, order.id) is False

    moved = _move(client, admin_headers, order.id, "paid")

    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == "paid"
    assert moved.json()["paid_by_paypal"] is False


def test_a_captured_order_reports_paid_by_paypal(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    order = foreign_order(db, "reports@example.com")
    _capture(db, order)

    assert has_capture(db, order.id) is True
    shown = client.get(f"/api/orders/{order.id}", headers=admin_headers).json()
    assert shown["paid_by_paypal"] is True


def test_a_system_move_records_no_user(db: Session) -> None:
    order = foreign_order(db, "system@example.com")
    _capture(db, order)

    # PayPal's own move: allowed on a captured order, with no version to send.
    change_status(db, order.id, "paid", None, from_paypal=True)

    row = db.scalars(
        select(SalesOrderChange).where(
            SalesOrderChange.sales_order_id == order.id,
            SalesOrderChange.change == SalesOrderChangeKind.status,
        )
    ).one()
    assert row.changed_by_id is None
    assert row.to_value == "paid"
