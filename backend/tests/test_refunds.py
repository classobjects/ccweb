# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Refunds from the console: sent to PayPal, recorded once, stock by the rules."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import pytest
from app import paypal, paypal_events
from app.config import settings
from app.models import (
    Listing,
    OutboundMail,
    Payment,
    PaymentRefund,
    PaymentRefundSource,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    User,
)
from app.order_writes import change_status
from app.paypal import PayPalError
from app.store_checkout import LATE_CAPTURE_ATTENTION
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.test_checkout_payments import FakePayPal, _capture, _start, _status


class RefundPayPal(FakePayPal):
    """Adds refunds and webhook checks to the checkout fake."""

    def __init__(self) -> None:
        """Refunds complete and every webhook is genuine unless scripted."""
        super().__init__()
        self.refunds: list[dict[str, Any]] = []
        self.refund_status = "COMPLETED"
        self.refund_error: PayPalError | None = None
        #: With `refund_error`: PayPal made the refund, and the answer was lost.
        self.made_before_error = False
        #: PayPal answers without the refund's amount.
        self.omit_amount = False
        self.during_refund: Callable[[dict[str, Any]], None] | None = None
        self.verified = True
        self.verify_calls = 0
        #: PayPal's own memory of request ids: a repeat gets the first answer.
        self.answered: dict[str, dict[str, Any]] = {}

    def refund_capture(
        self,
        capture_id: str,
        *,
        amount: Decimal | None,
        request_id: str,
        custom_id: str | None = None,
    ) -> dict[str, Any]:
        """Record the call; answer as PayPal would, replaying a known request id."""
        answer = self.answered.get(request_id)
        if answer is None:
            answer = {
                "id": f"RF-{len(self.answered) + 1}",
                "status": self.refund_status,
            }
            if not self.omit_amount:
                answer["amount"] = {"currency_code": "USD", "value": f"{amount:.2f}"}
        call = {
            "capture_id": capture_id,
            "amount": amount,
            "request_id": request_id,
            "custom_id": custom_id,
            "id": answer["id"],
        }
        self.refunds.append(call)
        if self.refund_error is not None:
            if self.made_before_error:
                self.answered[request_id] = answer
            raise self.refund_error
        self.answered[request_id] = answer
        if self.during_refund is not None:
            self.during_refund(call)
        return answer

    def verify_webhook(self, headers: object, raw_body: bytes) -> bool:
        """Count the call; answer as scripted."""
        self.verify_calls += 1
        return self.verified


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[RefundPayPal]:
    """Payments on, the owner's address set, and PayPal faked."""
    fake = RefundPayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "shop_owner_email", "owner@example.com")
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def paid_order(
    client: TestClient, db: Session, headers: dict[str, str], listing: Listing
) -> tuple[int, Payment]:
    """Check out one unit of `listing` and capture it: a paid PayPal order."""
    order_id = _start(client, headers, listing)
    response = _capture(client, headers, order_id)
    assert response.status_code == 200, response.text
    db.expire_all()
    payment = db.scalars(
        select(Payment).where(Payment.sales_order_id == order_id)
    ).one()
    return order_id, payment


def _version(client: TestClient, headers: dict[str, str], order_id: int) -> int:
    """The order's version as the console reads it."""
    return int(client.get(f"/api/orders/{order_id}", headers=headers).json()["version"])


def refund(
    client: TestClient,
    headers: dict[str, str],
    order_id: int,
    amount: str | None = None,
    version: int | None = None,
) -> Response:
    """POST the console's refund at the order's current version."""
    if version is None:
        version = _version(client, headers, order_id)
    return client.post(
        f"/api/orders/{order_id}/refund",
        json={"amount": amount, "version": version},
        headers=headers,
    )


def move(
    client: TestClient, headers: dict[str, str], order_id: int, status: str
) -> Response:
    """Move an order from the console's status dropdown."""
    return client.patch(
        f"/api/orders/{order_id}",
        json={"status": status, "version": _version(client, headers, order_id)},
        headers=headers,
    )


def refunds_of(db: Session, payment_id: int) -> list[PaymentRefund]:
    """The payment's refund rows, read fresh."""
    db.expire_all()
    return list(
        db.scalars(
            select(PaymentRefund)
            .where(PaymentRefund.payment_id == payment_id)
            .order_by(PaymentRefund.id)
        )
    )


def history(db: Session, order_id: int, kind: SalesOrderChangeKind) -> list[str]:
    """The `to_value` of the order's history rows of one kind, oldest first."""
    return [
        row.to_value or ""
        for row in db.scalars(
            select(SalesOrderChange)
            .where(
                SalesOrderChange.sales_order_id == order_id,
                SalesOrderChange.change == kind,
            )
            .order_by(SalesOrderChange.id)
        )
    ]


