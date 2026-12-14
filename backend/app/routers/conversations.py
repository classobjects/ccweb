# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The owner's side of messages, `/api/conversations`.

A thin router: every rule lives in `app.messaging`. Opening a conversation from
a customer and blocking one are on `/api/customers` (`routers.customers`).
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .. import messaging
from ..deps import AdminUser, DbSession
from ..messaging import MessageRefused
from ..models import Conversation, Customer, Message
from ..schemas import (
    ConversationOut,
    ConversationSummaryOut,
    MessageIn,
    MessageOut,
    ReadIn,
)
from ._resolve import get_or_404
from .messages import messages_out, refusal, thread_page

router = APIRouter(prefix="/conversations", tags=["conversations"])

#: How many characters of the newest message the list shows.
PREVIEW_LENGTH = 120
_NO_SUCH_CONVERSATION = "No such conversation"


def summaries(
    db: Session, conversation_id: int | None = None
) -> list[ConversationSummaryOut]:
    """The conversations the list shows, in the list's order, in one query.

    The unread count and the preview are correlated subqueries, so the cost is
    one statement however many conversations there are. Those with unread
    buyer messages come first, then the newest `last_message_at`; a
    conversation with no message comes last.
    """
    unread = (
        select(func.count())
        .where(
            Message.conversation_id == Conversation.id,
            Message.from_owner.is_(False),
            Message.id > func.coalesce(Conversation.owner_read_to, 0),
        )
        .correlate(Conversation)
        .scalar_subquery()
    )
    preview = (
        select(func.left(Message.body, PREVIEW_LENGTH))
        .where(Message.conversation_id == Conversation.id)
        .order_by(Message.id.desc())
        .limit(1)
        .correlate(Conversation)
        .scalar_subquery()
    )
    stmt = (
        select(Conversation, Customer, unread.label("unread"), preview.label("preview"))
        .join(Customer, Customer.id == Conversation.customer_id)
        .order_by(
            case((unread > 0, 0), else_=1),
            Conversation.last_message_at.desc().nulls_last(),
            Conversation.id.desc(),
        )
    )
    if conversation_id is not None:
        stmt = stmt.where(Conversation.id == conversation_id)
    return [
        ConversationSummaryOut(
            id=conversation.id,
            customer_id=customer.id,
            customer_name=customer.display_name,
            customer_email=customer.email,
            last_message_at=conversation.last_message_at,
            preview=newest or "",
            unread=count or 0,
            blocked=customer.blocked_at is not None,
        )
        for conversation, customer, count, newest in db.execute(stmt).all()
    ]


@router.get("", response_model=list[ConversationSummaryOut])
def list_conversations(db: DbSession, _: AdminUser) -> list[ConversationSummaryOut]:
    """Every conversation: unread first, then the newest message first."""
    return summaries(db)


@router.get("/{conversation_id}", response_model=ConversationOut)
def get_conversation(
    conversation_id: int, db: DbSession, _: AdminUser, before: int | None = None
) -> ConversationOut:
    """One conversation's newest messages (or the page before `before`)."""
    conversation = get_or_404(db, Conversation, conversation_id, _NO_SUCH_CONVERSATION)
    summary = summaries(db, conversation.id)[0]
    page, older = thread_page(db, conversation, before)
    return ConversationOut(**summary.model_dump(), messages=page, older=older)


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
def send_message(
    conversation_id: int, body: MessageIn, db: DbSession, user: AdminUser
) -> MessageOut:
    """Write to the buyer, optionally about a listing or their order or offer."""
    conversation = get_or_404(db, Conversation, conversation_id, _NO_SUCH_CONVERSATION)
    try:
        message = messaging.send(
            db,
            conversation,
            sender=user,
            from_owner=True,
            body=body.body,
            listing_id=body.listing_id,
            sales_order_id=body.sales_order_id,
            buyer_offer_id=body.buyer_offer_id,
        )
        out = messages_out(db, [message])[0]
    except MessageRefused as exc:
        db.rollback()
        raise refusal(exc) from exc
    db.commit()
    return out


@router.post("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(
    conversation_id: int, body: ReadIn, db: DbSession, _: AdminUser
) -> Response:
    """Mark the buyer's messages read up to `through`."""
    conversation = get_or_404(db, Conversation, conversation_id, _NO_SUCH_CONVERSATION)
    try:
        messaging.mark_read(db, conversation, by_owner=True, through=body.through)
    except MessageRefused as exc:
        db.rollback()
        raise refusal(exc) from exc
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
