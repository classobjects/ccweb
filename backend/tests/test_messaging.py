# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The messaging rules: who may write, limits, read markers and notices."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from app import messaging
from app.config import settings
from app.messaging import MessageRefused
from app.models import (
    Conversation,
    Customer,
    InventoryItem,
    Listing,
    ListingStatus,
    Message,
    OutboundMail,
    SalesLot,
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
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.builders import code_id
from tests.conftest import build_listing

OWNER_EMAIL = "owner@example.com"
MARKER = "UNIQUE-MARKER-7f3a9c"
THESE_ADDRESSES = [OWNER_EMAIL, "buyer@example.com", "other@example.com"]


def _buyer(
    db: Session, email: str = "buyer@example.com", *, verified: bool = True
) -> tuple[User, Customer]:
    """A store login and its customer, flushed."""
    user = User(
        email=email,
        full_name="Pat Buyer",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
        email_verified_at=utcnow() if verified else None,
    )
    db.add(user)
    db.flush()
    return user, customer_for_user(db, user)


def _owner(db: Session) -> User:
    """The shop owner's console login, flushed."""
    user = User(
        email="console@example.com",
        full_name="Owner",
        hashed_password=hash_password("x" * 12),
        role=UserRole.manager,
    )
    db.add(user)
    db.flush()
    return user


def _buyer_sends(
    db: Session, user: User, customer: Customer, body: str = "hello", **subject: int
) -> Message:
    """One buyer message through `send`."""
    conversation = messaging.conversation_for(db, customer)
    return messaging.send(
        db, conversation, sender=user, from_owner=False, body=body, **subject
    )


def _mails(db: Session) -> list[OutboundMail]:
    """The mail queued for this module's own addresses, oldest first."""
    db.flush()
    return list(
        db.scalars(
            select(OutboundMail)
            .where(OutboundMail.to_address.in_(THESE_ADDRESSES))
            .order_by(OutboundMail.id)
        ).all()
    )


def _refusal(call: object) -> MessageRefused:
    """The `MessageRefused` that `call()` raises."""
    assert callable(call)
    with pytest.raises(MessageRefused) as caught:
        call()
    return caught.value


def test_a_buyer_message_is_stored_and_marks_the_sender_read(db: Session) -> None:
    user, customer = _buyer(db)
    conversation = messaging.conversation_for(db, customer)

    message = messaging.send(
        db, conversation, sender=user, from_owner=False, body="  Hello there \n"
    )

    assert message.id is not None
    assert message.body == "Hello there"
    assert message.from_owner is False
    assert message.sent_by_id == user.id
    assert conversation.last_message_at == message.created_at
    assert conversation.buyer_read_to == message.id
    assert conversation.owner_read_to is None
    assert messaging.unread_for(conversation, owner=True) == 1
    assert messaging.unread_for(conversation, owner=False) == 0
    assert messaging.conversation_for(db, customer) is conversation


def test_an_unverified_buyer_cannot_send(db: Session) -> None:
    user, customer = _buyer(db, verified=False)

    refused = _refusal(lambda: _buyer_sends(db, user, customer))

    assert (refused.status, refused.detail) == (
        403,
        "Confirm your email address before sending messages",
    )
    assert db.scalar(select(Message.id)) is None


def test_a_blocked_buyer_cannot_send_but_the_owner_can(db: Session) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    customer.blocked_at = utcnow()
    db.flush()

    refused = _refusal(lambda: _buyer_sends(db, user, customer))
    conversation = messaging.conversation_for(db, customer)
    reply = messaging.send(
        db, conversation, sender=owner, from_owner=True, body="Still here"
    )

    assert (refused.status, refused.detail) == (
        403,
        "Messages to the seller are turned off for this account",
    )
    assert reply.from_owner is True
    assert conversation.owner_read_to == reply.id


def test_the_daily_limit(db: Session) -> None:
    user, customer = _buyer(db)
    conversation = messaging.conversation_for(db, customer)
    old = Message(
        conversation_id=conversation.id,
        from_owner=False,
        body="a day ago",
        created_at=utcnow() - timedelta(hours=25),
    )
    db.add(old)
    db.flush()

    for number in range(20):
        _buyer_sends(db, user, customer, f"message {number}")
    refused = _refusal(lambda: _buyer_sends(db, user, customer, "one too many"))

    assert (refused.status, refused.detail) == (
        429,
        "You can send at most 20 messages a day",
    )
    assert (
        db.scalars(select(Message.body).where(Message.body == "one too many")).all()
        == []
    )


def test_the_owner_is_not_limited(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "shop_messages_per_day", 1)
    _, customer = _buyer(db)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)

    for _ in range(3):
        messaging.send(db, conversation, sender=owner, from_owner=True, body="hi")


