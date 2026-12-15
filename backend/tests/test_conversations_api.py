# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The owner's API, `/api/conversations`, and blocking a buyer."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app import messaging
from app.models import (
    BuyerOffer,
    Conversation,
    Customer,
    Message,
    OutboundMail,
    SalesOrder,
    SalesOrderStatus,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.routers.messages import PAGE_SIZE
from app.sales_venues import store_venue_id
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from tests.conftest import build_listing

URL = "/api/conversations"
BUYER_MAIL = "customer@example.com"
TEXT = "SECRET-BODY-TEXT-91b"


def _buyer(db: Session, n: int) -> tuple[User, Customer]:
    """A verified store login and its customer, committed."""
    user = User(
        email=f"conv-buyer-{n}@example.com",
        full_name=f"Buyer {n}",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
        email_verified_at=utcnow(),
    )
    db.add(user)
    db.flush()
    customer = Customer(user_id=user.id, display_name=f"Buyer {n}", email=user.email)
    db.add(customer)
    db.commit()
    return user, customer


def _say(
    db: Session,
    customer: Customer,
    body: str,
    *,
    owner: bool = False,
    minutes_ago: int = 0,
) -> Message:
    """One message stored directly, stamped `minutes_ago`, committed."""
    conversation = messaging.conversation_for(db, customer)
    message = Message(
        conversation_id=conversation.id,
        from_owner=owner,
        body=body,
        created_at=utcnow() - timedelta(minutes=minutes_ago),
    )
    db.add(message)
    db.flush()
    conversation.last_message_at = message.created_at
    db.commit()
    return message


def _order(db: Session, customer: Customer) -> SalesOrder:
    """A pending store order for the customer, committed."""
    pending = db.execute(
        select(SalesOrderStatus.id).where(SalesOrderStatus.code == "pending")
    ).scalar_one()
    order = SalesOrder(
        customer_id=customer.id,
        sales_venue_id=store_venue_id(db),
        sales_order_status_id=pending,
    )
    db.add(order)
    db.commit()
    return order


def _count(db: Session) -> tuple[int, int]:
    """How many conversations and messages exist."""
    return (
        db.scalar(select(func.count()).select_from(Conversation)) or 0,
        db.scalar(select(func.count()).select_from(Message)) or 0,
    )


def test_unread_conversations_come_first(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, read_new = _buyer(db, 1)
    _, unread_old = _buyer(db, 2)
    _, unread_new = _buyer(db, 3)
    _, empty = _buyer(db, 4)
    answered = _say(db, read_new, "recent but answered", minutes_ago=1)
    _say(db, read_new, "the reply", owner=True, minutes_ago=0)
    messaging.conversation_for(db, read_new).owner_read_to = answered.id
    db.commit()
    _say(db, unread_old, "x" * 300, minutes_ago=50)
    _say(db, unread_new, "line one\nline two", minutes_ago=10)
    _say(db, unread_new, "second", minutes_ago=5)
    messaging.conversation_for(db, empty)
    db.commit()

    rows = client.get(URL, headers=admin_headers).json()

    assert [r["customer_name"] for r in rows] == [
        "Buyer 3",
        "Buyer 2",
        "Buyer 1",
        "Buyer 4",
    ]
    by_name = {r["customer_name"]: r for r in rows}
    assert by_name["Buyer 3"]["unread"] == 2
    assert by_name["Buyer 3"]["preview"] == "second"
    assert by_name["Buyer 2"]["unread"] == 1
    assert by_name["Buyer 2"]["preview"] == "x" * 120
    assert by_name["Buyer 1"]["unread"] == 0
    assert by_name["Buyer 1"]["preview"] == "the reply"
    assert by_name["Buyer 4"]["unread"] == 0
    assert by_name["Buyer 4"]["preview"] == ""
    assert by_name["Buyer 4"]["last_message_at"] is None
    assert by_name["Buyer 3"]["customer_email"] == "conv-buyer-3@example.com"
    assert by_name["Buyer 3"]["blocked"] is False
    assert set(by_name["Buyer 3"]) == {
        "id",
        "customer_id",
        "customer_name",
        "customer_email",
        "last_message_at",
        "preview",
        "unread",
        "blocked",
    }


def test_the_list_makes_the_same_queries_however_many_conversations(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    statements: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        statements.append(statement)

    def listing_cost() -> int:
        statements.clear()
        event.listen(db.get_bind(), "before_cursor_execute", record)
        try:
            assert client.get(URL, headers=admin_headers).status_code == 200
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)
        return len(statements)

    for n in range(2):
        _say(db, _buyer(db, n)[1], "hi")
    few = listing_cost()
    for n in range(2, 12):
        _say(db, _buyer(db, n)[1], "hi")

    assert listing_cost() == few
    assert few > 0


def test_the_owner_pages_back_with_before(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, customer = _buyer(db, 1)
    conversation = messaging.conversation_for(db, customer)
    db.add_all(
        Message(conversation_id=conversation.id, from_owner=False, body=f"m{n}")
        for n in range(PAGE_SIZE + 5)
    )
    db.commit()

    newest = client.get(f"{URL}/{conversation.id}", headers=admin_headers).json()
    assert newest["older"] is True
    assert len(newest["messages"]) == PAGE_SIZE
    first_id = newest["messages"][0]["id"]
    earlier = client.get(
        f"{URL}/{conversation.id}?before={first_id}", headers=admin_headers
    ).json()

    assert earlier["older"] is False
    assert [m["body"] for m in earlier["messages"]] == [f"m{n}" for n in range(5)]
    assert all(m["id"] < first_id for m in earlier["messages"])


def test_blocking_leaves_the_customers_name_and_email(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, customer = _buyer(db, 1)
    name, email = customer.display_name, customer.email

    response = client.put(
        f"/api/customers/{customer.id}/blocked",
        json={"blocked": True},
        headers=admin_headers,
    )

    assert response.status_code == 204
    db.refresh(customer)
    assert customer.blocked_at is not None
    assert (customer.display_name, customer.email) == (name, email)


def test_owner_reply_mails_the_buyer(
    client: TestClient,
    db: Session,
    customer_user: User,
    admin_headers: dict[str, str],
) -> None:
    customer = db.scalars(
        select(Customer).where(Customer.user_id == customer_user.id)
    ).one()
    conversation = messaging.conversation_for(db, customer)
    db.commit()

    sent = client.post(
        f"{URL}/{conversation.id}/messages", json={"body": TEXT}, headers=admin_headers
    )

    assert sent.status_code == 201
    assert sent.json()["from_owner"] is True
    assert sent.json()["body"] == TEXT
    mails = list(
        db.scalars(
            select(OutboundMail).where(OutboundMail.to_address == BUYER_MAIL)
        ).all()
    )
    assert len(mails) == 1
    assert TEXT not in mails[0].body
    assert TEXT not in mails[0].subject
    detail = client.get(f"{URL}/{conversation.id}", headers=admin_headers).json()
    assert [m["body"] for m in detail["messages"]] == [TEXT]
    assert detail["older"] is False
    assert detail["unread"] == 0


def test_owner_can_name_only_that_customers_orders(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, mine = _buyer(db, 1)
    _, other = _buyer(db, 2)
    conversation = messaging.conversation_for(db, mine)
    db.commit()
    own_order = _order(db, mine)
    foreign_order = _order(db, other)
    listing = build_listing(db, title="Any listing", description="")
    url = f"{URL}/{conversation.id}/messages"

    ok_order = client.post(
        url,
        json={"body": "about it", "sales_order_id": own_order.id},
        headers=admin_headers,
    )
    ok_listing = client.post(
        url,
        json={"body": "about that", "listing_id": listing.id},
        headers=admin_headers,
    )
    before = _count(db)
    refused = [
        client.post(url, json={"body": "no", **subject}, headers=admin_headers)
        for subject in (
            {"sales_order_id": foreign_order.id},
            {"sales_order_id": 0},
            {"listing_id": 0},
        )
    ]

    assert ok_order.status_code == 201
    assert ok_order.json()["sales_order_id"] == own_order.id
    assert ok_listing.status_code == 201
    assert ok_listing.json()["listing_title"] == "Any listing"
    for response in refused:
        assert response.status_code == 404
        assert response.json() == {"detail": "Not found"}
    assert _count(db) == before


def test_read_marks_the_owners_side_only(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, customer = _buyer(db, 1)
    first = _say(db, customer, "one")
    last = _say(db, customer, "two")
    conversation = messaging.conversation_for(db, customer)

    def summary() -> dict[str, Any]:
        row: dict[str, Any] = client.get(URL, headers=admin_headers).json()[0]
        return row

    assert summary()["unread"] == 2
    buyer_marker = conversation.buyer_read_to
    read = client.post(
        f"{URL}/{conversation.id}/read",
        json={"through": first.id},
        headers=admin_headers,
    )
    assert read.status_code == 204
    assert summary()["unread"] == 1
    client.post(
        f"{URL}/{conversation.id}/read",
        json={"through": last.id},
        headers=admin_headers,
    )
    assert summary()["unread"] == 0
    db.refresh(conversation)
    assert conversation.buyer_read_to == buyer_marker
    assert (
        client.post(
            f"{URL}/999999/read", json={"through": 1}, headers=admin_headers
        ).status_code
        == 404
    )


def test_open_a_conversation_from_the_customer(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, customer = _buyer(db, 1)

    first = client.post(
        f"/api/customers/{customer.id}/conversation", headers=admin_headers
    )
    again = client.post(
        f"/api/customers/{customer.id}/conversation", headers=admin_headers
    )

    assert first.status_code == 200
    assert set(first.json()) == {"id"}
    assert again.json() == first.json()
    assert _count(db) == (1, 0)
    missing = client.post("/api/customers/999999/conversation", headers=admin_headers)
    assert missing.status_code == 404


def test_no_conversation_for_a_customer_without_a_login(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    walk_in = Customer(display_name="Walk-in", email="walkin@example.com")
    db.add(walk_in)
    db.commit()

    response = client.post(
        f"/api/customers/{walk_in.id}/conversation", headers=admin_headers
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "This customer has no store account"}
    assert _count(db) == (0, 0)


def test_block_and_unblock(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    customer = db.scalars(
        select(Customer).where(Customer.user_id == customer_user.id)
    ).one()
    blocked_url = f"/api/customers/{customer.id}/blocked"

    off = client.put(blocked_url, json={"blocked": True}, headers=admin_headers)
    refused = client.post(
        "/api/messages", json={"body": "hello"}, headers=customer_headers
    )

    assert off.status_code == 204
    db.refresh(customer)
    assert customer.blocked_at is not None
    assert refused.status_code == 403
    assert refused.json() == {
        "detail": "Messages to the seller are turned off for this account"
    }
    assert _count(db) == (0, 0)
    conversation_id = client.post(
        f"/api/customers/{customer.id}/conversation", headers=admin_headers
    ).json()["id"]
    summary = client.get(URL, headers=admin_headers).json()[0]
    assert summary["blocked"] is True
    # The owner may still write to a blocked buyer.
    assert (
        client.post(
            f"{URL}/{conversation_id}/messages",
            json={"body": "still here"},
            headers=admin_headers,
        ).status_code
        == 201
    )

    on = client.put(blocked_url, json={"blocked": False}, headers=admin_headers)
    allowed = client.post(
        "/api/messages", json={"body": "hello"}, headers=customer_headers
    )

    assert on.status_code == 204
    db.refresh(customer)
    assert customer.blocked_at is None
    assert allowed.status_code == 201
    assert (
        client.put(
            "/api/customers/999999/blocked",
            json={"blocked": True},
            headers=admin_headers,
        ).status_code
        == 404
    )


def test_blocking_twice_keeps_the_first_time(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, customer = _buyer(db, 1)
    url = f"/api/customers/{customer.id}/blocked"

    client.put(url, json={"blocked": True}, headers=admin_headers)
    db.refresh(customer)
    first = customer.blocked_at
    client.put(url, json={"blocked": True}, headers=admin_headers)
    db.refresh(customer)

    assert first is not None
    assert customer.blocked_at == first


def test_a_buyer_is_refused_every_console_route(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = db.scalars(
        select(Customer).where(Customer.user_id == customer_user.id)
    ).one()
    conversation = messaging.conversation_for(db, customer)
    db.commit()
    base = f"{URL}/{conversation.id}"
    customers = f"/api/customers/{customer.id}"

    responses = [
        client.get(URL, headers=customer_headers),
        client.get(base, headers=customer_headers),
        client.post(f"{base}/messages", json={"body": "x"}, headers=customer_headers),
        client.post(f"{base}/read", json={"through": 1}, headers=customer_headers),
        client.post(f"{customers}/conversation", headers=customer_headers),
        client.put(
            f"{customers}/blocked", json={"blocked": True}, headers=customer_headers
        ),
    ]

    assert [r.status_code for r in responses] == [403] * 6
    db.refresh(customer)
    assert customer.blocked_at is None
    assert client.get(URL).status_code == 401


def test_owner_can_name_only_that_customers_offers(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, mine = _buyer(db, 1)
    _, other = _buyer(db, 2)
    conversation = messaging.conversation_for(db, mine)
    db.commit()
    offers = []
    for customer in (mine, other):
        listing = build_listing(db, accepts_offers=True)
        offer = BuyerOffer(listing_id=listing.id, customer_id=customer.id)
        db.add(offer)
        db.commit()
        offers.append(offer.id)
    url = f"{URL}/{conversation.id}/messages"

    ok = client.post(
        url,
        json={"body": "about it", "buyer_offer_id": offers[0]},
        headers=admin_headers,
    )
    before = _count(db)
    refused = client.post(
        url, json={"body": "no", "buyer_offer_id": offers[1]}, headers=admin_headers
    )

    assert ok.status_code == 201, ok.text
    assert ok.json()["buyer_offer_id"] == offers[0]
    assert refused.status_code == 404, refused.text
    assert refused.json() == {"detail": "Not found"}
    assert _count(db) == before
