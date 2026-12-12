# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The message tables: one conversation per buyer, and what the database refuses."""

from __future__ import annotations

import pytest
from app.config import Settings
from app.models import (
    Conversation,
    Customer,
    Message,
    SalesOrder,
    SalesOrderStatus,
)
from app.sales_venues import store_venue_id
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import build_listing


def _customer(db: Session, name: str = "Buyer") -> Customer:
    """A customer row, flushed."""
    customer = Customer(display_name=name)
    db.add(customer)
    db.flush()
    return customer


def _conversation(db: Session) -> Conversation:
    """A conversation for a new customer, flushed."""
    conversation = Conversation(customer_id=_customer(db).id)
    db.add(conversation)
    db.flush()
    return conversation


def _refused(db: Session, row: object, constraint: str) -> None:
    """Assert the database refuses `row` by `constraint`, leaving the session usable."""
    savepoint = db.begin_nested()
    db.add(row)
    with pytest.raises(IntegrityError, match=constraint):
        db.flush()
    savepoint.rollback()


def test_one_conversation_per_customer(db: Session) -> None:
    conversation = _conversation(db)

    _refused(
        db,
        Conversation(customer_id=conversation.customer_id),
        "uq_conversation_customer",
    )


def test_a_conversation_starts_empty_and_a_customer_unblocked(db: Session) -> None:
    conversation = _conversation(db)
    db.refresh(conversation)

    assert conversation.created_at is not None
    assert conversation.last_message_at is None
    assert conversation.buyer_read_to is None
    assert conversation.owner_read_to is None
    assert conversation.messages == []
    assert _customer(db, "Other").blocked_at is None


def test_messages_come_back_in_id_order(db: Session) -> None:
    conversation = _conversation(db)
    for body in ("one", "two", "three"):
        db.add(Message(conversation_id=conversation.id, from_owner=False, body=body))
        db.flush()
    db.refresh(conversation)

    assert [m.body for m in conversation.messages] == ["one", "two", "three"]
    assert all(m.created_at is not None for m in conversation.messages)


def test_a_message_names_at_most_one_subject(db: Session) -> None:
    conversation = _conversation(db)
    listing = build_listing(db)
    pending = db.execute(
        select(SalesOrderStatus.id).where(SalesOrderStatus.code == "pending")
    ).scalar_one()
    order = SalesOrder(
        customer_id=conversation.customer_id,
        sales_venue_id=store_venue_id(db),
        sales_order_status_id=pending,
    )
    db.add(order)
    db.flush()
    for subject in ({"listing_id": listing.id}, {"sales_order_id": order.id}, {}):
        db.add(
            Message(
                conversation_id=conversation.id,
                from_owner=True,
                body="fine",
                **subject,
            )
        )
    db.flush()

    _refused(
        db,
        Message(
            conversation_id=conversation.id,
            from_owner=True,
            body="two subjects",
            listing_id=listing.id,
            sales_order_id=order.id,
        ),
        "ck_message_one_subject",
    )


@pytest.mark.parametrize("body", ["", "x" * 4001], ids=["empty", "4001"])
def test_the_body_length_check(db: Session, body: str) -> None:
    conversation = _conversation(db)

    savepoint = db.begin_nested()
    db.add(Message(conversation_id=conversation.id, from_owner=False, body=body))
    with pytest.raises(IntegrityError, match="ck_message_body_length"):
        db.flush()
    savepoint.rollback()


@pytest.mark.parametrize(
    "body",
    ["x", "x" * 4000, "\U0001f600" * 4000],
    ids=["one", "4000 characters", "4000 emoji"],
)
def test_the_body_length_limits_are_inclusive_and_count_characters(
    db: Session, body: str
) -> None:
    conversation = _conversation(db)
    db.add(Message(conversation_id=conversation.id, from_owner=False, body=body))
    db.flush()


def test_messages_per_day_defaults_to_20(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOP_MESSAGES_PER_DAY", raising=False)

    assert Settings(_env_file=None, jwt_secret="k" * 32).shop_messages_per_day == 20


@pytest.mark.parametrize("value", ["0", "1001"])
def test_messages_per_day_is_bounded(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("SHOP_MESSAGES_PER_DAY", value)

    with pytest.raises(ValueError, match="shop_messages_per_day"):
        Settings(_env_file=None, jwt_secret="k" * 32)
