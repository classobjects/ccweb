# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PayPal webhooks: verified first, handled once, every money event recorded."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from app import paypal, paypal_events, throttle
from app.config import settings
from app.main import app
from app.models import (
    Customer,
    Listing,
    OutboundMail,
    Payment,
    PaymentDispute,
    PaymentMethodKind,
    PaymentRefundSource,
    PaymentStatus,
    PaypalWebhookEvent,
    SalesOrder,
    SalesOrderChangeKind,
    SavedPaymentMethod,
)
from app.paypal import PayPalClient
from app.store_checkout import LATE_CAPTURE_ATTENTION, PENDING_CAPTURE_ATTENTION
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_checkout_payments import _capture, _start, _status
from tests.test_refunds import (
    RefundPayPal,
    history,
    move,
    paid_order,
    refund,
    refund_event,
    refunds_of,
    stock,
)


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[RefundPayPal]:
    """Payments on, the owner's address set, and PayPal faked."""
    fake = RefundPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "shop_owner_email", "owner@example.com")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


_URL = "/api/paypal/webhook"
_HEADERS = {
    "paypal-auth-algo": "SHA256withRSA",
    "paypal-cert-url": "https://api.paypal.com/cert",
    "paypal-transmission-id": "tid",
    "paypal-transmission-sig": "sig",
    "paypal-transmission-time": "2026-12-11T00:00:00Z",
    "content-type": "application/json",
}


def post(client: TestClient, event: dict[str, Any]) -> Response:
    """Deliver one event as PayPal does: raw JSON with its signature headers."""
    return client.post(_URL, content=json.dumps(event).encode(), headers=_HEADERS)


def events(db: Session) -> list[PaypalWebhookEvent]:
    """Every stored event, read fresh."""
    db.expire_all()
    return list(db.scalars(select(PaypalWebhookEvent).order_by(PaypalWebhookEvent.id)))


def owner_mail(db: Session) -> list[OutboundMail]:
    """The mail queued for the shop's owner."""
    return list(
        db.scalars(
            select(OutboundMail).where(OutboundMail.to_address == "owner@example.com")
        )
    )


def order(db: Session, order_id: int) -> SalesOrder:
    """The order, read fresh."""
    db.expire_all()
    return db.get_one(SalesOrder, order_id)


def capture_event(
    paypal_order_id: str,
    capture_id: str,
    kind: str = "COMPLETED",
    value: Decimal | None = None,
) -> dict[str, Any]:
    """A `PAYMENT.CAPTURE.<kind>` event for a capture of a PayPal order.

    `value` is what PayPal took; give the order's total for a capture that
    matches it.
    """
    return {
        "id": f"WH-{kind}-{capture_id}",
        "event_type": f"PAYMENT.CAPTURE.{kind}",
        "resource": {
            "id": capture_id,
            "status": kind,
            "amount": {
                "currency_code": "USD",
                "value": f"{value or Decimal('189.00'):.2f}",
            },
            "supplementary_data": {"related_ids": {"order_id": paypal_order_id}},
        },
    }


def dispute_event(
    kind: str, dispute_id: str, capture_id: str, status: str
) -> dict[str, Any]:
    """A `CUSTOMER.DISPUTE.<kind>` event over one capture."""
    return {
        "id": f"WH-{kind}-{dispute_id}",
        "event_type": f"CUSTOMER.DISPUTE.{kind}",
        "resource": {
            "dispute_id": dispute_id,
            "reason": "MERCHANDISE_OR_SERVICE_NOT_RECEIVED",
            "status": status,
            "disputed_transactions": [{"seller_transaction_id": capture_id}],
        },
    }


def test_an_unverified_event_changes_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    mails = len(db.scalars(select(OutboundMail)).all())
    pp.verified = False

    response = post(client, refund_event("RF-X", payment.amount, payment.capture_id))

    assert response.status_code == 400, response.text
    assert events(db) == []
    assert refunds_of(db, payment.id) == []
    assert _status(db, order_id) == "paid"
    assert len(db.scalars(select(OutboundMail)).all()) == mails


def test_no_webhook_id_refuses_every_event(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"verification_status": "SUCCESS"})

    monkeypatch.setattr(settings, "paypal_webhook_id", None)
    real = PayPalClient(
        settings, http=httpx.Client(transport=httpx.MockTransport(answer))
    )
    monkeypatch.setattr(paypal, "client", lambda: real)

    response = post(client, capture_event("PP-ORDER-1", "CAP-FORGED"))

    assert response.status_code == 400, response.text
    assert sent == []
    assert events(db) == []
    assert _status(db, order_id) == "pending"


