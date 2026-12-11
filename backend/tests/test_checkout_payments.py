# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Checkout pays through PayPal: create, capture, abandon (PayPal faked)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest
from app import paypal
from app.account_state import add_shipping_address
from app.config import settings
from app.models import (
    Authenticity,
    Currency,
    Customer,
    Disposition,
    InventoryItem,
    ItemKind,
    ItemStatus,
    Listing,
    OutboundMail,
    Payment,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderItem,
    SalesOrderStatus,
    SavedPaymentMethod,
    StorageForm,
    User,
    UserRole,
    ValuationBasis,
    utcnow,
)
from app.order_writes import change_status, customer_for_user
from app.paypal import PayPalError, VaultRequest
from app.sales_venues import store_venue_id
from app.schemas import OrderLineIn, OrderOut, ShipToIn
from app.security import hash_password
from app.store_checkout import LATE_CAPTURE_ATTENTION, place_checkout_order
from fastapi import Response as FastResponse
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.builders import code_id, post_order


class FakePayPal:
    """Stands in for `paypal.client()`: records calls, answers as scripted."""

    def __init__(self) -> None:
        """Script the defaults: a completed PayPal-balance capture."""
        self.created: list[dict[str, Any]] = []
        self.captured: list[tuple[str, str]] = []
        self.create_error: PayPalError | None = None
        self.capture_error: PayPalError | None = None
        self.during_capture: Callable[[], None] | None = None
        self.capture_status = "COMPLETED"
        self.payment_source: dict[str, Any] = {
            "paypal": {"email_address": "buyer@example.com"}
        }

    def create_order(self, **kwargs: object) -> dict[str, Any]:
        """Record the call; fail when scripted to."""
        if self.create_error is not None:
            raise self.create_error
        self.created.append(kwargs)
        return {"id": f"PP-ORDER-{len(self.created)}"}

    def capture_order(self, order_id: str, *, request_id: str) -> dict[str, Any]:
        """Record the call; answer with one capture of the scripted status."""
        self.captured.append((order_id, request_id))
        if self.during_capture is not None:
            self.during_capture()
        if self.capture_error is not None:
            raise self.capture_error
        capture: dict[str, Any] = {"status": self.capture_status}
        if self.capture_status == "COMPLETED":
            capture["id"] = f"CAP-{len(self.captured)}"
        return {
            "id": order_id,
            "status": "COMPLETED",
            "payment_source": self.payment_source,
            "purchase_units": [{"payments": {"captures": [capture]}}],
        }


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakePayPal]:
    """Payments on, and PayPal faked."""
    fake = FakePayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def _checkout(
    client: TestClient,
    headers: dict[str, str],
    listing: Listing,
    quantity: int = 1,
    **extra: object,
) -> Response:
    """POST /payments/checkout for one listing."""
    return client.post(
        "/api/payments/checkout",
        json={
            "items": [{"listing_id": listing.id, "quantity": quantity}],
            **extra,
        },
        headers=headers,
    )


