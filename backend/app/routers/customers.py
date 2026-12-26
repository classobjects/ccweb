# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Customer records: who you ship to, and where.

Distinct from `users`, which is who can sign in. A sale recorded on an outside
platform creates a customer with no account at all (`app.buyers`), and an
account holder who has never bought anything has no customer record -- so the
two are separate tables joined by a nullable `user_id`.

Addresses are superseded rather than edited. A customer moves, and the order
they placed last year must still show where it was actually sent; rewriting the
row in place would quietly rewrite history.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .. import customer_data, messaging
from ..account_state import add_address as record_address
from ..account_state import us_ship_to
from ..deps import AdminUser, DbSession
from ..marketplaces import sync
from ..messaging import MessageRefused
from ..models import Customer, User
from ..models.base import utcnow
from ..order_writes import Line, place_order
from ..schemas import (
    AddressIn,
    AdminOrderCreate,
    BlockedIn,
    ConversationRefOut,
    CustomerOut,
    CustomerUpdate,
    DataDeletedOut,
    OrderOut,
)
from ._resolve import get_or_404, refuse_null_required
from .account import data_file, erase_data
from .marketplaces import MarketClients
from .messages import refusal
from .orders import order_out

router = APIRouter(prefix="/customers", tags=["customers"])

_NO_SUCH_CUSTOMER = "No such customer"


def _customer(db: DbSession, customer_id: int) -> Customer:
    """The customer, or a 404; a 409 once their data is deleted.

    What was deleted at the person's request is not to be filled in again.
    """
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)
    if customer.erased_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This customer's data was deleted.",
        )
    return customer


@router.get("", response_model=list[CustomerOut])
def list_customers(db: DbSession, _: AdminUser) -> list[Customer]:
    """Every customer, with their addresses.

    One whose data was deleted is listed while their orders keep the name.
    """
    return list(
        db.scalars(
            select(Customer)
            .where(Customer.contact_removed_at.is_(None))
            .options(selectinload(Customer.addresses))
            .order_by(Customer.id)
        )
    )


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int, update: CustomerUpdate, db: DbSession, _: AdminUser
) -> Customer:
    """Correct a customer's contact details."""
    customer = _customer(db, customer_id)

    fields = update.model_dump(exclude_unset=True)
    # `display_name` is NOT NULL: an explicit null would reach the database
    # and come back as a 500 rather than a refusal naming the field.
    refuse_null_required(fields, {"display_name"})
    for name, value in fields.items():
        setattr(customer, name, value)

    db.commit()
    db.refresh(customer)
    return customer


@router.post(
    "/{customer_id}/addresses",
    response_model=CustomerOut,
    status_code=status.HTTP_201_CREATED,
)
def add_address(
    customer_id: int, body: AddressIn, db: DbSession, _: AdminUser
) -> Customer:
    """Record a new address, retiring the previous default of the same kind.

    The old row is kept and closed with `valid_to` rather than being changed,
    so an order shipped to the previous address still resolves to where it
    actually went.
    """
    customer = _customer(db, customer_id)
    record_address(
        db,
        customer,
        kind=body.address_kind,
        line1=body.line1,
        line2=body.line2,
        city=body.city,
        region=body.region,
        postal_code=body.postal_code,
        country=body.country,
        is_default=body.is_default,
    )
    db.commit()
    db.refresh(customer)
    return customer


@router.get("/{customer_id}/data")
def download_customer_data(
    customer_id: int, db: DbSession, _: AdminUser
) -> JSONResponse:
    """Everything held about one customer, as a file to send them."""
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)
    user = None if customer.user_id is None else db.get(User, customer.user_id)
    return data_file(customer_data.export(db, user=user, customer=customer))


@router.post("/{customer_id}/delete-data")
def delete_customer_data(
    customer_id: int, db: DbSession, _: AdminUser
) -> DataDeletedOut:
    """Delete a customer's data and their sign-in, at their request."""
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)
    return erase_data(db, user_id=customer.user_id, customer_id=customer.id)


@router.post("/{customer_id}/conversation", response_model=ConversationRefOut)
def open_conversation(
    customer_id: int, db: DbSession, _: AdminUser
) -> ConversationRefOut:
    """The customer's conversation, made now if there is none yet.

    A customer with no store login has none (409): there is no one to read it.
    """
    customer = _customer(db, customer_id)
    try:
        conversation = messaging.conversation_for(db, customer)
    except MessageRefused as exc:
        db.rollback()
        raise refusal(exc) from exc
    db.commit()
    return ConversationRefOut(id=conversation.id)


@router.put("/{customer_id}/blocked", status_code=status.HTTP_204_NO_CONTENT)
def set_blocked(
    customer_id: int, body: BlockedIn, db: DbSession, _: AdminUser
) -> Response:
    """Turn this buyer's messages to the shop off or on; nothing else changes."""
    customer = _customer(db, customer_id)
    if not body.blocked:
        customer.blocked_at = None
    elif customer.blocked_at is None:
        customer.blocked_at = utcnow()
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{customer_id}/orders", status_code=status.HTTP_201_CREATED)
def place_order_for_customer(
    customer_id: int,
    body: AdminOrderCreate,
    db: DbSession,
    admin: AdminUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> OrderOut:
    """Place an order for a customer: a phone, walk-in or account holder's order.

    The item's other listings drop to quantity 0 with the store's and are
    sent to their marketplaces once the answer has gone
    (`sync.push_for_orders_later`).
    """
    customer = _customer(db, customer_id)
    order = place_order(
        db,
        customer,
        [Line(i.listing_id, i.quantity, i.unit_price) for i in body.items],
        placed_by=admin,
        notes=body.notes,
        # Console orders skip the account checks: with no complete US
        # address on file the order carries no shipping or tax.
        ship_to=us_ship_to(db, customer),
    )
    db.commit()
    sync.push_for_orders_later(background, db, [order.id], client_for=clients)
    return order_out(db, order.id, for_admin=True)
