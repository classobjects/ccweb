# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer's API, `/api/messages`: a thin router over `app.messaging`."""

from __future__ import annotations

from app import messaging
from app.models import (
    BuyerOffer,
    Conversation,
    Customer,
    Message,
    SalesOrder,
    SalesOrderStatus,
    SalesVenue,
    SalesVenueKind,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.sales_venues import store_venue_id
from app.security import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.builders import code_id
from tests.conftest import _token_headers, build_listing

URL = "/api/messages"
OWNER_EMAIL = "owner-msg@example.com"


def _customer(db: Session, user: User) -> Customer:
    """The customer behind a login."""
    return customer_for_user(db, user)


def _owner_writes(
    db: Session, customer: Customer, body: str = "From the seller"
) -> int:
    """One owner message, committed; returns its id."""
    conversation = messaging.conversation_for(db, customer)
    owner = db.scalar(select(User).where(User.email == OWNER_EMAIL))
    if owner is None:
        owner = User(
            email=OWNER_EMAIL,
            full_name="Owner",
            hashed_password="x",
            role=UserRole.manager,
        )
        db.add(owner)
        db.flush()
    message = messaging.send(db, conversation, sender=owner, from_owner=True, body=body)
    db.commit()
    return message.id


def _count(db: Session) -> tuple[int, int]:
    """How many conversations and messages exist."""
    return (
        db.scalar(select(func.count()).select_from(Conversation)) or 0,
        db.scalar(select(func.count()).select_from(Message)) or 0,
    )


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


def test_an_empty_thread_creates_nothing(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    before = _count(db)

    response = client.get(URL, headers=customer_headers)

    assert response.status_code == 200
    assert response.json() == {
        "messages": [],
        "older": False,
        "can_send": True,
        "cannot_send_reason": None,
        "unread": 0,
    }
    assert _count(db) == before == (0, 0)
    unread = client.get(f"{URL}/unread", headers=customer_headers)
    assert unread.json() == {"unread": 0}
    assert _count(db) == (0, 0)


def test_send_and_read_back(
    client: TestClient, customer_headers: dict[str, str]
) -> None:
    sent = client.post(
        URL, json={"body": "  Is it still here? "}, headers=customer_headers
    )

    assert sent.status_code == 201
    out = sent.json()
    assert out["body"] == "Is it still here?"
    assert out["from_owner"] is False
    assert out["listing_id"] is None
    assert out["listing_title"] is None
    assert out["sales_order_id"] is None
    thread = client.get(URL, headers=customer_headers).json()
    assert [m["id"] for m in thread["messages"]] == [out["id"]]
    assert thread["unread"] == 0
    assert thread["can_send"] is True


def test_a_message_about_a_listing_carries_its_title(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    listing = build_listing(db, title="A fine cent", description="")

    sent = client.post(
        URL, json={"body": "Hi", "listing_id": listing.id}, headers=customer_headers
    )

    assert sent.status_code == 201
    assert sent.json()["listing_id"] == listing.id
    assert sent.json()["listing_title"] == "A fine cent"


def test_older_messages_page_by_before(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = _customer(db, customer_user)
    conversation = messaging.conversation_for(db, customer)
    db.add_all(
        Message(conversation_id=conversation.id, from_owner=False, body=f"m{n}")
        for n in range(250)
    )
    db.commit()

    newest = client.get(URL, headers=customer_headers).json()
    assert len(newest["messages"]) == 200
    assert newest["older"] is True
    assert newest["messages"][0]["body"] == "m50"
    assert newest["messages"][-1]["body"] == "m249"

    first_id = newest["messages"][0]["id"]
    earlier = client.get(f"{URL}?before={first_id}", headers=customer_headers).json()
    assert [m["body"] for m in earlier["messages"]] == [f"m{n}" for n in range(50)]
    assert earlier["older"] is False


def test_a_buyer_cannot_name_what_is_not_theirs(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    other_user = User(
        email="other-buyer@example.com",
        full_name="Other",
        hashed_password="x",
        role=customer_user.role,
    )
    db.add(other_user)
    db.flush()
    other_order = _order(db, _customer(db, other_user))
    kind = code_id(db, SalesVenueKind, "marketplace")
    elsewhere = SalesVenue(
        code="api-elsewhere", name="Elsewhere", sales_venue_kind_id=kind
    )
    db.add(elsewhere)
    db.flush()
    foreign = build_listing(db, sales_venue_id=elsewhere.id)
    before = _count(db)

    for subject in (
        {"sales_order_id": other_order.id},
        {"listing_id": foreign.id},
        {"listing_id": 0},
        {"sales_order_id": 0},
    ):
        response = client.post(
            URL, json={"body": "hello", **subject}, headers=customer_headers
        )
        assert response.status_code == 404, subject
        assert response.json() == {"detail": "Not found"}

    assert _count(db) == before == (0, 0)


def test_a_manager_is_refused(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert client.get(URL, headers=admin_headers).status_code == 403
    assert (
        client.post(URL, json={"body": "x"}, headers=admin_headers).status_code == 403
    )
    assert client.get(f"{URL}/unread", headers=admin_headers).status_code == 403
    assert (
        client.post(
            f"{URL}/read", json={"through": 1}, headers=admin_headers
        ).status_code
        == 403
    )


def test_signed_out_is_401(client: TestClient) -> None:
    assert client.get(URL).status_code == 401
    assert client.post(URL, json={"body": "x"}).status_code == 401
    assert client.get(f"{URL}/unread").status_code == 401
    assert client.post(f"{URL}/read", json={"through": 1}).status_code == 401


def test_unread_counts_only_the_sellers_messages(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = _customer(db, customer_user)
    mine = client.post(URL, json={"body": "mine"}, headers=customer_headers)
    assert mine.status_code == 201
    first = _owner_writes(db, customer, "one")
    second = _owner_writes(db, customer, "two")

    assert client.get(f"{URL}/unread", headers=customer_headers).json() == {"unread": 2}
    # Reading the thread never marks it read.
    thread = client.get(URL, headers=customer_headers).json()
    assert thread["unread"] == 2
    assert [m["from_owner"] for m in thread["messages"]] == [False, True, True]
    assert client.get(f"{URL}/unread", headers=customer_headers).json() == {"unread": 2}

    read = client.post(f"{URL}/read", json={"through": first}, headers=customer_headers)
    assert read.status_code == 204
    assert client.get(f"{URL}/unread", headers=customer_headers).json() == {"unread": 1}
    client.post(f"{URL}/read", json={"through": second}, headers=customer_headers)
    assert client.get(f"{URL}/unread", headers=customer_headers).json() == {"unread": 0}


def test_read_with_no_conversation_is_a_no_op(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    response = client.post(f"{URL}/read", json={"through": 5}, headers=customer_headers)

    assert response.status_code == 204
    assert _count(db) == (0, 0)
    bad = client.post(f"{URL}/read", json={"through": 0}, headers=customer_headers)
    assert bad.status_code == 422


def test_the_thread_carries_no_sender_identity(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    _owner_writes(db, _customer(db, customer_user), "Welcome")
    thanks = client.post(URL, json={"body": "thanks"}, headers=customer_headers)
    assert thanks.status_code == 201

    response = client.get(URL, headers=customer_headers)

    assert OWNER_EMAIL not in response.text
    assert "sent_by" not in response.text
    for message in response.json()["messages"]:
        assert set(message) == {
            "id",
            "from_owner",
            "body",
            "created_at",
            "listing_id",
            "listing_title",
            "sales_order_id",
            "buyer_offer_id",
        }


def test_a_refusal_stores_nothing_and_says_why(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    customer = _customer(db, customer_user)
    customer.blocked_at = utcnow()
    db.commit()

    thread = client.get(URL, headers=customer_headers).json()
    sent = client.post(URL, json={"body": "hi"}, headers=customer_headers)

    assert thread["can_send"] is False
    assert thread["cannot_send_reason"] == "blocked"
    assert sent.status_code == 403
    assert sent.json() == {
        "detail": "Messages to the seller are turned off for this account"
    }
    assert _count(db) == (0, 0)

    customer_user.email_verified_at = None
    db.commit()
    thread = client.get(URL, headers=customer_headers).json()
    assert thread["cannot_send_reason"] == "email_unverified"


def _post_raw(
    client: TestClient, headers: dict[str, str], raw: bytes
) -> tuple[int, str]:
    """POST raw JSON bytes to /api/messages; the status and the answer's text."""
    response = client.post(
        URL, content=raw, headers={**headers, "Content-Type": "application/json"}
    )
    return response.status_code, response.text


def test_a_lone_surrogate_is_refused_not_500(
    client: TestClient, db: Session, customer_headers: dict[str, str]
) -> None:
    for raw in (
        b'{"body": "bad \\ud800 text"}',
        b'{"x": "\\ud800"}',
        b'{"body": "hi", "\\ud800": 1}',
        b'{"body": ["\\ud800"], "listing_id": {"k": "\\udc00"}}',
    ):
        code, text = _post_raw(client, customer_headers, raw)
        assert code == 422, (raw, text)
    assert _count(db) == (0, 0)


def test_an_ordinary_422_keeps_its_shape(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/customers/1/addresses", json={"line1": 5}, headers=admin_headers
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail
    line1 = next(e for e in detail if e["loc"] == ["body", "line1"])
    assert line1 == {
        "type": "string_type",
        "loc": ["body", "line1"],
        "msg": "Input should be a valid string",
        "input": 5,
    }


def test_a_page_is_200_and_older_says_whether_more_lie_before(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    conversation = messaging.conversation_for(db, _customer(db, customer_user))
    db.add_all(
        Message(conversation_id=conversation.id, from_owner=False, body=f"m{n}")
        for n in range(200)
    )
    db.commit()

    exact = client.get(URL, headers=customer_headers).json()
    assert len(exact["messages"]) == 200
    assert exact["older"] is False

    db.add(Message(conversation_id=conversation.id, from_owner=False, body="m200"))
    db.commit()
    more = client.get(URL, headers=customer_headers).json()
    assert len(more["messages"]) == 200
    assert more["older"] is True
    assert more["messages"][0]["body"] == "m1"
    rest = client.get(
        f"{URL}?before={more['messages'][0]['id']}", headers=customer_headers
    ).json()
    assert [m["body"] for m in rest["messages"]] == ["m0"]
    assert rest["older"] is False


def test_reading_never_creates_a_customer(client: TestClient, db: Session) -> None:
    login = User(
        email="nocustomer@example.com",
        full_name="No Customer",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
        email_verified_at=utcnow(),
    )
    db.add(login)
    db.commit()
    headers = _token_headers(client, login.email, "x" * 12)

    thread = client.get(URL, headers=headers)
    unread = client.get(f"{URL}/unread", headers=headers)
    read = client.post(f"{URL}/read", json={"through": 3}, headers=headers)

    assert thread.json()["can_send"] is True
    assert unread.json() == {"unread": 0}
    assert read.status_code == 204
    assert db.scalar(select(func.count()).select_from(Customer)) == 0


def _buyer_offer(db: Session, customer: Customer) -> BuyerOffer:
    """A buyer's offer on a fresh listing, stored directly, committed."""
    listing = build_listing(db, title="Offered coin", accepts_offers=True)
    offer = BuyerOffer(listing_id=listing.id, customer_id=customer.id)
    db.add(offer)
    db.commit()
    return offer


def test_a_buyer_may_name_only_their_own_offer(
    client: TestClient,
    db: Session,
    customer_user: User,
    customer_headers: dict[str, str],
) -> None:
    mine = _buyer_offer(db, _customer(db, customer_user))
    other_user = User(
        email="offer-other@example.com",
        full_name="Other",
        hashed_password="x",
        role=customer_user.role,
    )
    db.add(other_user)
    db.flush()
    theirs = _buyer_offer(db, _customer(db, other_user))

    sent = client.post(
        URL,
        json={"body": "About my offer", "buyer_offer_id": mine.id},
        headers=customer_headers,
    )
    before = _count(db)
    refused = [
        client.post(
            URL, json={"body": "hello", "buyer_offer_id": oid}, headers=customer_headers
        )
        for oid in (theirs.id, 0)
    ]
    both = client.post(
        URL,
        json={"body": "hello", "buyer_offer_id": mine.id, "sales_order_id": 1},
        headers=customer_headers,
    )

    assert sent.status_code == 201, sent.text
    assert sent.json()["buyer_offer_id"] == mine.id
    assert sent.json()["listing_id"] is None
    thread = client.get(URL, headers=customer_headers).json()
    assert thread["messages"][-1]["buyer_offer_id"] == mine.id
    for response in refused:
        assert response.status_code == 404, response.text
        assert response.json() == {"detail": "Not found"}
    assert both.status_code == 422, both.text
    assert both.json() == {
        "detail": "A message is about one listing, order or offer, not more"
    }
    assert _count(db) == before
