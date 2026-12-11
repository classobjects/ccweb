# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The signed-in buyer's own account: phone, shipping address, what is missing."""

from __future__ import annotations

from typing import Annotated, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import paypal
from ..account_state import (
    add_shipping_address,
    missing_for_purchase,
    ship_to_out,
    us_ship_to,
)
from ..config import settings
from ..deps import CurrentUser, DbSession
from ..models import (
    Customer,
    PaymentMethodKind,
    SavedPaymentMethod,
    User,
    UserRole,
)
from ..order_writes import customer_for_user
from ..paypal import PayPalError
from ..schemas import (
    AccountOut,
    AccountUpdate,
    SavedMethodDefaultIn,
    SavedMethodIn,
    SavedMethodOut,
    SetupTokenIn,
    SetupTokenOut,
    ShipToIn,
)
from ..store_checkout import CheckoutIncomplete, incomplete_response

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
    address = us_ship_to(db, customer) if customer is not None else None
    return AccountOut(
        full_name=user.full_name,
        email=user.email,
        email_verified=user.email_verified,
        phone=customer.phone if customer is not None else None,
        shipping_address=ship_to_out(db, address) if address is not None else None,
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


# --------------------------------------------------------------------------
# Saved payment methods
# --------------------------------------------------------------------------

_NOT_FOUND = "Payment method not found"


def _vault_customer(db: Session, user: User) -> Customer | JSONResponse:
    """The buyer's customer row, or the 409 for an account not yet complete.

    Payments being off is a 503, before anything else is looked at.
    """
    if not settings.payments_on:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payments are not set up",
        )
    missing = missing_for_purchase(db, user)
    if missing:
        return incomplete_response(CheckoutIncomplete(list(missing)))
    return customer_for_user(db, user)


def _methods(db: Session, customer: Customer) -> list[SavedPaymentMethod]:
    """The buyer's saved methods: the default first, then the newest."""
    return list(
        db.scalars(
            select(SavedPaymentMethod)
            .where(SavedPaymentMethod.customer_id == customer.id)
            .order_by(
                SavedPaymentMethod.is_default.desc(),
                SavedPaymentMethod.created_at.desc(),
                SavedPaymentMethod.id.desc(),
            )
        )
    )


def _method_out(method: SavedPaymentMethod) -> SavedMethodOut:
    """A saved method as the buyer sees it."""
    return SavedMethodOut.model_validate(method)


def _own_method(db: Session, customer: Customer, method_id: int) -> SavedPaymentMethod:
    """The buyer's own saved method; anyone else's is a 404, as a missing one is."""
    method = db.get(SavedPaymentMethod, method_id)
    if method is None or method.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND)
    return method


def _bad_gateway(what: str) -> HTTPException:
    """The 502 for a PayPal call that failed; PayPal's own words stay in the log."""
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"PayPal could not {what}. Try again.",
    )


@router.get("/paypal-id-token")
def get_paypal_id_token(db: DbSession, user: Buyer) -> JSONResponse:
    """A short-lived id token for PayPal's JS SDK to save PayPal or Venmo."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    try:
        token = paypal.client().id_token(paypal_customer_id=customer.paypal_customer_id)
    except PayPalError:
        raise _bad_gateway("start saving a payment method") from None
    return JSONResponse(
        content={"id_token": token}, headers={"Cache-Control": "no-store"}
    )


@router.get("/payment-methods", response_model=list[SavedMethodOut])
def list_payment_methods(
    db: DbSession, user: Buyer
) -> list[SavedMethodOut] | JSONResponse:
    """The buyer's saved payment methods."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    return [_method_out(m) for m in _methods(db, customer)]