@pytest.fixture
def race_sessions(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Real, committing sessions; removes the rows the race creates."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    with factory() as cleanup:
        customers = select(Customer.id).where(Customer.display_name == "RACE Messenger")
        conversations = select(Conversation.id).where(
            Conversation.customer_id.in_(customers)
        )
        cleanup.query(OutboundMail).filter(
            OutboundMail.to_address.in_([OWNER_EMAIL, "race-messenger@example.com"])
        ).delete(synchronize_session=False)
        cleanup.query(Message).filter(
            Message.conversation_id.in_(conversations)
        ).delete(synchronize_session=False)
        cleanup.query(Conversation).filter(
            Conversation.customer_id.in_(customers)
        ).delete(synchronize_session=False)
        cleanup.query(Customer).filter(
            Customer.display_name == "RACE Messenger"
        ).delete(synchronize_session=False)
        cleanup.query(User).filter(User.email == "race-messenger@example.com").delete(
            synchronize_session=False
        )
        cleanup.commit()


def test_the_daily_limit_holds_for_parallel_sends(
    race_sessions: sessionmaker[Session],
) -> None:
    """A buyer at 19 of 20 sends twice at once: one is stored, one is 429.

    Both wait on the conversation's row lock before counting, so the second
    sees the first's committed message. Without the lock both count 19.
    """
    with race_sessions() as seed:
        user = User(
            email="race-messenger@example.com",
            full_name="RACE Messenger",
            hashed_password=hash_password("x" * 12),
            role=UserRole.customer,
            email_verified_at=utcnow(),
        )
        seed.add(user)
        seed.flush()
        customer = customer_for_user(seed, user)
        customer.display_name = "RACE Messenger"
        conversation = messaging.conversation_for(seed, customer)
        seed.add_all(
            Message(conversation_id=conversation.id, from_owner=False, body=f"m{n}")
            for n in range(19)
        )
        seed.commit()
        user_id, customer_id = user.id, customer.id
    barrier = threading.Barrier(2)

    def attempt(label: str) -> str:
        """Send one message in a session of its own; how it ended."""
        session = race_sessions()
        try:
            buyer = session.get_one(User, user_id)
            conversation = messaging.conversation_for(
                session, session.get_one(Customer, customer_id)
            )
            barrier.wait(timeout=10)
            messaging.send(
                session, conversation, sender=buyer, from_owner=False, body=label
            )
            session.commit()
            return "ok"
        except MessageRefused as refused:
            session.rollback()
            return str(refused.status)
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(attempt, ["first", "second"], timeout=30))

    assert outcomes == ["429", "ok"], outcomes
    with race_sessions() as check:
        stored = check.scalar(
            select(Message.id).where(Message.body.in_(["first", "second"])).limit(1)
        )
        total = len(
            check.scalars(
                select(Message.id).where(
                    Message.conversation_id == conversation_id(check)
                )
            ).all()
        )
    assert stored is not None
    assert total == 20


def conversation_id(session: Session) -> int:
    """The race buyer's conversation id."""
    return (
        session.scalar(
            select(Conversation.id)
            .join(Customer, Customer.id == Conversation.customer_id)
            .where(Customer.display_name == "RACE Messenger")
        )
        or 0
    )


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        ("", "A message cannot be empty"),
        (" \n\t ", "A message cannot be empty"),
        ("x" * 4001, "A message can be at most 4,000 characters"),
        ("a\x00b", "A message cannot contain a NUL character"),
    ],
    ids=["empty", "whitespace", "4001", "nul"],
)
def test_message_text_rules(db: Session, text: str, detail: str) -> None:
    user, customer = _buyer(db)

    refused = _refusal(lambda: _buyer_sends(db, user, customer, text))

    assert (refused.status, refused.detail) == (422, detail)
    assert db.scalar(select(Message.id)) is None


