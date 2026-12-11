# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What a buyer's account holds, and what a purchase still needs from it.

Checkout asks `missing_for_purchase` before it takes an order and reads the
address with `default_ship_to`; the account routes use the same two, so the
screen and the gate cannot disagree.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Address, AddressKind, Country, Customer, User, UserRole
from .references import code_of, code_to_id
from .schemas import ShipToIn, ShipToOut, is_us_state, is_us_zip


def add_address(
    db: Session,
    customer: Customer,
    *,
    kind: AddressKind,
    line1: str,
    line2: str | None,
    city: str,
    region: str | None,
    postal_code: str | None,
    country: str | None,
    is_default: bool,
) -> Address:
    """Record a new address, retiring the previous default of the same kind.

    The old row is kept and closed with `valid_to` rather than being changed,
    so an order shipped to the previous address still resolves to where it
    actually went. The caller commits.
    """
    # Held while the default is stood down and the new one written: two
    # defaults added at once would each demote the old one and each insert,
    # and `uq_address_default` would refuse the second with an error. Held,
    # the second waits and then demotes the first's.
    db.refresh(customer, with_for_update=True)

    country_id = code_to_id(db, Country, country, "country")

    if is_default:
        # The partial unique index allows one default per kind, so the
        # incumbent must be stood down before the new row is inserted.
        previous = db.scalars(
            select(Address).where(
                Address.customer_id == customer.id,
                Address.address_kind == kind,
                Address.is_default.is_(True),
            )
        ).all()
        for old in previous:
            old.is_default = False
            if old.valid_to is None:
                old.valid_to = datetime.now(UTC).date()
        db.flush()

    address = Address(
        customer_id=customer.id,
        address_kind=kind,
        line1=line1,
        line2=line2,
        city=city,
        region=region,
        postal_code=postal_code,
        country_id=country_id,
        is_default=is_default,
        valid_from=datetime.now(UTC).date(),
    )
    db.add(address)
    return address


def add_shipping_address(db: Session, customer: Customer, body: ShipToIn) -> Address:
    """Make `body` the customer's default shipping address (US only)."""
    return add_address(
        db,
        customer,
        kind=AddressKind.shipping,
        line1=body.line1,
        line2=body.line2,
        city=body.city,
        region=body.state,
        postal_code=body.postal_code,
        country=body.country,
        is_default=True,
    )


def default_ship_to(db: Session, customer: Customer) -> Address | None:
    """The customer's current default shipping address, or None."""
    return db.scalars(
        select(Address).where(
            Address.customer_id == customer.id,
            Address.address_kind == AddressKind.shipping,
            Address.is_default.is_(True),
            Address.valid_to.is_(None),
        )
    ).first()


def us_ship_to(db: Session, customer: Customer) -> Address | None:
    """The default shipping address, only when it is a complete US one.

    A console-entered address may be foreign, or carry no state or postal
    code; shipping and tax cannot be worked out from it, so it counts as no
    address at all -- it neither charges nor satisfies a purchase's need for
    one. US is country "US", or none with a US state code and a ZIP, which is
    how the owner's domestic customers were entered. The state and ZIP rules
    are the ones `ShipToIn` holds a buyer to.
    """
    address = default_ship_to(db, customer)
    if address is None:
        return None
    country = (code_of(db, Country, address.country_id) or "").strip().upper()
    if country not in ("", "US"):
        return None
    if not is_us_state(address.region) or not is_us_zip(address.postal_code):
        return None
    return address


def ship_to_out(db: Session, address: Address) -> ShipToOut:
    """A stored shipping address as the API shows it, country as stored."""
    return ShipToOut(
        line1=address.line1,
        line2=address.line2,
        city=address.city,
        state=address.region or "",
        postal_code=address.postal_code or "",
        country=code_of(db, Country, address.country_id) or "",
    )


def missing_for_purchase(db: Session, user: User) -> list[str]:
    """What the buyer still has to give before a purchase, in screen order."""
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    missing: list[str] = []
    if not user.email_verified:
        missing.append("email_verified")
    if customer is None or not customer.phone:
        missing.append("phone")
    if customer is None or us_ship_to(db, customer) is None:
        missing.append("shipping_address")
    return missing


def missing_for_checkout(db: Session, user: User) -> list[str]:
    """What checkout holds this user to: the purchase gaps, for a customer only.

    A manager shopping has no store account (`routers.account`) and is not
    asked, so checkout and its quote share this one rule.
    """
    if user.role is not UserRole.customer:
        return []
    return missing_for_purchase(db, user)
