# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Messages between a buyer and the shop owner: every rule, in one place.

One conversation per buyer. The store's endpoints and the console's are thin
routers over this module: who may write, what a message may say and be about,
the daily limit, the read markers and the mail notice all live here, so the
two sides cannot disagree.

Nothing here commits; the caller's transaction owns every row, the queued mail
included. A refusal is a `MessageRefused`, which a router turns into an
`HTTPException` with the same status and detail.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from . import offering_writes
from .config import settings
from .mail import queue_mail, shop_link
from .models import (
    BuyerOffer,
    Conversation,
    Customer,
    Listing,
    Message,
    SalesOrder,
    User,
    UserRole,
)
from .models.base import utcnow
from .store_text import item_heading

__all__ = [
    "MAX_BODY_LENGTH",
    "MessageRefused",
    "buyer_unread_total",
    "cannot_send_reason",
    "clean_body",
    "conversation_for",
    "existing_conversation",
    "mark_read",
    "public_listing_title",
    "send",
    "unread_for",
]

#: The most characters (not bytes) one message may hold: `ck_message_body_length`.
MAX_BODY_LENGTH = 4000
_NOT_FOUND = "Not found"


class MessageRefused(Exception):
    """A message rule said no; `status` and `detail` are for the HTTP answer."""

    def __init__(self, status: int, detail: str) -> None:
        """Keep the HTTP status and the sentence a person is shown."""
        super().__init__(detail)
        self.status = status
        self.detail = detail


def public_listing_title(listing: Listing) -> str:
    """What the catalog calls a listing: its own title, else its item's, else "".

    The catalog's rule (`routers.catalog.to_catalog_item`), not the console's
    order-line wording, which can differ. A lot listing shows only its own
    title: the lot's name is the office's working name, never shown to a buyer.
    """
    item = listing.inventory_item
    return listing.title or (item_heading(item) if item is not None else "") or ""


def existing_conversation(db: Session, customer_id: int) -> Conversation | None:
    """The customer's conversation if there is one; never creates it."""
    return db.scalar(
        select(Conversation).where(Conversation.customer_id == customer_id)
    )


def cannot_send_reason(
    user: User, customer: Customer | None
) -> Literal["email_unverified", "blocked"] | None:
    """Why this buyer may not write now, or None when they may.

    An unverified email is named before a block. A login with no customer yet
    cannot be blocked.
    """
    if not user.email_verified:
        return "email_unverified"
    if customer is not None and customer.blocked_at is not None:
        return "blocked"
    return None


def conversation_for(
    db: Session, customer: Customer, *, lock: bool = False
) -> Conversation:
    """The customer's conversation, made on first use.

    Two first messages look before either has written and `uq_conversation_customer`
    stops the second insert; it sits in a savepoint so the loser re-reads the
    winner's row and carries on in the same transaction. `lock=True` re-reads
    the row `FOR UPDATE`, which is how `send` serializes the daily count.
    """
    login = db.get(User, customer.user_id) if customer.user_id is not None else None
    if login is None or login.role is not UserRole.customer:
        raise MessageRefused(409, "This customer has no store account")
    by_customer = select(Conversation).where(Conversation.customer_id == customer.id)
    conversation = db.scalar(by_customer)
    if conversation is None:
        conversation = Conversation(customer_id=customer.id)
        try:
            with db.begin_nested():
                db.add(conversation)
                db.flush()
        except IntegrityError:
            conversation = db.execute(by_customer).scalar_one()
    if lock:
        conversation = db.execute(
            select(Conversation)
            .where(Conversation.id == conversation.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()
    return conversation


def clean_body(text: str) -> str:
    """The message text trimmed, or a 422 for text that cannot be stored."""
    body = text.strip()
    if not body:
        raise MessageRefused(422, "A message cannot be empty")
    if len(body) > MAX_BODY_LENGTH:
        raise MessageRefused(422, "A message can be at most 4,000 characters")
    if "\x00" in body:
        raise MessageRefused(422, "A message cannot contain a NUL character")
    return body


def _subject_allowed(
    db: Session,
    conversation: Conversation,
    from_owner: bool,
    listing_id: int | None,
    sales_order_id: int | None,
    buyer_offer_id: int | None = None,
) -> None:
    """Refuse a subject the sender may not name.

    At most one of a listing, an order or a buyer's offer (422). A buyer may
    name a listing the shop has on sale now (what the catalog serves them; an
    ended or paused one is a 404, so its title is never shown), their own
    order and their own offer; the owner any listing and only this
    customer's orders and offers. Anything else is the same 404 as a missing
    id, so a buyer learns nothing about other buyers or listings.
    """
    named = (listing_id, sales_order_id, buyer_offer_id)
    if sum(subject is not None for subject in named) > 1:
        raise MessageRefused(
            422, "A message is about one listing, order or offer, not more"
        )
    if listing_id is not None:
        stmt = select(Listing.id).where(Listing.id == listing_id)
        if not from_owner:
            stmt = stmt.where(*offering_writes.shop_listing_filters())
        if db.scalar(stmt) is None:
            raise MessageRefused(404, _NOT_FOUND)
    if sales_order_id is not None:
        found = db.scalar(
            select(SalesOrder.id).where(
                SalesOrder.id == sales_order_id,
                SalesOrder.customer_id == conversation.customer_id,
            )
        )
        if found is None:
            raise MessageRefused(404, _NOT_FOUND)
    if buyer_offer_id is not None:
        offer = db.scalar(
            select(BuyerOffer.id).where(
                BuyerOffer.id == buyer_offer_id,
                BuyerOffer.customer_id == conversation.customer_id,
            )
        )
        if offer is None:
            raise MessageRefused(404, _NOT_FOUND)


def _refuse_buyer(db: Session, conversation: Conversation, sender: User) -> None:
    """The checks only a buyer's message meets: verified, unblocked, under the limit."""
    db.refresh(conversation.customer)
    reason = cannot_send_reason(sender, conversation.customer)
    if reason == "email_unverified":
        raise MessageRefused(403, "Confirm your email address before sending messages")
    if reason == "blocked":
        raise MessageRefused(
            403, "Messages to the seller are turned off for this account"
        )
    sent = db.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.from_owner.is_(False),
            # `created_at` is stamped by Python's clock (`utcnow`), so the
            # cutoff comes from the same clock, not the database's `now()`.
            Message.created_at > utcnow() - timedelta(hours=24),
        )
    )
    limit = settings.shop_messages_per_day
    if (sent or 0) >= limit:
        raise MessageRefused(429, f"You can send at most {limit} messages a day")