def test_message_text_limits_count_characters_and_trim(db: Session) -> None:
    assert messaging.clean_body("x" * 4000) == "x" * 4000
    assert messaging.clean_body("\U0001f600" * 4000) == "\U0001f600" * 4000
    assert messaging.clean_body("  <b>hi</b>  ") == "<b>hi</b>"
    user, customer = _buyer(db)

    stored = _buyer_sends(db, user, customer, "\U0001f600" * 4000)

    assert len(stored.body) == 4000


def test_the_mail_never_carries_the_message(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)
    user, customer = _buyer(db)
    owner = _owner(db)
    text = f"<script>alert(1)</script> {MARKER}"

    sent = _buyer_sends(db, user, customer, text)
    conversation = messaging.conversation_for(db, customer)
    messaging.mark_read(db, conversation, by_owner=True, through=sent.id)
    messaging.send(db, conversation, sender=owner, from_owner=True, body=text)

    mails = _mails(db)
    assert len(mails) == 2
    assert sent.body == text
    for mail in mails:
        assert MARKER not in mail.subject
        assert MARKER not in mail.body
        assert "<script>" not in mail.body
    to_owner, to_buyer = mails
    assert to_owner.to_address == OWNER_EMAIL
    assert to_owner.subject == "New message from Pat Buyer"
    assert "Pat Buyer" in to_owner.body
    assert f"/management/messages/{conversation.id}" in to_owner.body
    assert to_buyer.to_address == "buyer@example.com"
    assert to_buyer.subject == "New message from the seller"
    assert "/messages" in to_buyer.body


def test_one_notice_per_unread_run(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)
    monkeypatch.setattr(settings, "shop_messages_per_day", 50)
    user, customer = _buyer(db)
    conversation = messaging.conversation_for(db, customer)

    last = None
    for number in range(10):
        last = _buyer_sends(db, user, customer, f"burst {number}")

    assert len(_mails(db)) == 1

    assert last is not None
    messaging.mark_read(db, conversation, by_owner=True, through=last.id)
    _buyer_sends(db, user, customer, "after the owner read")

    assert len(_mails(db)) == 2


def test_one_notice_per_unread_run_to_the_buyer(db: Session) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)

    for text in ("one", "two"):
        last = messaging.send(
            db, conversation, sender=owner, from_owner=True, body=text
        )

    assert len(_mails(db)) == 1

    messaging.mark_read(db, conversation, by_owner=False, through=last.id)
    messaging.send(db, conversation, sender=owner, from_owner=True, body="three")

    assert len(_mails(db)) == 2
    assert user.email_verified


def test_the_daily_count_is_this_buyers_own_buyer_messages(db: Session) -> None:
    user, customer = _buyer(db)
    other_user, other = _buyer(db, "other@example.com")
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)
    other_conversation = messaging.conversation_for(db, other)
    for _ in range(5):
        messaging.send(db, conversation, sender=owner, from_owner=True, body="hi")
    for number in range(20):
        messaging.send(
            db,
            other_conversation,
            sender=other_user,
            from_owner=False,
            body=f"other {number}",
        )

    for number in range(20):
        _buyer_sends(db, user, customer, f"mine {number}")
    refused = _refusal(lambda: _buyer_sends(db, user, customer, "21st"))

    assert refused.status == 429


def test_a_login_that_is_not_a_store_login_has_no_conversation(db: Session) -> None:
    manager = _owner(db)
    customer = customer_for_user(db, manager)

    refused = _refusal(lambda: messaging.conversation_for(db, customer))

    assert (refused.status, refused.detail) == (
        409,
        "This customer has no store account",
    )


def test_a_line_break_in_a_name_stays_out_of_the_mail_subject(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)
    user, customer = _buyer(db)
    customer.display_name = "Pat\r\nBcc: x@example.com\nBuyer"

    _buyer_sends(db, user, customer)

    (mail,) = _mails(db)
    assert mail.subject == "New message from Pat  Bcc: x@example.com Buyer"
    assert "\r" not in mail.subject
    assert "\n" not in mail.subject


def test_no_owner_mail_without_shop_owner_email(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "shop_owner_email", None)
    user, customer = _buyer(db)

    _buyer_sends(db, user, customer)

    assert _mails(db) == []


