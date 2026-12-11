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

from fastapi import APIRouter, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..account_state import add_address as record_address
from ..account_state import us_ship_to
from ..deps import AdminUser, DbSession
from ..models import Customer
from ..order_writes import Line, place_order
from ..schemas import (
    AddressIn,
    AdminOrderCreate,
    CustomerOut,
    CustomerUpdate,
    OrderOut,
)
from ._resolve import get_or_404, refuse_null_required
from .orders import order_out

router = APIRouter(prefix="/customers", tags=["customers"])

_NO_SUCH_CUSTOMER = "No such customer"


@router.get("", response_model=list[CustomerOut])
def list_customers(db: DbSession, _: AdminUser) -> list[Customer]:
    """Every customer, with their addresses."""
    return list(
        db.scalars(
            select(Customer)
            .options(selectinload(Customer.addresses))
            .order_by(Customer.id)
        )
    )


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int, update: CustomerUpdate, db: DbSession, _: AdminUser
) -> Customer:
    """Correct a customer's contact details."""
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)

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
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)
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


@router.post("/{customer_id}/orders", status_code=status.HTTP_201_CREATED)
def place_order_for_customer(
    customer_id: int, body: AdminOrderCreate, db: DbSession, admin: AdminUser
) -> OrderOut:
    """Place an order for a customer: a phone, walk-in or account holder's order."""
    customer = get_or_404(db, Customer, customer_id, _NO_SUCH_CUSTOMER)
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
    return order_out(db, order.id, for_admin=True)