def _one_line(text: str) -> str:
    """The text with each carriage return and line feed made a space."""
    return text.replace("\r", " ").replace("\n", " ")


def _notify(
    db: Session, conversation: Conversation, *, from_owner: bool, first_unread: bool
) -> None:
    """Queue the one notice for a run of unread messages; never the text itself."""
    if not first_unread:
        return
    customer = conversation.customer
    if from_owner:
        buyer = db.get(User, customer.user_id) if customer.user_id else None
        if buyer is not None and buyer.email_verified:
            queue_mail(
                db,
                buyer.email,
                "New message from the seller",
                "The seller sent you a message.\n\n"
                f"Read it: {shop_link('/messages')}\n",
            )
    elif settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            # The subject column holds 255 characters; a name can too. A line
            # break would make the header unsendable and lose the notice.
            f"New message from {_one_line(customer.display_name)[:200]}",
            f"{customer.display_name} sent you a message.\n\n"
            f"Read it: {shop_link(f'/management/messages/{conversation.id}')}\n",
            about_customer_id=customer.id,
        )


def send(
    db: Session,
    conversation: Conversation,
    *,
    sender: User,
    from_owner: bool,
    body: str,
    listing_id: int | None = None,
    sales_order_id: int | None = None,
    buyer_offer_id: int | None = None,
) -> Message:
    """Store one message, after every rule has agreed; never commits.

    The conversation row is locked first, so two sends from one buyer count
    the day's messages one after the other. The sender's own read marker moves
    to the new message only when the sender had nothing unread; otherwise it
    stays, so a message the sender never saw is not marked read. One notice is
    queued when the other side had nothing unread.
    """
    text = clean_body(body)
    locked = conversation_for(db, conversation.customer, lock=True)
    if not from_owner:
        _refuse_buyer(db, locked, sender)
    _subject_allowed(db, locked, from_owner, listing_id, sales_order_id, buyer_offer_id)
    first_unread = unread_for(locked, owner=not from_owner) == 0
    # Read before the new message exists: a sender with something unread has not
    # seen it, and sending must not mark it read. `mark_read` is the way to read.
    sender_caught_up = unread_for(locked, owner=from_owner) == 0
    message = Message(
        conversation_id=locked.id,
        from_owner=from_owner,
        sent_by_id=sender.id,
        body=text,
        listing_id=listing_id,
        sales_order_id=sales_order_id,
        buyer_offer_id=buyer_offer_id,
    )
    db.add(message)
    db.flush()
    locked.last_message_at = message.created_at
    if sender_caught_up:
        if from_owner:
            locked.owner_read_to = message.id
        else:
            locked.buyer_read_to = message.id
    _notify(db, locked, from_owner=from_owner, first_unread=first_unread)
    db.flush()
    return message


def mark_read(
    db: Session, conversation: Conversation, *, by_owner: bool, through: int
) -> None:
    """Move one side's read marker to `through`, no further than the newest message.

    Never backwards: a late or repeated call changes nothing.
    """
    locked = conversation_for(db, conversation.customer, lock=True)
    newest = db.scalar(
        select(func.max(Message.id)).where(Message.conversation_id == locked.id)
    )
    if newest is None:
        return
    target = min(through, newest)
    current = locked.owner_read_to if by_owner else locked.buyer_read_to
    if current is not None and current >= target:
        return
    if by_owner:
        locked.owner_read_to = target
    else:
        locked.buyer_read_to = target
    db.flush()


def unread_for(conversation: Conversation, *, owner: bool) -> int:
    """How many messages from the other side lie above this side's marker."""
    db = object_session(conversation)
    if db is None:
        raise RuntimeError("The conversation is not in a session")
    marker = conversation.owner_read_to if owner else conversation.buyer_read_to
    count = db.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.from_owner.is_(not owner),
            Message.id > (marker or 0),
        )
    )
    return count or 0


def buyer_unread_total(db: Session, customer: Customer) -> int:
    """How many of the owner's messages this buyer has not read."""
    conversation = existing_conversation(db, customer.id)
    return 0 if conversation is None else unread_for(conversation, owner=False)