def test_a_repeated_event_is_handled_once(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    _order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    event = refund_event("RF-SITE", Decimal("10.00"), payment.capture_id)

    first = post(client, event)
    mails = len(db.scalars(select(OutboundMail)).all())
    second = post(client, event)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(refunds_of(db, payment.id)) == 1
    assert len(events(db)) == 1
    assert len(db.scalars(select(OutboundMail)).all()) == mails


def test_the_webhook_for_our_own_refund_adds_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    assert refund(client, admin_headers, order_id).status_code == 200
    left = stock(db, listing)

    response = post(
        client,
        refund_event(
            "RF-1",
            payment.amount,
            payment.capture_id,
            custom_id=f"refund-{payment.id}-1",
        ),
    )

    assert response.status_code == 200, response.text
    rows = refunds_of(db, payment.id)
    assert [(r.paypal_refund_id, r.source) for r in rows] == [
        ("RF-1", PaymentRefundSource.console)
    ]
    assert stock(db, listing) == left
    assert order(db, order_id).attention is None
    assert len(events(db)) == 1


def test_a_refund_on_paypal_flags_the_order_and_keeps_stock(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    left = stock(db, listing)
    before = len(owner_mail(db))

    response = post(client, refund_event("RF-SITE", payment.amount, payment.capture_id))

    assert response.status_code == 200, response.text
    assert _status(db, order_id) == "refunded"
    assert stock(db, listing) == left
    assert order(db, order_id).attention == "Refunded on PayPal: decide about the stock"
    rows = refunds_of(db, payment.id)
    assert [(r.paypal_refund_id, r.source, r.refunded_by_id) for r in rows] == [
        ("RF-SITE", PaymentRefundSource.paypal, None)
    ]
    assert history(db, order_id, SalesOrderChangeKind.refund) == [
        f"{payment.amount:.2f}"
    ]
    assert len(owner_mail(db)) == before + 1


def test_a_partial_refund_on_paypal_keeps_the_status_and_flags_the_order(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None

    response = post(
        client, refund_event("RF-PART", Decimal("5.00"), payment.capture_id)
    )

    assert response.status_code == 200, response.text
    assert _status(db, order_id) == "paid"
    assert order(db, order_id).attention == "Partly refunded on PayPal"


@pytest.mark.parametrize("then", ["canceled", "shipped"])
def test_a_paypal_site_refund_can_still_move_on(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    then: str,
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    held = stock(db, listing)
    post(client, refund_event("RF-SITE", payment.amount, payment.capture_id))
    assert stock(db, listing) == held

    moved = move(client, admin_headers, order_id, then)

    assert moved.status_code == 200, moved.text
    assert moved.json()["status"] == then
    returned = held + 1 if then == "canceled" else held
    assert stock(db, listing) == returned
    # Moved again, nothing more comes back.
    again = move(client, admin_headers, order_id, "canceled")
    assert again.status_code == 200, again.text
    assert stock(db, listing) == returned


def test_a_listing_under_a_kept_stock_refund_cannot_be_ended(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    """The order still holds its stock, which a cancel would return to it."""
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    post(client, refund_event("RF-SITE", payment.amount, payment.capture_id))

    refused = client.post(f"/api/listings/{listing.id}/end", headers=admin_headers)

    assert refused.status_code == 409, refused.text
    assert f"order #{order_id}" in refused.json()["detail"]
    canceled = move(client, admin_headers, order_id, "canceled")
    assert canceled.status_code == 200, canceled.text
    ended = client.post(f"/api/listings/{listing.id}/end", headers=admin_headers)
    assert ended.status_code == 200, ended.text


def test_a_console_refunded_order_does_not_hold_its_listing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    assert refund(client, admin_headers, order_id).status_code == 200

    ended = client.post(f"/api/listings/{listing.id}/end", headers=admin_headers)

    assert ended.status_code == 200, ended.text


def test_a_console_refund_still_blocks_moving_on(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    assert refund(client, admin_headers, order_id).status_code == 200

    refused = move(client, admin_headers, order_id, "shipped")

    assert refused.status_code == 409, refused.text


def test_a_dispute_flags_the_order_and_mails_the_owner(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    before = len(owner_mail(db))

    opened = post(
        client, dispute_event("CREATED", "PP-D-1", payment.capture_id, "OPEN")
    )

    assert opened.status_code == 200, opened.text
    dispute = db.scalars(select(PaymentDispute)).one()
    assert dispute.payment_id == payment.id
    assert dispute.paypal_dispute_id == "PP-D-1"
    assert dispute.reason == "MERCHANDISE_OR_SERVICE_NOT_RECEIVED"
    assert dispute.status == "OPEN"
    assert dispute.resolved_at is None
    assert order(db, order_id).attention == "Dispute opened on PayPal"
    assert len(owner_mail(db)) == before + 1
    assert len(history(db, order_id, SalesOrderChangeKind.dispute)) == 1

    resolved = post(
        client, dispute_event("RESOLVED", "PP-D-1", payment.capture_id, "RESOLVED")
    )

    assert resolved.status_code == 200, resolved.text
    db.expire_all()
    dispute = db.scalars(select(PaymentDispute)).one()
    assert dispute.status == "RESOLVED"
    assert dispute.resolved_at is not None
    assert order(db, order_id).attention == "Dispute opened on PayPal"
    assert len(history(db, order_id, SalesOrderChangeKind.dispute)) == 2


def test_a_missed_capture_is_recorded_by_webhook(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)

    response = post(client, capture_event("PP-ORDER-1", "CAP-HOOK"))

    assert response.status_code == 200, response.text
    assert _status(db, order_id) == "paid"
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-HOOK"


def test_a_capture_for_a_canceled_order_is_recorded_and_flagged(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    abandoned = client.post(
        f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers
    )
    assert abandoned.status_code == 204
    total = order(db, order_id).total_amount

    response = post(client, capture_event("PP-ORDER-1", "CAP-LATE", value=total))

    assert response.status_code == 200, response.text
    assert _status(db, order_id) == "canceled"
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert order(db, order_id).attention == LATE_CAPTURE_ATTENTION
    assert len(events(db)) == 1


def test_refunding_a_late_capture_on_paypal_keeps_it_canceled(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    """Paid after it was canceled, then refunded in full on PayPal."""
    order_id = _start(client, customer_headers, listing)
    client.post(f"/api/payments/checkout/{order_id}/abandon", headers=customer_headers)
    total = order(db, order_id).total_amount
    post(client, capture_event("PP-ORDER-1", "CAP-LATE", value=total))
    payment = db.scalars(select(Payment)).one()
    left = stock(db, listing)

    response = post(client, refund_event("RF-SITE", payment.amount, "CAP-LATE"))

    assert response.status_code == 200, response.text
    assert [r.paypal_refund_id for r in refunds_of(db, payment.id)] == ["RF-SITE"]
    assert _status(db, order_id) == "canceled"
    assert order(db, order_id).attention is None
    assert history(db, order_id, SalesOrderChangeKind.refund) == [f"{total:.2f}"]
    assert stock(db, listing) == left
    assert len(events(db)) == 2


def test_a_vault_save_that_collides_still_records_the_capture(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    monkeypatch: pytest.MonkeyPatch,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    """Another request saved the same token first: the money still counts."""
    from app import store_checkout

    order_id = _start(client, customer_headers, listing)
    payment = db.scalars(select(Payment)).one()
    payment.save_method = True
    customer = db.get_one(Customer, order(db, order_id).customer_id)
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id="TOKEN-DUP",
            kind=PaymentMethodKind.card,
            display_hint="Visa ending 4242",
        )
    )
    db.commit()

    def collide(session: Session, buyer: Customer, *_rest: object) -> None:
        session.add(
            SavedPaymentMethod(
                customer_id=buyer.id,
                paypal_token_id="TOKEN-DUP",
                kind=PaymentMethodKind.card,
                display_hint="Visa ending 4242",
            )
        )

    monkeypatch.setattr(store_checkout, "_keep_vaulted_method", collide)
    total = order(db, order_id).total_amount

    response = post(client, capture_event("PP-ORDER-1", "CAP-HOOK", value=total))

    assert response.status_code == 200, response.text
    assert _status(db, order_id) == "paid"
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.captured
    assert payment.capture_id == "CAP-HOOK"
    assert len(history(db, order_id, SalesOrderChangeKind.payment)) == 1
    assert len(db.scalars(select(SavedPaymentMethod)).all()) == 1


def test_a_denial_replaces_the_pending_note(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    pp.capture_status = "PENDING"
    assert _capture(client, customer_headers, order_id).status_code == 202
    assert order(db, order_id).attention == PENDING_CAPTURE_ATTENTION

    response = post(client, capture_event("PP-ORDER-1", "CAP-NO", "DENIED"))

    assert response.status_code == 200, response.text
    assert order(db, order_id).attention == "PayPal denied the payment"
    assert _status(db, order_id) == "pending"


def test_a_refund_before_its_capture_is_sent_again_later(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    """PayPal's refund notification overtook its capture notification."""
    order_id = _start(client, customer_headers, listing)
    total = order(db, order_id).total_amount
    early = refund_event("RF-EARLY", total, "CAP-HOOK")
    early["resource"]["supplementary_data"] = {
        "related_ids": {"order_id": "PP-ORDER-1"}
    }

    refused = post(client, early)

    assert refused.status_code == 503, refused.text
    assert events(db) == []
    assert _status(db, order_id) == "pending"
    payment = db.scalars(select(Payment)).one()
    assert refunds_of(db, payment.id) == []

    captured = post(client, capture_event("PP-ORDER-1", "CAP-HOOK", value=total))
    assert captured.status_code == 200, captured.text
    again = post(client, early)

    assert again.status_code == 200, again.text
    assert [r.paypal_refund_id for r in refunds_of(db, payment.id)] == ["RF-EARLY"]
    assert _status(db, order_id) == "refunded"
    assert len(events(db)) == 2


def test_a_denied_capture_flags_the_order(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    before = len(owner_mail(db))

    response = post(client, capture_event("PP-ORDER-1", "CAP-NO", "DENIED"))

    assert response.status_code == 200, response.text
    payment = db.scalars(select(Payment)).one()
    assert payment.status == PaymentStatus.denied
    assert _status(db, order_id) == "pending"
    assert order(db, order_id).attention == "PayPal denied the payment"
    assert len(owner_mail(db)) == before + 1


def test_an_unknown_event_type_is_stored_and_ignored(
    client: TestClient, db: Session, pp: RefundPayPal
) -> None:
    response = post(
        client,
        {"id": "WH-ODD", "event_type": "BILLING.PLAN.CREATED", "resource": {"id": "P"}},
    )

    assert response.status_code == 200, response.text
    stored = events(db)
    assert [(e.event_id, e.event_type, e.resource_id) for e in stored] == [
        ("WH-ODD", "BILLING.PLAN.CREATED", "P")
    ]
    assert db.scalars(select(OutboundMail)).all() == []


def test_an_event_for_an_unknown_payment_is_stored(
    client: TestClient, db: Session, pp: RefundPayPal
) -> None:
    response = post(client, refund_event("RF-NONE", Decimal("1.00"), "CAP-NONE"))

    assert response.status_code == 200, response.text
    assert len(events(db)) == 1


def test_a_handler_bug_is_a_500_and_stores_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_db: Session, _resource: dict[str, Any]) -> None:
        raise RuntimeError("bug")

    monkeypatch.setitem(paypal_events.HANDLERS, "PAYMENT.CAPTURE.DENIED", broken)
    # Not entered as a context: the `client` fixture has run the app's startup.
    raw_client = TestClient(app, raise_server_exceptions=False)
    response = post(raw_client, capture_event("PP-ORDER-1", "CAP-NO", "DENIED"))

    assert response.status_code == 500
    assert events(db) == []


def test_failed_verifications_are_limited_per_address(
    client: TestClient, db: Session, pp: RefundPayPal
) -> None:
    pp.verified = False
    allowed = throttle.WEBHOOK_FAILURES_BY_ADDRESS.attempts
    event = {"id": "WH-F", "event_type": "X", "resource": {}}

    answers = [post(client, event).status_code for _ in range(allowed + 1)]

    assert answers == [400] * allowed + [429]
    assert pp.verify_calls == allowed


def test_a_verified_event_is_never_slowed(
    client: TestClient, db: Session, pp: RefundPayPal
) -> None:
    allowed = throttle.WEBHOOK_FAILURES_BY_ADDRESS.attempts

    answers = [
        post(client, {"id": f"WH-{n}", "event_type": "X", "resource": {}}).status_code
        for n in range(allowed + 5)
    ]

    assert answers == [200] * (allowed + 5)
