# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The payment tables: what the database refuses and what a payment adds up to."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from app.models import (
    Payment,
    PaymentMethodKind,
    PaymentRefund,
    PaymentRefundSource,
    PaymentStatus,
    SalesOrder,
    SavedPaymentMethod,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.builders import foreign_order


def _payment(order: SalesOrder, **overrides: object) -> Payment:
    """A payment of 10.00 on `order`, created and not yet captured."""
    fields: dict[str, object] = {
        "sales_order_id": order.id,
        "paypal_order_id": f"PP-{order.id}",
        "amount": Decimal("10.00"),
        "status": PaymentStatus.created,
    }
    fields.update(overrides)
    return Payment(**fields)


def test_a_capture_id_needs_captured_status(db: Session) -> None:
    order = foreign_order(db, "capture@example.com")
    db.add(_payment(order, capture_id="CAP-1"))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    order = foreign_order(db, "capture2@example.com")
    db.add(_payment(order, status=PaymentStatus.captured))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    order = foreign_order(db, "capture3@example.com")
    db.add(
        _payment(
            order,
            status=PaymentStatus.captured,
            capture_id="CAP-3",
            method=PaymentMethodKind.venmo,
            captured_at=datetime.now(UTC),
        )
    )
    db.flush()


def test_refundable_is_amount_less_refunds(db: Session) -> None:
    order = foreign_order(db, "refund@example.com")
    payment = _payment(
        order,
        status=PaymentStatus.captured,
        capture_id="CAP-R",
        method=PaymentMethodKind.paypal,
    )
    db.add(payment)
    db.flush()
    assert payment.refunded_total == Decimal("0.00")
    assert payment.refundable == Decimal("10.00")

    for number, amount in (("R-1", "2.50"), ("R-2", "3.00")):
        db.add(
            PaymentRefund(
                payment_id=payment.id,
                paypal_refund_id=number,
                amount=Decimal(amount),
                source=PaymentRefundSource.console,
            )
        )
    db.flush()
    db.refresh(payment)
    assert payment.refunded_total == Decimal("5.50")
    assert payment.refundable == Decimal("4.50")


def test_refundable_is_never_below_zero(db: Session) -> None:
    order = foreign_order(db, "over@example.com")
    payment = _payment(order, status=PaymentStatus.captured, capture_id="CAP-O")
    db.add(payment)
    db.flush()
    db.add(
        PaymentRefund(
            payment_id=payment.id,
            paypal_refund_id="R-O",
            amount=Decimal("12.00"),
            source=PaymentRefundSource.paypal,
        )
    )
    db.flush()
    db.refresh(payment)
    assert payment.refundable == Decimal("0.00")


def test_an_uncaptured_payment_has_nothing_to_refund(db: Session) -> None:
    order = foreign_order(db, "nocap@example.com")
    payment = _payment(order)
    db.add(payment)
    db.flush()
    assert payment.refundable == Decimal("0.00")


def test_one_default_method_per_customer(db: Session) -> None:
    order = foreign_order(db, "default@example.com")
    for token, default in (("T-1", True), ("T-2", False)):
        db.add(
            SavedPaymentMethod(
                customer_id=order.customer_id,
                paypal_token_id=token,
                kind=PaymentMethodKind.card,
                display_hint="Visa ending 4242",
                is_default=default,
            )
        )
    db.flush()
    db.add(
        SavedPaymentMethod(
            customer_id=order.customer_id,
            paypal_token_id="T-3",
            kind=PaymentMethodKind.paypal,
            display_hint="a@example.com",
            is_default=True,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
