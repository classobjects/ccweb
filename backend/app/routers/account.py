# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The signed-in buyer's own account: phone, shipping address, what is missing."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from ..account_state import (
    add_shipping_address,
    default_ship_to,
    missing_for_purchase,
    ship_to_out,
)
from ..deps import CurrentUser, DbSession
from ..models import Customer, User, UserRole
from ..order_writes import customer_for_user
from ..schemas import AccountOut, AccountUpdate, ShipToIn

router = APIRouter(prefix="/account", tags=["account"])


def _buyer(user: CurrentUser) -> User:
    """Only a customer has a store account; a manager does not."""
    if user.role is not UserRole.customer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only customers have a store account",
        )
    return user


Buyer = Annotated[User, Depends(_buyer)]


def _account_out(db: DbSession, user: User) -> AccountOut:
    """The account as the buyer sees it, without creating a customer row."""
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    address = default_ship_to(db, customer) if customer is not None else None
    return AccountOut(
        full_name=user.full_name,
        email=user.email,
        email_verified=user.email_verified,
        phone=customer.phone if customer is not None else None,
        shipping_address=ship_to_out(address) if address is not None else None,
        missing=cast("list", missing_for_purchase(db, user)),
    )


@router.get("", response_model=AccountOut)
def get_account(db: DbSession, user: Buyer) -> AccountOut:
    """The buyer's account and what a purchase still needs."""
    return _account_out(db, user)


@router.patch("", response_model=AccountOut)
def update_account(body: AccountUpdate, db: DbSession, user: Buyer) -> AccountOut:
    """Change the buyer's name or phone."""
    fields = body.model_dump(exclude_unset=True)
    if "full_name" in fields and fields["full_name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="full_name must not be null",
        )
    customer = customer_for_user(db, user)
    if "full_name" in fields:
        user.full_name = fields["full_name"]
        customer.display_name = fields["full_name"]
    if "phone" in fields:
        customer.phone = fields["phone"]
    db.commit()
    return _account_out(db, user)


@router.put("/shipping-address", response_model=AccountOut)
def put_shipping_address(body: ShipToIn, db: DbSession, user: Buyer) -> AccountOut:
    """Set the buyer's shipping address; the previous one is kept, closed."""
    customer = customer_for_user(db, user)
    add_shipping_address(db, customer, body)
    db.commit()
    return _account_out(db, user)