@router.post("/payment-methods/setup-token", response_model=SetupTokenOut)
def create_setup_token(
    body: SetupTokenIn, db: DbSession, user: Buyer
) -> SetupTokenOut | JSONResponse:
    """Ask PayPal for a setup token the buyer's browser then approves."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    try:
        created = paypal.client().create_setup_token(
            kind=body.kind,
            paypal_customer_id=customer.paypal_customer_id,
            request_id=f"setup-{customer.id}-{uuid4().hex}",
        )
        setup_token_id = str(created["id"])
    except (PayPalError, KeyError):
        raise _bad_gateway("start saving a payment method") from None
    return SetupTokenOut(setup_token_id=setup_token_id)


@router.post("/payment-methods", response_model=SavedMethodOut)
def save_payment_method(
    body: SavedMethodIn, db: DbSession, user: Buyer
) -> SavedMethodOut | JSONResponse:
    """Turn an approved setup token into a saved method; a repeat is idempotent."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    customer_id = customer.id
    try:
        created = paypal.client().create_payment_token(
            body.setup_token_id,
            request_id=f"ptoken-{customer_id}-{body.setup_token_id}",
        )
        token_id = str(created["id"])
        kind, hint = paypal.display_hint(created.get("payment_source") or {})
        paypal_customer = (created.get("customer") or {}).get("id")
    except (PayPalError, KeyError):
        raise _bad_gateway("save that payment method") from None
    existing = db.scalar(
        select(SavedPaymentMethod).where(SavedPaymentMethod.paypal_token_id == token_id)
    )
    if existing is None:
        has_default = db.scalar(
            select(SavedPaymentMethod.id).where(
                SavedPaymentMethod.customer_id == customer_id,
                SavedPaymentMethod.is_default,
            )
        )
        existing = SavedPaymentMethod(
            customer_id=customer_id,
            paypal_token_id=token_id,
            kind=PaymentMethodKind(kind),
            display_hint=hint,
            is_default=has_default is None,
        )
        db.add(existing)
        if customer.paypal_customer_id is None and isinstance(paypal_customer, str):
            customer.paypal_customer_id = paypal_customer
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(SavedPaymentMethod).where(
                    SavedPaymentMethod.paypal_token_id == token_id
                )
            )
            if existing is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="That payment method could not be saved",
                ) from None
    if existing.customer_id != customer_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That payment method could not be saved",
        )
    return _method_out(existing)


@router.patch("/payment-methods/{method_id}", response_model=list[SavedMethodOut])
def make_default_method(
    method_id: int, body: SavedMethodDefaultIn, db: DbSession, user: Buyer
) -> list[SavedMethodOut] | JSONResponse:
    """Make one saved method the default; the old default is cleared first."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    method = _own_method(db, customer, method_id)
    # Clear, flush, then set: the one-default index never sees two.
    db.execute(
        update(SavedPaymentMethod)
        .where(
            SavedPaymentMethod.customer_id == customer.id,
            SavedPaymentMethod.is_default,
            SavedPaymentMethod.id != method.id,
        )
        .values(is_default=False)
        .execution_options(synchronize_session="fetch")
    )
    db.flush()
    method.is_default = True
    db.commit()
    return [_method_out(m) for m in _methods(db, customer)]


@router.delete("/payment-methods/{method_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment_method(method_id: int, db: DbSession, user: Buyer) -> Response:
    """Remove a saved method at PayPal, then here; the newest left becomes default."""
    customer = _vault_customer(db, user)
    if isinstance(customer, JSONResponse):
        return customer
    method = _own_method(db, customer, method_id)
    token_id = method.paypal_token_id
    customer_id = customer.id
    # Release the connection: PayPal is called with no lock or transaction held.
    db.rollback()
    try:
        paypal.client().delete_payment_token(token_id)
    except PayPalError:
        raise _bad_gateway("remove that payment method") from None
    current = db.scalars(
        select(SavedPaymentMethod).where(SavedPaymentMethod.id == method_id)
    ).first()
    if current is not None and current.customer_id == customer_id:
        was_default = current.is_default
        db.delete(current)
        db.flush()
        if was_default:
            newest = db.scalars(
                select(SavedPaymentMethod)
                .where(SavedPaymentMethod.customer_id == customer_id)
                .order_by(
                    SavedPaymentMethod.created_at.desc(), SavedPaymentMethod.id.desc()
                )
                .limit(1)
            ).first()
            if newest is not None:
                newest.is_default = True
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