def test_no_buyer_mail_to_an_unverified_address(db: Session) -> None:
    user, customer = _buyer(db, verified=False)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)

    messaging.send(db, conversation, sender=owner, from_owner=True, body="Welcome")

    assert _mails(db) == []
    assert user.email_verified is False


def test_mark_read_never_moves_backwards(db: Session) -> None:
    user, customer = _buyer(db)
    conversation = messaging.conversation_for(db, customer)
    ids = [_buyer_sends(db, user, customer, f"m{n}").id for n in range(3)]

    messaging.mark_read(db, conversation, by_owner=True, through=ids[1])
    messaging.mark_read(db, conversation, by_owner=True, through=ids[0])
    assert conversation.owner_read_to == ids[1]

    messaging.mark_read(db, conversation, by_owner=True, through=ids[2] + 1000)
    assert conversation.owner_read_to == ids[2]
    assert messaging.unread_for(conversation, owner=True) == 0
    assert conversation.buyer_read_to == ids[2]


def test_mark_read_on_an_empty_conversation_does_nothing(db: Session) -> None:
    _, customer = _buyer(db)
    conversation = messaging.conversation_for(db, customer)

    messaging.mark_read(db, conversation, by_owner=False, through=99)

    assert conversation.buyer_read_to is None


def test_buyer_unread_total(db: Session) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    assert messaging.buyer_unread_total(db, customer) == 0
    conversation = messaging.conversation_for(db, customer)
    for _ in range(2):
        messaging.send(db, conversation, sender=owner, from_owner=True, body="hi")

    assert messaging.buyer_unread_total(db, customer) == 2

    newest = db.scalar(select(Message.id).order_by(Message.id.desc()))
    assert newest is not None
    messaging.mark_read(db, conversation, by_owner=False, through=newest)
    assert messaging.buyer_unread_total(db, customer) == 0
    assert user.id is not None


def test_a_customer_without_a_login_has_no_conversation(db: Session) -> None:
    walk_in = Customer(display_name="Walk-in")
    db.add(walk_in)
    db.flush()

    refused = _refusal(lambda: messaging.conversation_for(db, walk_in))

    assert (refused.status, refused.detail) == (
        409,
        "This customer has no store account",
    )
    assert db.scalar(select(Conversation.id)) is None


def test_public_listing_title_follows_the_catalog() -> None:
    item = InventoryItem(source_title="Morgan dollar")
    lot = SalesLot(title="Silver lot")

    assert messaging.public_listing_title(
        Listing(title="Own title", inventory_item=item)
    ) == ("Own title")
    assert messaging.public_listing_title(Listing(title="", inventory_item=item)) == (
        "Morgan dollar"
    )
    # A lot's own name is the office's working name; the catalog never shows it.
    assert messaging.public_listing_title(Listing(title="", sales_lot=lot)) == ""
    assert messaging.public_listing_title(
        Listing(title="Lot title", sales_lot=lot)
    ) == ("Lot title")


def _order(db: Session, customer: Customer) -> SalesOrder:
    """A pending store order for the customer, flushed."""
    pending = db.execute(
        select(SalesOrderStatus.id).where(SalesOrderStatus.code == "pending")
    ).scalar_one()
    order = SalesOrder(
        customer_id=customer.id,
        sales_venue_id=store_venue_id(db),
        sales_order_status_id=pending,
    )
    db.add(order)
    db.flush()
    return order


