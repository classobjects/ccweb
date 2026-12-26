# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A buyer's copy of their data, its deletion, and the sweep that ages it out."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

import pytest
from app import customer_data, messaging, paypal
from app.config import settings
from app.mail import queue_mail
from app.models import (
    Address,
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Conversation,
    Customer,
    Listing,
    Message,
    OutboundMail,
    Payment,
    PaymentDispute,
    PaymentMethodKind,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderStatus,
    SalesVenue,
    SavedPaymentMethod,
    User,
    UserRole,
    utcnow,
)
from app.order_writes import Line, customer_for_user, place_order
from app.paypal import PayPalError
from app.security import hash_password
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tests.conftest import CUSTOMER_PASSWORD
from tests.test_checkout_payments import FakePayPal, _capture, _start

OWNER = "owner@example.com"
EMAIL = "customer@example.com"


class ErasePayPal(FakePayPal):
    """The checkout fake, plus the vault's delete."""

    def __init__(self) -> None:
        """Deletes succeed unless scripted."""
        super().__init__()
        self.deleted: list[str] = []
        self.delete_error: PayPalError | None = None

    def delete_payment_token(self, token_id: str) -> None:
        """Record the token, or fail."""
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(token_id)


@pytest.fixture
def pp(monkeypatch: pytest.MonkeyPatch) -> Iterator[ErasePayPal]:
    """Payments on, the owner's address set, and PayPal faked."""
    fake = ErasePayPal()
    monkeypatch.setattr(settings, "paypal_client_id", "cid")
    monkeypatch.setattr(settings, "shop_owner_email", OWNER)
    monkeypatch.setattr(paypal, "client", lambda: fake)
    yield fake


def _customer(db: Session, user: User) -> Customer:
    """The customer behind the login."""
    return customer_for_user(db, user)


def _set_status(db: Session, order_id: int, code: str) -> None:
    """Put an order in a status directly."""
    status_id = db.scalars(
        select(SalesOrderStatus.id).where(SalesOrderStatus.code == code)
    ).one()
    db.execute(
        update(SalesOrder)
        .where(SalesOrder.id == order_id)
        .values(sales_order_status_id=status_id)
    )
    db.commit()
    db.expire_all()


def _bought(
    client: TestClient, db: Session, headers: dict[str, str], listing: Listing
) -> int:
    """A paid and delivered order."""
    order_id = _start(client, headers, listing)
    assert _capture(client, headers, order_id).status_code == 200
    _set_status(db, order_id, "delivered")
    return order_id


def _belongings(db: Session, user: User, listing: Listing) -> Customer:
    """A message, an open offer and a saved method for the buyer."""
    customer = _customer(db, user)
    conversation = messaging.conversation_for(db, customer)
    db.add(
        Message(
            conversation_id=conversation.id,
            from_owner=False,
            sent_by_id=user.id,
            body="Is this coin toned?",
        )
    )
    address_id = db.scalars(
        select(Address.id).where(Address.customer_id == customer.id)
    ).first()
    assert address_id is not None
    offer = BuyerOffer(
        listing_id=listing.id, customer_id=customer.id, status=BuyerOfferStatus.open
    )
    offer.steps.append(
        BuyerOfferStep(
            from_owner=False,
            amount=Decimal("50.00"),
            subtotal=Decimal("50.00"),
            shipping=Decimal("0.00"),
            tax=Decimal("0.00"),
            total=Decimal("50.00"),
            shipping_address_id=address_id,
            expires_at=utcnow() + timedelta(hours=48),
            made_by_id=user.id,
        )
    )
    db.add(offer)
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id="TOK-SECRET",
            kind=PaymentMethodKind.card,
            display_hint="Visa ending 4242",
            is_default=True,
        )
    )
    db.commit()
    return customer


def _delete(
    client: TestClient, headers: dict[str, str], password: str = CUSTOMER_PASSWORD
) -> Response:
    """POST the buyer's own deletion."""
    return client.post(
        "/api/account/delete", json={"password": password}, headers=headers
    )


