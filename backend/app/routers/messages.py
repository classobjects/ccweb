# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer's side of messages, `/api/messages`.

A thin router: every rule lives in `app.messaging`. A refusal there becomes the
same status and sentence here; the router commits on success and rolls back on
a refusal. Reading never marks anything read: only `POST /read` does.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import messaging
from ..deps import DbSession
from ..messaging import MessageRefused
from ..models import Conversation, Customer, Listing, Message, User
from ..order_writes import customer_for_user
from ..schemas import MessageIn, MessageOut, ReadIn, ThreadOut, UnreadOut
from .account import Buyer

router = APIRouter(prefix="/messages", tags=["messages"])

#: The most messages one page of a thread holds.
PAGE_SIZE = 200


def refusal(exc: MessageRefused) -> HTTPException:
    """A message rule's refusal as the HTTP answer with the same status and detail."""
    return HTTPException(status_code=exc.status, detail=exc.detail)


def messages_out(db: Session, messages: list[Message]) -> list[MessageOut]:
    """The messages as either side reads them, listing titles included.

    One query for the listings the messages name; a listing's title is the
    catalog's (`messaging.public_listing_title`), null when it has none.
    """
    ids = {m.listing_id for m in messages if m.listing_id is not None}
    titles: dict[int, str | None] = {}
    if ids:
        listings = db.scalars(
            select(Listing)
            .where(Listing.id.in_(ids))
            .options(selectinload(Listing.inventory_item))
        )
        titles = {
            listing.id: messaging.public_listing_title(listing) or None
            for listing in listings
        }
    return [
        MessageOut(
            id=m.id,
            from_owner=m.from_owner,
            body=m.body,
            created_at=m.created_at,
            listing_id=m.listing_id,
            listing_title=titles.get(m.listing_id) if m.listing_id else None,
            sales_order_id=m.sales_order_id,
            buyer_offer_id=m.buyer_offer_id,
        )
        for m in messages
    ]


def thread_page(
    db: Session, conversation: Conversation, before: int | None
) -> tuple[list[MessageOut], bool]:
    """The newest page of a thread (or the page before `before`), oldest first.

    The second value says whether more messages lie before the page.
    """
    stmt = select(Message).where(Message.conversation_id == conversation.id)
    if before is not None:
        stmt = stmt.where(Message.id < before)
    page = list(db.scalars(stmt.order_by(Message.id.desc()).limit(PAGE_SIZE + 1)).all())
    older = len(page) > PAGE_SIZE
    return messages_out(db, page[:PAGE_SIZE][::-1]), older


def _customer_of(db: Session, user: User) -> Customer | None:
    """The login's customer if it has one; reading never creates it."""
    return db.scalar(select(Customer).where(Customer.user_id == user.id))


@router.get("", response_model=ThreadOut)
def get_thread(db: DbSession, user: Buyer, before: int | None = None) -> ThreadOut:
    """The buyer's newest messages (or the page before `before`), oldest first."""
    customer = _customer_of(db, user)
    reason = messaging.cannot_send_reason(user, customer)
    conversation = (
        messaging.existing_conversation(db, customer.id) if customer else None
    )
    if conversation is None:
        return ThreadOut(
            messages=[],
            older=False,
            can_send=reason is None,
            cannot_send_reason=reason,
            unread=0,
        )
    page, older = thread_page(db, conversation, before)
    return ThreadOut(
        messages=page,
        older=older,
        can_send=reason is None,
        cannot_send_reason=reason,
        unread=messaging.unread_for(conversation, owner=False),
    )


@router.post("", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def send_message(body: MessageIn, db: DbSession, user: Buyer) -> MessageOut:
    """Send the owner a message, optionally about a listing, order or offer."""
    customer = customer_for_user(db, user)
    try:
        conversation = messaging.conversation_for(db, customer)
        message = messaging.send(
            db,
            conversation,
            sender=user,
            from_owner=False,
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


@router.post("/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(body: ReadIn, db: DbSession, user: Buyer) -> Response:
    """Mark the owner's messages read up to `through`; nothing to do with none."""
    customer = _customer_of(db, user)
    conversation = (
        messaging.existing_conversation(db, customer.id) if customer else None
    )
    if conversation is not None:
        try:
            messaging.mark_read(db, conversation, by_owner=False, through=body.through)
        except MessageRefused as exc:
            db.rollback()
            raise refusal(exc) from exc
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/unread", response_model=UnreadOut)
def unread(db: DbSession, user: Buyer) -> UnreadOut:
    """How many of the owner's messages this buyer has not read."""
    customer = _customer_of(db, user)
    if customer is None:
        return UnreadOut(unread=0)
    return UnreadOut(unread=messaging.buyer_unread_total(db, customer))