def test_a_buyer_names_only_the_stores_listings_and_their_own_orders(
    db: Session,
) -> None:
    user, customer = _buyer(db)
    _, other = _buyer(db, "other@example.com")
    owner = _owner(db)
    kind = code_id(db, SalesVenueKind, "marketplace")
    elsewhere = SalesVenue(
        code="msg-elsewhere", name="Elsewhere", sales_venue_kind_id=kind
    )
    db.add(elsewhere)
    db.flush()
    ours = build_listing(db)
    theirs = build_listing(db, sales_venue_id=elsewhere.id)
    mine_order = _order(db, customer)
    other_order = _order(db, other)

    on_listing = _buyer_sends(db, user, customer, "about it", listing_id=ours.id)
    on_order = _buyer_sends(
        db, user, customer, "about mine", sales_order_id=mine_order.id
    )
    assert on_listing.listing_id == ours.id
    assert on_order.sales_order_id == mine_order.id
    for subject in (
        {"listing_id": theirs.id},
        {"listing_id": 0},
        {"sales_order_id": other_order.id},
        {"sales_order_id": 0},
    ):
        refused = _refusal(
            lambda s=subject: _buyer_sends(db, user, customer, "no", **s)
        )
        assert (refused.status, refused.detail) == (404, "Not found")
    both = _refusal(
        lambda: _buyer_sends(
            db, user, customer, "no", listing_id=ours.id, sales_order_id=mine_order.id
        )
    )
    assert (both.status, both.detail) == (
        422,
        "A message is about one listing, order or offer, not more",
    )

    conversation = messaging.conversation_for(db, customer)
    any_listing = messaging.send(
        db, conversation, sender=owner, from_owner=True, body="x", listing_id=theirs.id
    )
    assert any_listing.listing_id == theirs.id
    foreign = _refusal(
        lambda: messaging.send(
            db,
            conversation,
            sender=owner,
            from_owner=True,
            body="x",
            sales_order_id=other_order.id,
        )
    )
    assert (foreign.status, foreign.detail) == (404, "Not found")
    assert db.scalar(select(Message.id).where(Message.body == "no")) is None


@pytest.mark.parametrize("status", [ListingStatus.ended, ListingStatus.paused])
def test_a_buyer_cannot_name_a_listing_no_longer_on_sale(
    db: Session, status: ListingStatus
) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    off_sale = build_listing(db)
    off_sale.status = status
    db.flush()

    refused = _refusal(
        lambda: _buyer_sends(db, user, customer, "why", listing_id=off_sale.id)
    )

    assert (refused.status, refused.detail) == (404, "Not found")
    assert db.scalar(select(Message.id).where(Message.body == "why")) is None
    # The owner's rule is unchanged: any listing may be named.
    conversation = messaging.conversation_for(db, customer)
    named = messaging.send(
        db,
        conversation,
        sender=owner,
        from_owner=True,
        body="about it",
        listing_id=off_sale.id,
    )
    assert named.listing_id == off_sale.id


def test_a_reply_does_not_mark_the_other_sides_message_read_for_the_sender(
    db: Session,
) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)
    asked = _buyer_sends(db, user, customer, "question")

    messaging.send(db, conversation, sender=owner, from_owner=True, body="answer")

    # The owner never read the question: it stays unread for them.
    assert conversation.owner_read_to is None
    assert messaging.unread_for(conversation, owner=True) == 1
    assert conversation.buyer_read_to == asked.id


def test_a_buyer_reply_leaves_the_owners_unread_message_unread(db: Session) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)
    messaging.send(db, conversation, sender=owner, from_owner=True, body="news")

    _buyer_sends(db, user, customer, "reply")

    assert conversation.buyer_read_to is None
    assert messaging.unread_for(conversation, owner=False) == 1


def test_a_send_moves_the_marker_when_nothing_was_unread(db: Session) -> None:
    user, customer = _buyer(db)
    owner = _owner(db)
    conversation = messaging.conversation_for(db, customer)
    question = _buyer_sends(db, user, customer, "question")
    messaging.mark_read(db, conversation, by_owner=True, through=question.id)

    answer = messaging.send(
        db, conversation, sender=owner, from_owner=True, body="answer"
    )

    assert conversation.owner_read_to == answer.id
    assert messaging.unread_for(conversation, owner=True) == 0


def test_cannot_send_reason_names_the_first_thing_in_the_way(db: Session) -> None:
    user, customer = _buyer(db)
    assert messaging.cannot_send_reason(user, customer) is None
    assert messaging.cannot_send_reason(user, None) is None

    customer.blocked_at = utcnow()
    assert messaging.cannot_send_reason(user, customer) == "blocked"

    user.email_verified_at = None
    assert messaging.cannot_send_reason(user, customer) == "email_unverified"
    assert messaging.cannot_send_reason(user, None) == "email_unverified"


def test_existing_conversation_never_creates_one(db: Session) -> None:
    _, customer = _buyer(db)

    assert messaging.existing_conversation(db, customer.id) is None
    assert db.scalar(select(Conversation.id)) is None
    made = messaging.conversation_for(db, customer)
    assert messaging.existing_conversation(db, customer.id) is made