# --------------------------------------------------------------------------
# The copy
# --------------------------------------------------------------------------


def test_the_copy_holds_everything_and_no_secret(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    order_id = _bought(client, db, customer_headers, listing)
    _belongings(db, customer_user, listing)

    response = client.get("/api/account/data", headers=customer_headers)
    assert response.status_code == 200, response.text
    assert "attachment" in response.headers["Content-Disposition"]
    data = response.json()

    assert data["account"]["email"] == EMAIL
    assert data["customer"]["phone"] == "+1 860 555 0100"
    assert data["addresses"][0]["line1"] == "1 Main St"
    (order,) = data["orders"]
    assert order["order"] == order_id
    assert order["shipped_to"]["city"] == "Albany"
    assert order["items"][0]["title"]
    assert order["payments"][0]["paid_with"] == "buyer@example.com"
    assert [m["text"] for m in data["messages"]] == ["Is this coin toned?"]
    assert data["offers"][0]["amounts"][0]["amount"] == "50.00"
    assert data["saved_payment_methods"][0]["shown_as"] == "Visa ending 4242"
    assert {m["to"] for m in data["emails_sent_to_you"]} == {EMAIL}

    text = json.dumps(data)
    for secret in (
        "TOK-SECRET",
        "CAP-1",
        "PP-ORDER-1",
        customer_user.hashed_password,
    ):
        assert secret not in text


def test_a_buyer_s_copy_never_shows_another_s(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    other = Customer(display_name="Someone Else", email="else@example.com")
    db.add(other)
    db.flush()
    queue_mail(db, "else@example.com", "Theirs", "Private to them")
    db.commit()
    text = client.get("/api/account/data", headers=customer_headers).text
    assert "Someone Else" not in text
    assert "Private to them" not in text


def test_an_unconfirmed_address_s_mail_is_not_in_the_copy(
    client: TestClient, db: Session
) -> None:
    """Else the link that confirms the address could be read without the mailbox."""
    queue_mail(db, "victim@example.com", "Your receipt", "An earlier purchase")
    db.commit()
    registered = client.post(
        "/api/auth/register",
        json={
            "email": "victim@example.com",
            "password": "longenough",
            "full_name": "Not Them",
        },
    )
    assert registered.status_code == 201, registered.text
    login = client.post(
        "/api/auth/login",
        data={"username": "victim@example.com", "password": "longenough"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    response = client.get("/api/account/data", headers=headers)
    assert response.json()["emails_sent_to_you"] == []
    assert "verify-email" not in response.text


def test_deleting_an_unconfirmed_account_leaves_earlier_mail(
    client: TestClient, db: Session
) -> None:
    earlier = queue_mail(db, "victim@example.com", "Your receipt", "Earlier")
    earlier.created_at = utcnow() - timedelta(days=3)
    user = User(
        email="victim@example.com",
        full_name="Not Them",
        hashed_password=hash_password("longenough"),
        role=UserRole.customer,
        created_at=utcnow() - timedelta(days=1),
    )
    db.add(user)
    queue_mail(db, "victim@example.com", "Confirm", "The link")
    db.commit()
    customer_data.erase(db, user_id=user.id, customer_id=None)
    left = db.scalars(
        select(OutboundMail.subject).where(
            OutboundMail.to_address == "victim@example.com"
        )
    ).all()
    assert left == ["Your receipt"]


# --------------------------------------------------------------------------
# Deletion
# --------------------------------------------------------------------------


def test_deleting_keeps_only_the_sale(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    order_id = _bought(client, db, customer_headers, listing)
    customer = _belongings(db, customer_user, listing)
    customer_id, user_id = customer.id, customer_user.id
    # A second address, which no order names.
    unused = client.put(
        "/api/account/shipping-address",
        json={
            "line1": "9 New Rd",
            "city": "Hartford",
            "state": "CT",
            "postal_code": "06103",
        },
        headers=customer_headers,
    )
    assert unused.status_code == 200, unused.text
    total = db.get_one(SalesOrder, order_id).total_amount

    response = _delete(client, customer_headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"orders_kept": 1, "years": 7}
    assert pp.deleted == ["TOK-SECRET"]

    db.expire_all()
    assert db.get(User, user_id) is None
    kept = db.get_one(Customer, customer_id)
    assert kept.display_name == "Test Customer"
    assert (kept.user_id, kept.email, kept.phone) == (None, None, None)
    assert kept.erased_at is not None
    assert kept.contact_removed_at is None
    assert [a.line1 for a in kept.addresses] == ["1 Main St"]
    order = db.get_one(SalesOrder, order_id)
    assert order.total_amount == total
    assert order.shipping_address_id is not None
    for model in (
        Conversation,
        Message,
        BuyerOffer,
        BuyerOfferStep,
        SavedPaymentMethod,
    ):
        assert db.scalars(select(model)).all() == []
    mails = db.scalars(select(OutboundMail)).all()
    assert {m.to_address for m in mails} == {OWNER}
    notice = mails[-1]
    assert f"customer #{customer_id}" in notice.subject
    assert "Test Customer" not in notice.body
    # No history line or payment of a kept order names the buyer's addresses.
    history = db.scalars(select(SalesOrderChange)).all()
    assert "@" not in " ".join(str(c.to_value) for c in history)
    assert "the customer" in [c.to_value for c in history]
    assert db.scalars(select(Payment)).one().display_hint is None

    # The session ends with the account, and the address may register again.
    gone = client.get("/api/account", headers=customer_headers)
    assert gone.status_code == 401


def test_a_buyer_who_never_bought_leaves_no_row(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer_id = _customer(db, customer_user).id
    db.commit()
    response = _delete(client, customer_headers)
    assert response.json()["orders_kept"] == 0
    db.expire_all()
    assert db.get(Customer, customer_id) is None
    assert db.scalars(select(Address)).all() == []


def test_a_wrong_password_deletes_nothing_and_is_limited(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    for _ in range(5):
        assert _delete(client, customer_headers, "not it").status_code == 403
    assert _delete(client, customer_headers).status_code == 429
    db.expire_all()
    assert db.scalars(select(User).where(User.email == EMAIL)).one()


@pytest.mark.parametrize("code", ["pending", "paid", "packed"])
def test_an_unfinished_order_refuses(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
    code: str,
) -> None:
    order_id = _bought(client, db, customer_headers, listing)
    _belongings(db, customer_user, listing)
    _set_status(db, order_id, code)
    response = _delete(client, customer_headers)
    assert response.status_code == 409
    assert f"#{order_id}" in response.json()["detail"]
    # Refused before PayPal is asked to forget anything.
    assert pp.deleted == []
    assert db.scalars(select(Message)).all() != []


def test_an_open_dispute_refuses_until_it_is_resolved(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    _bought(client, db, customer_headers, listing)
    dispute = PaymentDispute(
        payment_id=db.scalars(select(Payment.id)).one(),
        paypal_dispute_id="PP-D-1",
        status="OPEN",
    )
    db.add(dispute)
    db.commit()
    assert _delete(client, customer_headers).status_code == 409
    dispute.resolved_at = utcnow()
    db.commit()
    assert _delete(client, customer_headers).status_code == 200


def test_paypal_failing_leaves_everything(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    _belongings(db, customer_user, listing)
    pp.delete_error = PayPalError("down", status=500)
    assert _delete(client, customer_headers).status_code == 502
    db.expire_all()
    assert db.scalars(select(SavedPaymentMethod)).one()
    assert db.scalars(select(Message)).one()
    pp.delete_error = None
    assert _delete(client, customer_headers).status_code == 200


def test_a_canceled_order_never_paid_keeps_no_name(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_headers: dict[str, str],
) -> None:
    order_id = _start(client, customer_headers, listing)
    _set_status(db, order_id, "canceled")
    assert _delete(client, customer_headers).json()["orders_kept"] == 0
    db.expire_all()
    order = db.get_one(SalesOrder, order_id)
    assert order.customer.display_name == customer_data.DELETED_NAME
    assert order.shipping_address_id is None
    assert db.scalars(select(Address)).all() == []


def test_a_manager_s_sign_in_is_refused(
    client: TestClient,
    db: Session,
    admin_user: User,
    admin_headers: dict[str, str],
) -> None:
    customer = _customer(db, admin_user)
    db.commit()
    response = client.post(
        f"/api/customers/{customer.id}/delete-data", headers=admin_headers
    )
    assert response.status_code == 409
    assert _delete(client, admin_headers).status_code == 403


# --------------------------------------------------------------------------
# The owner, on a customer's behalf
# --------------------------------------------------------------------------


def test_only_a_manager_reaches_another_s_data(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = _customer(db, customer_user)
    db.commit()
    base = f"/api/customers/{customer.id}"
    assert client.get(f"{base}/data", headers=customer_headers).status_code == 403
    assert client.get(f"{base}/data").status_code == 401
    refused = client.post(f"{base}/delete-data", headers=customer_headers)
    assert refused.status_code == 403


def test_the_owner_deletes_a_customer_with_no_sign_in(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    customer = Customer(display_name="Pat Buyer", email="pat@example.com", notes="VIP")
    db.add(customer)
    queue_mail(db, "Pat@Example.com", "Hello", "Hi")
    db.commit()
    customer_id = customer.id
    data = client.get(f"/api/customers/{customer_id}/data", headers=admin_headers)
    assert data.json()["customer"]["notes"] == "VIP"
    assert data.json()["account"] is None
    assert [m["subject"] for m in data.json()["emails_sent_to_you"]] == ["Hello"]
    done = client.post(
        f"/api/customers/{customer_id}/delete-data", headers=admin_headers
    )
    assert done.status_code == 200, done.text
    db.expire_all()
    assert db.get(Customer, customer_id) is None
    assert db.scalars(select(OutboundMail)).all() == []


def test_a_deleted_customer_is_not_filled_in_again(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    _bought(client, db, customer_headers, listing)
    base = f"/api/customers/{_customer(db, customer_user).id}"
    assert _delete(client, customer_headers).status_code == 200
    edit = client.patch(base, json={"phone": None}, headers=admin_headers)
    assert edit.status_code == 409
    again = client.post(f"{base}/delete-data", headers=admin_headers)
    assert again.status_code == 409
    (listed,) = client.get("/api/customers", headers=admin_headers).json()
    assert listed["erased_at"] is not None


@pytest.mark.parametrize("on_platform", [True, False])
def test_a_platform_buyer_keeps_a_name_only_on_a_shop_sale(
    db: Session,
    ebay_venue: SalesVenue,
    listing: Listing,
    admin_user: User,
    on_platform: bool,
) -> None:
    """The platform keeps its own sales' tax record; only the shop keeps the shop's."""
    named = Customer(
        display_name="coinfan88",
        venue_username="coinfan88",
        sales_venue_id=ebay_venue.id,
    )
    db.add(named)
    db.flush()
    order = place_order(
        db, named, [Line(listing.id, 1, None)], placed_by=admin_user, notes=None
    )
    db.commit()
    if on_platform:
        db.execute(
            update(SalesOrder)
            .where(SalesOrder.id == order.id)
            .values(sales_venue_id=ebay_venue.id)
        )
    _set_status(db, order.id, "delivered")
    kept = customer_data.erase(db, user_id=None, customer_id=named.id)
    assert kept == (0 if on_platform else 1)
    db.refresh(named)
    name = customer_data.DELETED_NAME if on_platform else "coinfan88"
    assert named.display_name == name
    # The next sale there makes a new customer rather than joining this one.
    assert (named.venue_username, named.sales_venue_id) == (None, None)


def test_a_platform_s_undisclosed_buyer_is_refused(
    db: Session, ebay_venue: SalesVenue
) -> None:
    undisclosed = Customer(display_name="Undisclosed", sales_venue_id=ebay_venue.id)
    db.add(undisclosed)
    db.commit()
    with pytest.raises(customer_data.ErasureRefused, match="names no one"):
        customer_data.erase(db, user_id=None, customer_id=undisclosed.id)


def test_a_method_saved_while_the_account_is_deleted_is_not_kept(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    monkeypatch: pytest.MonkeyPatch,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    """PayPal answers after the deletion: the token is removed, not stored."""
    user_id = customer_user.id

    def create(_setup: str, *, request_id: str) -> dict[str, object]:
        """PayPal's answer, with the deletion landing meanwhile."""
        assert request_id
        customer_data.erase(db, user_id=user_id, customer_id=None)
        return {"id": "TOK-LATE", "payment_source": {"paypal": {}}}

    monkeypatch.setattr(pp, "create_payment_token", create, raising=False)
    response = client.post(
        "/api/account/payment-methods",
        json={"setup_token_id": "SETUP"},
        headers=customer_headers,
    )
    assert response.status_code == 401, response.text
    assert pp.deleted == ["TOK-LATE"]
    assert db.scalars(select(SavedPaymentMethod)).all() == []


# --------------------------------------------------------------------------
# The daily sweep
# --------------------------------------------------------------------------


def test_the_name_goes_when_its_orders_are_old_enough(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    order_id = _bought(client, db, customer_headers, listing)
    customer_id = _customer(db, customer_user).id
    db.add(
        SalesOrderChange(
            sales_order_id=order_id,
            change=SalesOrderChangeKind.customer,
            from_value="#99999 Test Customer",
            to_value=f"#{customer_id} A Former Name",
        )
    )
    db.commit()
    assert _delete(client, customer_headers).status_code == 200
    placed = db.get_one(SalesOrder, order_id).placed_at
    total = db.get_one(SalesOrder, order_id).total_amount
    almost = placed.replace(year=placed.year + 7, day=1) - timedelta(days=2)
    assert customer_data.sweep_once(db, now=almost)[0] == 0
    assert db.get_one(Customer, customer_id).display_name == "Test Customer"

    after = almost + timedelta(days=40)
    assert customer_data.sweep_once(db, now=after)[0] == 1
    db.expire_all()
    customer = db.get_one(Customer, customer_id)
    assert customer.display_name == customer_data.DELETED_NAME
    assert customer.contact_removed_at is not None
    assert db.scalars(select(Address)).all() == []
    order = db.get_one(SalesOrder, order_id)
    assert (order.total_amount, order.shipping_address_id) == (total, None)
    assert db.scalars(select(Payment)).one().display_hint is None
    named = db.execute(
        select(SalesOrderChange.from_value, SalesOrderChange.to_value).where(
            SalesOrderChange.change == SalesOrderChangeKind.customer
        )
    ).all()
    # Another customer of the same name is left alone.
    assert [tuple(row) for row in named] == [
        ("#99999 Test Customer", f"#{customer_id} {customer_data.DELETED_NAME}")
    ]
    # Done once.
    assert customer_data.sweep_once(db, now=after)[0] == 0


def test_the_sweep_leaves_a_customer_who_kept_their_account(
    client: TestClient,
    db: Session,
    pp: ErasePayPal,
    listing: Listing,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    _bought(client, db, customer_headers, listing)
    customer_data.sweep_once(db, now=utcnow() + timedelta(days=9000))
    customer = _customer(db, customer_user)
    db.refresh(customer)
    assert customer.display_name == "Test Customer"
    assert customer.addresses != []


def test_the_sweep_drops_old_mail_only(db: Session) -> None:
    now = utcnow()
    for subject, days in (("old", 91), ("recent", 89)):
        queue_mail(db, "x@example.com", subject, "").created_at = now - timedelta(
            days=days
        )
    db.commit()
    assert customer_data.sweep_once(db, now=now) == (0, 1)
    assert db.scalars(select(OutboundMail.subject)).all() == ["recent"]


def test_seven_years_before_a_leap_day() -> None:
    leap = utcnow().replace(year=2028, month=2, day=29)
    assert customer_data._years_before(leap, 7).day == 28