def stock(db: Session, listing: Listing) -> int:
    """The listing's quantity available, read fresh."""
    db.expire_all()
    return db.get_one(Listing, listing.id).quantity_available


def test_a_partial_refund_keeps_the_status(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    left = stock(db, listing)

    response = refund(client, admin_headers, order_id, "50.00")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
    assert pp.refunds[0]["capture_id"] == payment.capture_id
    assert pp.refunds[0]["amount"] == Decimal("50.00")
    rows = refunds_of(db, payment.id)
    assert [(r.paypal_refund_id, r.amount, r.source) for r in rows] == [
        ("RF-1", Decimal("50.00"), PaymentRefundSource.console)
    ]
    assert rows[0].refunded_by_id is not None
    assert history(db, order_id, SalesOrderChangeKind.refund) == ["50.00"]
    assert stock(db, listing) == left
    buyer = db.scalars(
        select(OutboundMail).where(OutboundMail.subject.contains("refund"))
    ).all()
    assert [m.to_address for m in buyer] == ["customer@example.com"]
    assert "50.00" in buyer[0].body


def test_a_full_refund_marks_refunded_and_returns_unshipped_stock(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    left = stock(db, listing)

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "refunded"
    assert pp.refunds[0]["amount"] == payment.amount
    assert [r.amount for r in refunds_of(db, payment.id)] == [payment.amount]
    assert stock(db, listing) == left + 1
    db.expire_all()
    assert db.get_one(SalesOrder, order_id).attention is None


def test_a_refund_above_what_is_left_is_refused(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert refund(client, admin_headers, order_id, "100.00").status_code == 200

    too_much = refund(client, admin_headers, order_id, "89.01")
    nothing = refund(client, admin_headers, order_id, "0.00")

    assert too_much.status_code == 422, too_much.text
    assert nothing.status_code == 422, nothing.text
    assert len(pp.refunds) == 1
    assert len(refunds_of(db, payment.id)) == 1
    assert _status(db, order_id) == "paid"


def test_a_refund_after_shipping_returns_no_stock(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)
    assert move(client, admin_headers, order_id, "shipped").status_code == 200
    left = stock(db, listing)

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "refunded"
    assert stock(db, listing) == left


def test_refund_request_ids_differ_per_refund(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)

    assert refund(client, admin_headers, order_id, "10.00").status_code == 200
    assert refund(client, admin_headers, order_id, "20.00").status_code == 200

    assert [c["request_id"] for c in pp.refunds] == [
        f"refund-{payment.id}-0",
        f"refund-{payment.id}-1",
    ]
    assert [c["custom_id"] for c in pp.refunds] == [
        f"refund-{payment.id}-0",
        f"refund-{payment.id}-1",
    ]
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 2


def test_a_stale_version_is_refused_before_paypal_is_asked(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    stale = _version(client, admin_headers, order_id) - 1

    response = refund(client, admin_headers, order_id, "10.00", version=stale)

    assert response.status_code == 409, response.text
    assert pp.refunds == []
    assert refunds_of(db, payment.id) == []


def test_an_order_without_a_capture_cannot_be_refunded(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 409, response.text
    assert pp.refunds == []


def test_a_buyer_cannot_refund(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id, _payment = paid_order(client, db, customer_headers, listing)

    response = client.post(
        f"/api/orders/{order_id}/refund",
        json={"amount": None, "version": 1},
        headers=customer_headers,
    )

    assert response.status_code == 403, response.text
    assert pp.refunds == []


def test_a_pending_refund_is_recorded_and_says_so(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_status = "PENDING"

    response = refund(client, admin_headers, order_id, "10.00")

    assert response.status_code == 200, response.text
    assert [r.amount for r in refunds_of(db, payment.id)] == [Decimal("10.00")]
    assert "Refund pending at PayPal" in history(
        db, order_id, SalesOrderChangeKind.payment
    )


@pytest.mark.parametrize("outcome", ["FAILED", "CANCELLED"])
def test_a_failed_refund_records_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    outcome: str,
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_status = outcome

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 502, response.text
    assert refunds_of(db, payment.id) == []
    assert _status(db, order_id) == "paid"


def test_a_paypal_error_records_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_error = PayPalError("no", status=422, issue="REFUND_AMOUNT_EXCEEDED")

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 502, response.text
    assert response.json()["detail"] == (
        "PayPal did not make the refund; nothing was refunded"
    )
    assert refunds_of(db, payment.id) == []
    assert _status(db, order_id) == "paid"
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 1


@pytest.mark.parametrize(
    ("status", "issue"),
    [
        (422, "PAYPAL_REQUEST_ID_PREVIOUSLY_USED"),
        (409, "PREVIOUS_REQUEST_IN_PROGRESS"),
        (409, None),
        (429, "RATE_LIMIT_REACHED"),
        (401, "AUTHENTICATION_FAILURE"),
    ],
)
def test_an_uncertain_paypal_error_is_not_counted(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    status: int,
    issue: str | None,
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_error = PayPalError("unsure", status=status, issue=issue)

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 502, response.text
    assert response.json()["detail"] == (
        "PayPal did not answer; the refund may have been made. "
        "Reload the order before trying again."
    )
    assert refunds_of(db, payment.id) == []
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 0


def test_a_completed_answer_without_an_amount_records_nothing(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.omit_amount = True

    response = refund(client, admin_headers, order_id, "10.00")

    assert response.status_code == 502, response.text
    assert response.json()["detail"] == (
        "PayPal did not answer; the refund may have been made. "
        "Reload the order before trying again."
    )
    assert refunds_of(db, payment.id) == []
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 0
    assert _status(db, order_id) == "paid"


def test_the_attempt_counter_moves_past_the_index_sent_only(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    """Two consoles both sent index 0 and both were answered with one refund.

    The second records nothing and must not move the counter a second time;
    an answer for an older index never winds it back.
    """
    order_id, payment = paid_order(client, db, customer_headers, listing)

    def answered(refund_id: str, attempt: int) -> bool:
        return paypal_events.record_refund(
            db,
            order_id=order_id,
            payment_id=payment.id,
            refund_id=refund_id,
            amount=Decimal("10.00"),
            source=PaymentRefundSource.console,
            by=None,
            pending=False,
            asked=Decimal("10.00"),
            attempt=attempt,
        )

    def attempts() -> int:
        db.expire_all()
        return db.get_one(Payment, payment.id).refund_attempts

    assert answered("RF-A", 0) is True
    assert attempts() == 1
    assert answered("RF-A", 0) is False
    assert attempts() == 1
    paypal_events.count_refund_attempt(db, order_id, payment.id, 0)
    assert attempts() == 1
    assert answered("RF-B", 3) is True
    assert attempts() == 4
    assert [r.paypal_refund_id for r in refunds_of(db, payment.id)] == [
        "RF-A",
        "RF-B",
    ]


def test_an_answer_already_recorded_says_nothing_new_was_refunded(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    """The lost answer's refund reached us by webhook before the retry."""
    order_id, payment = paid_order(client, db, customer_headers, listing)
    assert payment.capture_id is not None
    pp.refund_error = PayPalError("timeout", status=0)
    pp.made_before_error = True
    assert refund(client, admin_headers, order_id, "40.00").status_code == 502
    pp.refund_error = None
    lost = pp.refunds[0]
    paypal_events.receive(
        db,
        refund_event(
            lost["id"], lost["amount"], payment.capture_id, custom_id=lost["custom_id"]
        ),
    )

    retry = refund(client, admin_headers, order_id, "40.00")

    assert retry.status_code == 200, retry.text
    assert retry.json()["refund_note"] == (
        "Already recorded from PayPal's notification: 40.00; nothing new was refunded."
    )
    assert [r.amount for r in refunds_of(db, payment.id)] == [Decimal("40.00")]
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 1


@pytest.mark.parametrize("status", [0, 500, 503])
def test_no_answer_says_the_refund_may_have_been_made(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
    status: int,
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_error = PayPalError("lost", status=status)

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 502, response.text
    assert response.json()["detail"] == (
        "PayPal did not answer; the refund may have been made. "
        "Reload the order before trying again."
    )
    assert refunds_of(db, payment.id) == []
    db.expire_all()
    assert db.get_one(Payment, payment.id).refund_attempts == 0


def test_a_retry_after_no_answer_records_paypals_amount_once(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    """PayPal made the first refund but its answer was lost; the retry differs."""
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_error = PayPalError("timeout", status=0)
    pp.made_before_error = True
    assert refund(client, admin_headers, order_id, "50.00").status_code == 502
    pp.refund_error = None

    retry = refund(client, admin_headers, order_id, "70.00")

    assert retry.status_code == 200, retry.text
    body = retry.json()
    assert body["refunded_amount"] == "50.00"
    assert body["asked_amount"] == "70.00"
    assert body["refund_note"] == "PayPal refunded 50.00 (70.00 was asked)"
    assert [c["request_id"] for c in pp.refunds] == [f"refund-{payment.id}-0"] * 2
    assert [(r.paypal_refund_id, r.amount) for r in refunds_of(db, payment.id)] == [
        ("RF-1", Decimal("50.00"))
    ]
    assert history(db, order_id, SalesOrderChangeKind.refund) == ["50.00"]
    assert "PayPal refunded 50.00 (70.00 was asked)" in history(
        db, order_id, SalesOrderChangeKind.payment
    )
    assert _status(db, order_id) == "paid"
    # The next refund is a new one.
    assert refund(client, admin_headers, order_id, "1.00").status_code == 200
    assert pp.refunds[-1]["request_id"] == f"refund-{payment.id}-1"


def test_a_refused_refund_moves_the_request_id_on(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = paid_order(client, db, customer_headers, listing)
    pp.refund_status = "FAILED"
    assert refund(client, admin_headers, order_id, "10.00").status_code == 502
    pp.refund_status = "COMPLETED"

    again = refund(client, admin_headers, order_id, "10.00")

    assert again.status_code == 200, again.text
    assert [c["request_id"] for c in pp.refunds] == [
        f"refund-{payment.id}-0",
        f"refund-{payment.id}-1",
    ]
    assert [r.paypal_refund_id for r in refunds_of(db, payment.id)] == ["RF-2"]


def late_captured_order(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    headers: dict[str, str],
    listing: Listing,
    admin: User,
) -> tuple[int, Payment]:
    """An order canceled while PayPal took the money: captured and flagged."""
    order_id = _start(client, headers, listing)

    def cancel() -> None:
        change_status(db, order_id, "canceled", admin)
        db.commit()

    pp.during_capture = cancel
    assert _capture(client, headers, order_id).status_code == 409
    pp.during_capture = None
    db.expire_all()
    payment = db.scalars(
        select(Payment).where(Payment.sales_order_id == order_id)
    ).one()
    assert db.get_one(SalesOrder, order_id).attention == LATE_CAPTURE_ATTENTION
    return order_id, payment


def test_refunding_a_late_capture_keeps_it_canceled_and_clears_the_flag(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    admin_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    order_id, payment = late_captured_order(
        client, db, pp, customer_headers, listing, admin_user
    )
    left = stock(db, listing)

    part = refund(client, admin_headers, order_id, "10.00")

    assert part.status_code == 200, part.text
    assert part.json()["status"] == "canceled"
    assert part.json()["attention"] == LATE_CAPTURE_ATTENTION

    rest = refund(client, admin_headers, order_id)

    assert rest.status_code == 200, rest.text
    assert rest.json()["status"] == "canceled"
    assert rest.json()["attention"] is None
    assert rest.json()["refund_note"] is None
    assert sum(r.amount for r in refunds_of(db, payment.id)) == payment.amount
    assert history(db, order_id, SalesOrderChangeKind.refund) == [
        "10.00",
        f"{payment.amount - Decimal('10.00'):.2f}",
    ]
    assert stock(db, listing) == left


def refund_event(
    refund_id: str,
    amount: Decimal,
    capture_id: str,
    *,
    custom_id: str | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """A `PAYMENT.CAPTURE.REFUNDED` event as PayPal sends it."""
    resource: dict[str, Any] = {
        "id": refund_id,
        "status": "COMPLETED",
        "amount": {"currency_code": "USD", "value": f"{amount:.2f}"},
        "links": [
            {
                "href": f"https://api.paypal.com/v2/payments/refunds/{refund_id}",
                "rel": "self",
            },
            {
                "href": f"https://api.paypal.com/v2/payments/captures/{capture_id}",
                "rel": "up",
            },
        ],
    }
    if custom_id is not None:
        resource["custom_id"] = custom_id
    return {
        "id": event_id or f"WH-{refund_id}",
        "event_type": "PAYMENT.CAPTURE.REFUNDED",
        "resource": resource,
    }


def test_our_own_refund_reported_before_paypal_answers_is_recorded_once(
    client: TestClient,
    db: Session,
    pp: RefundPayPal,
    listing: Listing,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    """The webhook for a console refund lands before the console records it."""
    order_id, payment = paid_order(client, db, customer_headers, listing)
    left = stock(db, listing)
    capture_id = payment.capture_id
    assert capture_id is not None

    def webhook_first(call: dict[str, Any]) -> None:
        event = refund_event(
            call["id"], call["amount"], capture_id, custom_id=call["custom_id"]
        )
        paypal_events.receive(db, event)

    pp.during_refund = webhook_first

    response = refund(client, admin_headers, order_id)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "refunded"
    # Recorded once, by the webhook: the console's answer adds nothing.
    assert response.json()["refund_note"] == (
        f"Already recorded from PayPal's notification: {payment.amount:.2f}; "
        "nothing new was refunded."
    )
    rows = refunds_of(db, payment.id)
    assert [(r.paypal_refund_id, r.source) for r in rows] == [
        ("RF-1", PaymentRefundSource.console)
    ]
    assert stock(db, listing) == left + 1
    assert db.get_one(SalesOrder, order_id).attention is None