def _status(db: Session, order_id: int) -> str:
    """The order's status code, read fresh."""
    db.expire_all()
    order = db.get_one(SalesOrder, order_id)
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def test_checkout_creates_the_order_and_the_paypal_order(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    response = _checkout(client, customer_headers, listing)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paypal_order_id"] == "PP-ORDER-1"
    order = db.get_one(SalesOrder, body["order_id"])
    payment = db.scalars(select(Payment)).one()
    assert payment.sales_order_id == order.id
    assert payment.status == PaymentStatus.created
    assert payment.amount == order.total_amount
    assert payment.paypal_order_id == "PP-ORDER-1"
    call = pp.created[0]
    assert call["request_id"] == f"order-{payment.id}"
    assert call["reference"] == f"ccweb-{order.id}"
    assert call["vault"] is None
    assert call["total"].total == order.total_amount
    assert _status(db, order.id) == "pending"


def test_payments_off_is_503(
    client: TestClient, listing: Listing, customer_headers: dict[str, str]
) -> None:
    response = _checkout(client, customer_headers, listing)
    assert response.status_code == 503
    assert response.json()["detail"] == "Payments are not set up"


def test_a_paypal_failure_writes_nothing(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    before = listing.quantity_available
    pp.create_error = PayPalError("boom", status=500)
    response = _checkout(client, customer_headers, listing)
    assert response.status_code == 502
    assert response.json()["detail"] == (
        "PayPal could not start the payment; nothing was charged"
    )
    assert db.scalars(select(SalesOrder)).all() == []
    assert db.scalars(select(Payment)).all() == []
    db.refresh(listing)
    assert listing.quantity_available == before


def _start(
    client: TestClient,
    headers: dict[str, str],
    listing: Listing,
    quantity: int = 1,
    **extra: object,
) -> int:
    """Check out one listing and return the order id."""
    response = _checkout(client, headers, listing, quantity, **extra)
    assert response.status_code == 200, response.text
    return int(response.json()["order_id"])


def _capture(client: TestClient, headers: dict[str, str], order_id: int) -> Response:
    """POST the capture."""
    return client.post(f"/api/payments/checkout/{order_id}/capture", headers=headers)


def test_capture_marks_paid_and_mails_both_sides(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", "owner@example.com")
    order_id = _start(client, customer_headers, listing)
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
    assert response.json()["paid_by_paypal"] is True
    assert response.json()["paid_with"] == "buyer@example.com"
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-1"
    assert payment.method is not None
    assert payment.method.value == "paypal"
    assert payment.captured_at is not None
    assert pp.captured == [("PP-ORDER-1", f"capture-{payment.id}-0")]
    kinds = {
        c.change
        for c in db.scalars(
            select(SalesOrderChange).where(SalesOrderChange.sales_order_id == order_id)
        )
    }
    assert SalesOrderChangeKind.payment in kinds
    assert SalesOrderChangeKind.status in kinds
    mails = db.scalars(select(OutboundMail)).all()
    assert {m.to_address for m in mails} == {
        "customer@example.com",
        "owner@example.com",
    }
    receipt = next(m for m in mails if m.to_address == "customer@example.com")
    assert str(order_id) in receipt.body
    assert "buyer@example.com" in receipt.body


def test_capture_takes_the_completed_capture_of_several(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)

    def two_captures(order_id: str, *, request_id: str) -> dict[str, Any]:
        return {
            "id": order_id,
            "status": "COMPLETED",
            "payment_source": pp.payment_source,
            "purchase_units": [
                {
                    "payments": {
                        "captures": [
                            {"id": "CAP-DECLINED", "status": "DECLINED"},
                            {"id": "CAP-GOOD", "status": "COMPLETED"},
                        ]
                    }
                }
            ],
        }

    monkeypatch.setattr(pp, "capture_order", two_captures)
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-GOOD"


def test_capture_twice_is_harmless(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    assert _capture(client, customer_headers, order_id).status_code == 200
    mails = len(db.scalars(select(OutboundMail)).all())
    again = _capture(client, customer_headers, order_id)
    assert again.status_code == 200
    assert again.json()["status"] == "paid"
    assert len(pp.captured) == 1
    assert len(db.scalars(select(OutboundMail)).all()) == mails


def test_a_declined_capture_leaves_the_order_pending(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_status = "DECLINED"
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 422
    assert response.json() == {
        "detail": "That payment method was declined. Choose another.",
        "issue": "PAYMENT_DENIED",
    }
    assert _status(db, order_id) == "pending"
    assert db.scalars(select(Payment)).one().status == PaymentStatus.denied


def test_an_instrument_declined_error_is_422_and_stays_pending(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_error = PayPalError("no", status=422, issue="INSTRUMENT_DECLINED")
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 422
    assert response.json() == {
        "detail": "That payment method was declined. Choose another.",
        "issue": "INSTRUMENT_DECLINED",
    }
    assert _status(db, order_id) == "pending"
    assert db.scalars(select(Payment)).one().status == PaymentStatus.created


def test_a_pending_capture_is_202_and_changes_nothing(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_status = "PENDING"
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    assert db.scalars(select(Payment)).one().status == PaymentStatus.created
    assert _status(db, order_id) == "pending"


def test_save_during_purchase_keeps_the_token(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(
        client, customer_headers, listing, save_method=True, method="card"
    )
    vault = pp.created[0]["vault"]
    assert vault == VaultRequest("card", None)
    pp.payment_source = {
        "card": {
            "brand": "VISA",
            "last_digits": "4242",
            "attributes": {
                "vault": {
                    "id": "TOKEN-1",
                    "status": "VAULTED",
                    "customer": {"id": "PPCUST-1"},
                }
            },
        }
    }
    assert _capture(client, customer_headers, order_id).status_code == 200
    saved = db.scalars(select(SavedPaymentMethod)).one()
    assert saved.paypal_token_id == "TOKEN-1"
    assert saved.display_hint == "Visa ending 4242"
    assert saved.kind.value == "card"
    assert saved.is_default is True
    customer = db.scalars(select(Customer)).one()
    assert customer.paypal_customer_id == "PPCUST-1"
    payment = db.scalars(select(Payment)).one()
    assert payment.method is not None
    assert payment.method.value == "card"


def test_a_token_that_is_not_vaulted_is_not_kept(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(
        client, customer_headers, listing, save_method=True, method="card"
    )
    pp.payment_source = {
        "card": {
            "brand": "VISA",
            "last_digits": "4242",
            "attribute": {"vault": {"id": "T", "status": "APPROVED"}},
        }
    }
    assert _capture(client, customer_headers, order_id).status_code == 200
    assert db.scalars(select(SavedPaymentMethod)).all() == []


def test_saving_paypal_during_purchase_is_refused(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    response = _checkout(client, customer_headers, listing, save_method=True)
    assert response.status_code == 422
    assert response.json()["detail"] == "Save PayPal or Venmo from your Account page"
    assert db.scalars(select(SalesOrder)).all() == []


def test_abandon_returns_the_stock(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    before = listing.quantity_available
    order_id = _start(client, customer_headers, listing, quantity=2)
    db.refresh(listing)
    assert listing.quantity_available == before - 2
    response = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )
    assert response.status_code == 204
    db.refresh(listing)
    assert listing.quantity_available == before
    assert _status(db, order_id) == "canceled"
    assert db.scalars(select(Payment)).one().status == PaymentStatus.voided


def test_abandon_leaves_a_paid_order_alone(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    _capture(client, customer_headers, order_id)
    response = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )
    assert response.status_code == 204
    assert _status(db, order_id) == "paid"


def test_another_buyers_order_is_404(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    make_other_buyer: Callable[[], dict[str, str]],
) -> None:
    order_id = _start(client, customer_headers, listing)
    other = make_other_buyer()
    assert _capture(client, other, order_id).status_code == 404
    abandon = client.post(f"/api/payments/checkout/{order_id}/abandon", headers=other)
    assert abandon.status_code == 404


@pytest.fixture
def make_other_buyer(client: TestClient, db: Session) -> Callable[[], dict[str, str]]:
    """Sign in a second customer."""
    from app.security import hash_password

    def make() -> dict[str, str]:
        user = User(
            email="other@example.com",
            hashed_password=hash_password("otherpassword"),
        )
        db.add(user)
        db.commit()
        login = client.post(
            "/api/auth/login",
            data={"username": "other@example.com", "password": "otherpassword"},
        )
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    return make


def test_buyers_cannot_skip_payment(
    client: TestClient,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    response = post_order(client, customer_headers, listing.id, 1)
    assert response.status_code == 409
    assert response.json()["detail"] == "Pay at checkout with PayPal"


def test_managers_still_place_orders_when_payments_are_on(
    client: TestClient,
    pp: FakePayPal,
    listing: Listing,
    admin_headers: dict[str, str],
) -> None:
    response = post_order(client, admin_headers, listing.id, 1)
    assert response.status_code != 409 or "Pay at checkout" not in response.text


def test_payments_off_keeps_release_one_checkout(
    client: TestClient, listing: Listing, customer_headers: dict[str, str]
) -> None:
    response = post_order(client, customer_headers, listing.id, 1)
    assert response.status_code == 201
    assert response.json()["status"] == "pending"


def test_checkout_refuses_a_total_the_buyer_did_not_see(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    before = listing.quantity_available
    response = _checkout(
        client, customer_headers, listing, expected_total=str(Decimal("0.01"))
    )
    assert response.status_code == 409
    assert "The total has changed" in response.json()["detail"]
    assert pp.created == []
    db.refresh(listing)
    assert listing.quantity_available == before


def test_an_incomplete_account_is_the_release_one_409(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = db.scalars(select(Customer)).one()
    customer.phone = None
    db.commit()
    response = _checkout(client, customer_headers, listing)
    assert response.status_code == 409
    assert response.json()["detail"] == "Complete your account first"
    assert "phone" in response.json()["missing"]


def _payment_lines(db: Session, order_id: int) -> list[str]:
    """The `after` text of the order's payment history rows."""
    return [
        c.to_value or ""
        for c in db.scalars(
            select(SalesOrderChange).where(
                SalesOrderChange.sales_order_id == order_id,
                SalesOrderChange.change == SalesOrderChangeKind.payment,
            )
        )
    ]


RACE_TITLE = "PAYRACE Item"
RACE_EMAIL = "payrace@example.com"


@pytest.fixture
def committed(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Real, committing sessions (as `tests/test_concurrency.py`); cleans up."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    with factory() as cleanup:
        cleanup.query(Payment).delete()
        cleanup.query(OutboundMail).delete()
        cleanup.query(SalesOrderChange).delete()
        cleanup.query(SalesOrderItem).delete()
        cleanup.query(SalesOrder).delete()
        cleanup.query(Customer).delete()
        cleanup.query(Listing).delete()
        cleanup.query(InventoryItem).filter(
            InventoryItem.source_title == RACE_TITLE
        ).delete(synchronize_session=False)
        cleanup.query(User).filter(User.email == RACE_EMAIL).delete(
            synchronize_session=False
        )
        cleanup.commit()


def _seed_open_payment(factory: sessionmaker[Session]) -> tuple[int, int, int]:
    """Commit a buyer with a pending order and a `created` payment.

    Returns the user id, the order id and the payment id.
    """
    with factory() as session:
        item = InventoryItem(
            source_title=RACE_TITLE,
            item_kind_id=code_id(session, ItemKind, "coin"),
            storage_form_id=code_id(session, StorageForm, "single"),
            authenticity_id=code_id(session, Authenticity, "unverified"),
            status_id=code_id(session, ItemStatus, "received"),
            disposition_id=code_id(session, Disposition, "listed"),
            valuation_basis_id=code_id(session, ValuationBasis, "numismatic"),
        )
        session.add(item)
        session.flush()
        session.add(
            Listing(
                inventory_item_id=item.id,
                price=Decimal("100.00"),
                currency_id=code_id(session, Currency, "USD"),
                sales_venue_id=store_venue_id(session),
                quantity_available=3,
            )
        )
        user = User(
            email=RACE_EMAIL,
            hashed_password=hash_password("racepassword"),
            role=UserRole.customer,
            email_verified_at=utcnow(),
        )
        session.add(user)
        session.commit()
        customer = customer_for_user(session, user)
        customer.phone = "860-555-0100"
        session.flush()
        add_shipping_address(
            session,
            customer,
            ShipToIn(line1="1 Main St", city="Albany", state="NY", postal_code="12207"),
        )
        session.commit()
        listing_id = session.scalars(select(Listing.id)).one()
        order = place_checkout_order(
            session, user, [OrderLineIn(listing_id=listing_id, quantity=1)], None
        )
        payment = Payment(
            sales_order_id=order.id,
            paypal_order_id="PP-RACE-1",
            amount=order.total_amount,
            status=PaymentStatus.created,
        )
        session.add(payment)
        session.commit()
        return user.id, order.id, payment.id


def test_capture_does_not_void_a_payment_captured_meanwhile(
    committed: sessionmaker[Session],
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another request captures after this one's first read; this one yields.

    Real commits from a second session, the route called directly on its own
    session (as `tests/test_concurrency.py`): the route's payment object is
    genuinely stale (`created`), so only re-reading it under the lock stops
    the route from voiding a captured payment.
    """
    from app.routers import payments

    user_id, order_id, payment_id = _seed_open_payment(committed)
    real = payments._latest_payment

    def read_then_get_captured(session: Session, oid: int) -> Payment | None:
        found = real(session, oid)
        assert found is not None
        assert found.status == PaymentStatus.created
        with committed() as other:
            row = other.get_one(Payment, payment_id)
            row.status = PaymentStatus.captured
            row.capture_id = "CAP-OTHER"
            row.method = PaymentMethodKind.paypal
            other.flush()
            change_status(other, oid, "paid", None, from_paypal=True)
            other.commit()
        return found

    monkeypatch.setattr(payments, "_latest_payment", read_then_get_captured)
    with committed() as route_db:
        route_db.autoflush = False
        user = route_db.get_one(User, user_id)
        out = payments.capture_checkout(order_id, route_db, user, FastResponse())
        assert isinstance(out, OrderOut)
        assert out.status == "paid"
    with committed() as check:
        payment = check.get_one(Payment, payment_id)
        assert payment.status == PaymentStatus.captured
        assert payment.capture_id == "CAP-OTHER"
    assert pp.captured == []


def test_record_capture_locks_order_before_payment(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    locks: list[str] = []

    def watch(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if "FOR UPDATE" in statement:
            if "FROM sales_order " in statement:
                locks.append("order")
            elif "FROM payment " in statement:
                locks.append("payment")

    def start_watching() -> None:
        event.listen(db.get_bind(), "before_cursor_execute", watch)

    pp.during_capture = start_watching
    try:
        assert _capture(client, customer_headers, order_id).status_code == 200
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", watch)
    assert "payment" in locks
    assert locks.index("order") < locks.index("payment")


def test_a_denied_capture_is_in_the_history(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_status = "DECLINED"
    pp.payment_source = {"card": {"brand": "VISA", "last_digits": "4242"}}
    assert _capture(client, customer_headers, order_id).status_code == 422
    lines = _payment_lines(db, order_id)
    assert len(lines) == 1
    assert lines[0].startswith("Declined: ")
    assert lines[0].endswith("by Visa ending 4242")


def test_a_declined_capture_retries_with_a_new_request_id(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_error = PayPalError("no", status=422, issue="INSTRUMENT_DECLINED")
    assert _capture(client, customer_headers, order_id).status_code == 422
    pp.capture_error = None
    assert _capture(client, customer_headers, order_id).status_code == 200
    payment = db.scalars(select(Payment)).one()
    assert [rid for _oid, rid in pp.captured] == [
        f"capture-{payment.id}-0",
        f"capture-{payment.id}-1",
    ]
    assert "Declined: choose another method" in _payment_lines(db, order_id)


def test_a_timed_out_capture_retries_with_the_same_request_id(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_error = PayPalError("timeout", status=0)
    assert _capture(client, customer_headers, order_id).status_code == 502
    pp.capture_error = None
    assert _capture(client, customer_headers, order_id).status_code == 200
    ids = {rid for _oid, rid in pp.captured}
    assert len(ids) == 1


def test_abandon_never_errors(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    from app.routers import payments
    from fastapi import HTTPException

    order_id = _start(client, customer_headers, listing)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise HTTPException(status_code=409, detail="no")

    monkeypatch.setattr(payments, "change_status", refuse)
    response = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )
    assert response.status_code == 204
    assert _status(db, order_id) == "pending"
    assert db.scalars(select(Payment)).one().status == PaymentStatus.created


def _cancel_by_owner(db: Session, order_id: int, admin: User) -> None:
    """The owner cancels the order, as a committed change."""
    change_status(db, order_id, "canceled", admin)
    db.commit()


def test_capture_after_cancel_charges_nothing(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    admin_user: User,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    _cancel_by_owner(db, order_id, admin_user)
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 409
    assert response.json()["detail"] == "This order was canceled; nothing was charged."
    assert pp.captured == []
    assert db.scalars(select(Payment)).one().status == PaymentStatus.voided


def test_a_capture_that_lands_after_cancel_is_recorded_and_flagged(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    admin_user: User,
    customer_headers: dict[str, str],
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", "owner@example.com")
    order_id = _start(client, customer_headers, listing)
    pp.during_capture = lambda: _cancel_by_owner(db, order_id, admin_user)
    response = _capture(client, customer_headers, order_id)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "This order was canceled; the owner will refund your payment."
    )
    db.expire_all()
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-1"
    assert payment.method is not None
    assert payment.captured_at is not None
    assert db.get_one(SalesOrder, order_id).attention == LATE_CAPTURE_ATTENTION
    assert _status(db, order_id) == "canceled"
    mails = db.scalars(select(OutboundMail)).all()
    assert [m.to_address for m in mails] == ["owner@example.com"]
    kinds = {
        c.change
        for c in db.scalars(
            select(SalesOrderChange).where(SalesOrderChange.sales_order_id == order_id)
        )
    }
    assert SalesOrderChangeKind.payment in kinds


def test_a_card_payment_is_paid_with_its_hint_and_listed_so(
    client: TestClient,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    pp.payment_source = {"card": {"brand": "VISA", "last_digits": "4242"}}
    order_id = _start(client, customer_headers, listing)
    captured = _capture(client, customer_headers, order_id)
    assert captured.json()["paid_with"] == "Visa ending 4242"
    shown = client.get(f"/api/orders/{order_id}", headers=customer_headers)
    assert shown.json()["paid_with"] == "Visa ending 4242"
    listed = client.get("/api/orders", headers=customer_headers).json()
    assert [o["paid_with"] for o in listed] == ["Visa ending 4242"]


def test_a_payment_with_no_hint_is_paid_with_its_kind(
    client: TestClient,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    pp.payment_source = {"paypal": {}}
    order_id = _start(client, customer_headers, listing)
    captured = _capture(client, customer_headers, order_id)
    assert captured.json()["paid_with"] == "PayPal"


def test_an_unpaid_order_has_no_paid_with(
    client: TestClient,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    shown = client.get(f"/api/orders/{order_id}", headers=customer_headers)
    assert shown.json()["paid_with"] is None


def test_a_declined_then_captured_order_shows_the_captured_hint(
    client: TestClient,
    db: Session,
    pp: FakePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.payment_source = {"card": {"brand": "VISA", "last_digits": "1111"}}
    pp.capture_error = PayPalError("no", status=422, issue="INSTRUMENT_DECLINED")
    assert _capture(client, customer_headers, order_id).status_code == 422
    pp.capture_error = None
    pp.payment_source = {"card": {"brand": "VISA", "last_digits": "4242"}}
    captured = _capture(client, customer_headers, order_id)
    assert captured.json()["paid_with"] == "Visa ending 4242"
    assert db.scalars(select(Payment)).one().display_hint == "Visa ending 4242"
