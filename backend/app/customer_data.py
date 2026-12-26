# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A person's own data: a copy of it, its deletion, and how long it is kept.

docs/specs/customer-data-design.md. `export` gathers everything held about one
person. `erase` deletes it, keeping only what a sale's tax record needs: the
order, its payments, and the name and address it was sold to, those last two
until `SHOP_ORDER_NAME_YEARS` after the order. `sweep_once` removes them then,
and drops the shop's own copies of old mail; `run_sweeper` runs it daily.

A person is a sign-in (`User`), a customer record (`Customer`), or both.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from . import paypal
from .config import settings
from .mail import queue_mail
from .media_check import startup_session
from .messaging import public_listing_title
from .models import (
    Address,
    AuctionLot,
    BuyerOffer,
    Conversation,
    Country,
    Customer,
    Listing,
    Message,
    OutboundMail,
    Payment,
    PaymentDispute,
    PaymentMethodKind,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderItem,
    SalesOrderStatus,
    SavedPaymentMethod,
    User,
    UserRole,
)
from .models.base import utcnow
from .sale_state import OPEN_ORDER_STATUSES
from .sales_venues import store_venue_id

__all__ = [
    "DELETED_NAME",
    "ErasureRefused",
    "erase",
    "export",
    "run_sweeper",
    "sweep_once",
]

_log = logging.getLogger(__name__)

#: What a customer is called once their name is gone.
DELETED_NAME = "Deleted customer"

#: The first sweep waits this long after start-up; the next ones a day each.
FIRST_SWEEP_SECONDS = 600
SWEEP_INTERVAL_SECONDS = 24 * 3600


class ErasureRefused(Exception):
    """The data cannot be deleted now; the message says why."""


@dataclass(frozen=True)
class _Person:
    """The rows one request is about; at least one is set."""

    user: User | None
    customer: Customer | None


# --------------------------------------------------------------------------
# Whose mail
# --------------------------------------------------------------------------


def _mail_to(person: _Person, *, erasing: bool) -> ColumnElement[bool] | None:
    """Which outbox rows were sent to this person; None when none can be told.

    An address the account has not confirmed proves nothing: someone may have
    registered another person's. Mail to it is never exported -- it may be
    that other person's, and holds the link that would confirm the address --
    and only what was sent since the account was opened is deleted. The
    owner's own address is left out: its rows are the shop's notices.
    """
    user, customer = person.user, person.customer
    login = user.email.lower() if user is not None else None
    addresses: set[str] = set()
    if user is not None and login is not None and user.email_verified:
        addresses.add(login)
    # An address other than the sign-in's was entered by the owner.
    if customer is not None and customer.email and customer.email.lower() != login:
        addresses.add(customer.email.lower())
    owner = (settings.shop_owner_email or "").lower()
    addresses.discard(owner)
    to = func.lower(OutboundMail.to_address)
    clauses: list[ColumnElement[bool]] = []
    if addresses:
        clauses.append(to.in_(sorted(addresses)))
    if erasing and customer is not None:
        # The shop's own notices that name them.
        clauses.append(OutboundMail.about_customer_id == customer.id)
    if erasing and user is not None and not user.email_verified and login != owner:
        clauses.append(and_(to == login, OutboundMail.created_at >= user.created_at))
    return or_(*clauses) if clauses else None


# --------------------------------------------------------------------------
# The copy
# --------------------------------------------------------------------------


def _when(value: datetime | None) -> str | None:
    """A stored moment as ISO 8601 text."""
    return None if value is None else value.isoformat()


def _address(db: Session, address: Address | None) -> dict[str, Any] | None:
    """An address in words."""
    if address is None:
        return None
    country = (
        None if address.country_id is None else db.get(Country, address.country_id)
    )
    return {
        "kind": address.address_kind.value,
        "line1": address.line1,
        "line2": address.line2,
        "city": address.city,
        "region": address.region,
        "postal_code": address.postal_code,
        "country": None if country is None else country.code,
        "current": address.is_default,
        "from": None if address.valid_from is None else address.valid_from.isoformat(),
        "until": None if address.valid_to is None else address.valid_to.isoformat(),
    }


def _payment(payment: Payment) -> dict[str, Any]:
    """A payment without PayPal's own reference numbers."""
    return {
        "amount": str(payment.amount),
        "status": payment.status.value,
        "method": None if payment.method is None else payment.method.value,
        "paid_with": payment.display_hint,
        "started_at": _when(payment.created_at),
        "paid_at": _when(payment.captured_at),
        "refunds": [
            {"amount": str(r.amount), "at": _when(r.refunded_at)}
            for r in payment.refunds
        ],
        "disputes": [
            {
                "reason": d.reason,
                "status": d.status,
                "opened_at": _when(d.opened_at),
                "resolved_at": _when(d.resolved_at),
            }
            for d in payment.disputes
        ],
    }


def _orders(db: Session, customer: Customer) -> list[dict[str, Any]]:
    """Every order, oldest first, with its lines and payments."""
    statuses = {s.id: s.label for s in db.scalars(select(SalesOrderStatus))}
    orders = db.scalars(
        select(SalesOrder)
        .where(SalesOrder.customer_id == customer.id)
        .options(
            selectinload(SalesOrder.items).selectinload(SalesOrderItem.listing),
            selectinload(SalesOrder.sales_venue),
        )
        .order_by(SalesOrder.id)
    ).all()
    payments: dict[int, list[Payment]] = {}
    for payment in db.scalars(
        select(Payment)
        .where(Payment.sales_order_id.in_([o.id for o in orders]))
        .options(selectinload(Payment.refunds), selectinload(Payment.disputes))
        .order_by(Payment.id)
    ):
        payments.setdefault(payment.sales_order_id, []).append(payment)

    def ship_to(order: SalesOrder) -> Address | None:
        if order.shipping_address_id is None:
            return None
        address = db.get(Address, order.shipping_address_id)
        # As the order pages do: another customer's address is never shown.
        if address is None or address.customer_id != customer.id:
            return None
        return address

    return [
        {
            "order": order.id,
            "placed_at": _when(order.placed_at),
            "status": statuses[order.sales_order_status_id],
            "sold_on": order.sales_venue.name,
            "sold_on_order_number": order.external_order_id,
            "items": [
                {
                    "title": public_listing_title(item.listing),
                    "quantity": item.quantity,
                    "unit_price": str(item.unit_price),
                }
                for item in order.items
            ],
            "subtotal": str(order.subtotal_amount),
            "shipping": str(order.shipping_amount),
            "tax": str(order.tax_amount),
            "total": str(order.total_amount),
            "notes": order.notes,
            "shipped_to": _address(db, ship_to(order)),
            "payments": [_payment(p) for p in payments.get(order.id, [])],
        }
        for order in orders
    ]


def _messages(db: Session, customer: Customer) -> list[dict[str, Any]]:
    """The conversation with the shop, oldest first."""
    rows = db.scalars(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.customer_id == customer.id)
        .order_by(Message.id)
    )
    return [
        {
            "from": "shop" if m.from_owner else "you",
            "at": _when(m.created_at),
            "text": m.body,
        }
        for m in rows
    ]


def _offers(db: Session, customer: Customer) -> list[dict[str, Any]]:
    """Every offer made on a listing, with each amount put forward."""
    rows = db.execute(
        select(BuyerOffer, Listing)
        .join(Listing, Listing.id == BuyerOffer.listing_id)
        .where(BuyerOffer.customer_id == customer.id)
        .options(selectinload(BuyerOffer.steps))
        .order_by(BuyerOffer.id)
    )
    return [
        {
            "item": public_listing_title(listing),
            "status": offer.status.value,
            "made_at": _when(offer.created_at),
            "ended_at": _when(offer.ended_at),
            "ended_because": offer.ended_reason,
            "order": offer.sales_order_id,
            "amounts": [
                {
                    "from": "shop" if step.from_owner else "you",
                    "amount": str(step.amount),
                    "total": str(step.total),
                    "at": _when(step.created_at),
                }
                for step in offer.steps
            ],
        }
        for offer, listing in rows
    ]


def export(db: Session, *, user: User | None, customer: Customer | None) -> dict:
    """Everything held about one person, as plain JSON values. Writes nothing.

    Left out: the password's hash, and the tokens and reference numbers PayPal
    gave the shop, which mean nothing to the person and are secrets of its own.
    """
    mail = _mail_to(_Person(user, customer), erasing=False)
    return {
        "exported_at": _when(utcnow()),
        "account": None
        if user is None
        else {
            "name": user.full_name,
            "email": user.email,
            "email_confirmed_at": _when(user.email_verified_at),
            "opened_at": _when(user.created_at),
            "display": user.theme.value,
        },
        "customer": None
        if customer is None
        else {
            "number": customer.id,
            "name": customer.display_name,
            "email": customer.email,
            "phone": customer.phone,
            "notes": customer.notes,
            "platform_username": customer.venue_username,
            "messages_blocked_at": _when(customer.blocked_at),
            "since": _when(customer.created_at),
        },
        "addresses": []
        if customer is None
        else [_address(db, a) for a in sorted(customer.addresses, key=lambda a: a.id)],
        "orders": [] if customer is None else _orders(db, customer),
        "messages": [] if customer is None else _messages(db, customer),
        "offers": [] if customer is None else _offers(db, customer),
        "saved_payment_methods": []
        if customer is None
        else [
            {
                "kind": m.kind.value,
                "shown_as": m.display_hint,
                "saved_at": _when(m.created_at),
            }
            for m in db.scalars(
                select(SavedPaymentMethod)
                .where(SavedPaymentMethod.customer_id == customer.id)
                .order_by(SavedPaymentMethod.id)
            )
        ],
        "emails_sent_to_you": []
        if mail is None
        else [
            {
                "to": m.to_address,
                "subject": m.subject,
                "text": m.body,
                "at": _when(m.created_at),
            }
            for m in db.scalars(
                select(OutboundMail).where(mail).order_by(OutboundMail.id)
            )
        ],
    }


# --------------------------------------------------------------------------
# What the tax record needs, and until when
# --------------------------------------------------------------------------


def _years_before(moment: datetime, years: int) -> datetime:
    """The same day `years` earlier; February 29 becomes the 28th."""
    try:
        return moment.replace(year=moment.year - years)
    except ValueError:
        return moment.replace(year=moment.year - years, day=28)


def _done_with(db: Session, now: datetime) -> ColumnElement[bool]:
    """Orders whose buyer no longer needs naming.

    Old enough; or canceled with no payment ever taken, so never a sale; or
    sold on a platform, which holds the buyer's details and the tax record.
    """
    canceled = (
        select(SalesOrderStatus.id)
        .where(SalesOrderStatus.code == "canceled")
        .scalar_subquery()
    )
    paid = exists().where(
        Payment.sales_order_id == SalesOrder.id,
        Payment.status == PaymentStatus.captured,
    )
    return or_(
        SalesOrder.placed_at <= _years_before(now, settings.shop_order_name_years),
        and_(SalesOrder.sales_order_status_id == canceled, ~paid),
        SalesOrder.sales_venue_id != store_venue_id(db),
    )


def _drop_hints(db: Session, which: ColumnElement[bool]) -> None:
    """Name these payments by their kind, on the payment and in the history.

    The hint may be the buyer's PayPal address or Venmo name.
    """
    for payment in db.execute(
        select(
            Payment.id,
            Payment.sales_order_id,
            Payment.method,
            Payment.display_hint,
        ).where(which, Payment.display_hint.is_not(None))
    ).all():
        kind = "PayPal" if payment.method is None else payment.method.value
        db.execute(
            update(SalesOrderChange)
            .where(
                SalesOrderChange.sales_order_id == payment.sales_order_id,
                SalesOrderChange.change == SalesOrderChangeKind.payment,
            )
            .values(
                to_value=func.replace(
                    SalesOrderChange.to_value, payment.display_hint, kind
                )
            )
            .execution_options(synchronize_session=False)
        )
        db.execute(
            update(Payment)
            .where(Payment.id == payment.id)
            .values(display_hint=None)
            .execution_options(synchronize_session=False)
        )


def _forget_logins(db: Session, person: _Person, customer: Customer) -> None:
    """Take the buyer's email off the history of their orders.

    An order's first line names the sign-in that placed it. One a manager
    placed for them keeps the manager's.
    """
    emails = {
        e.lower() for e in (customer.email, person.user and person.user.email) if e
    }
    placed_by_them: list[ColumnElement[bool]] = [
        func.lower(SalesOrderChange.to_value).in_(sorted(emails))
    ]
    if person.user is not None:
        placed_by_them.append(SalesOrderChange.changed_by_id == person.user.id)
    orders = select(SalesOrder.id).where(SalesOrder.customer_id == customer.id)
    db.execute(
        update(SalesOrderChange)
        .where(
            SalesOrderChange.sales_order_id.in_(orders),
            SalesOrderChange.change == SalesOrderChangeKind.placed,
            or_(*placed_by_them),
        )
        .values(to_value="the customer")
        .execution_options(synchronize_session=False)
    )


def _release_orders(db: Session, customer: Customer, done: ColumnElement[bool]) -> None:
    """Take the buyer's details off the orders that no longer need them."""
    ids = list(
        db.scalars(
            select(SalesOrder.id)
            .where(SalesOrder.customer_id == customer.id, done)
            .order_by(SalesOrder.id)
        )
    )
    db.execute(
        update(SalesOrder)
        .where(SalesOrder.id.in_(ids))
        .values(shipping_address_id=None, billing_address_id=None, notes=None)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(SalesOrderChange)
        .where(
            SalesOrderChange.sales_order_id.in_(ids),
            SalesOrderChange.change == SalesOrderChangeKind.notes,
        )
        .values(from_value=None, to_value=None)
        .execution_options(synchronize_session=False)
    )
    _drop_hints(db, Payment.sales_order_id.in_(ids))


def _drop_unused_addresses(db: Session, customer: Customer) -> None:
    """Delete the customer's addresses no order names."""
    db.execute(
        delete(Address)
        .where(
            Address.customer_id == customer.id,
            ~exists().where(
                or_(
                    SalesOrder.shipping_address_id == Address.id,
                    SalesOrder.billing_address_id == Address.id,
                )
            ),
        )
        .execution_options(synchronize_session=False)
    )


def _remove_name(db: Session, customer: Customer, now: datetime) -> None:
    """Take the name off the customer, or the whole row when nothing needs it."""
    # An order moved to or from this customer recorded their number and name,
    # whatever the name was then (`order_writes._numbered`).
    for column in (SalesOrderChange.from_value, SalesOrderChange.to_value):
        db.execute(
            update(SalesOrderChange)
            .where(
                SalesOrderChange.change == SalesOrderChangeKind.customer,
                column.startswith(f"#{customer.id} "),
            )
            .values({column: f"#{customer.id} {DELETED_NAME}"})
            .execution_options(synchronize_session=False)
        )
    needed = or_(
        exists().where(SalesOrder.customer_id == customer.id),
        exists().where(AuctionLot.buyer_customer_id == customer.id),
    )
    if not db.scalar(select(needed)):
        db.execute(
            delete(Customer)
            .where(Customer.id == customer.id)
            .execution_options(synchronize_session=False)
        )
        return
    customer.display_name = DELETED_NAME
    customer.contact_removed_at = now


def _settle(db: Session, customer: Customer, now: datetime) -> int:
    """Remove every detail no order needs any longer; how many orders still do."""
    done = _done_with(db, now)
    _release_orders(db, customer, done)
    _drop_unused_addresses(db, customer)
    needed = (
        db.scalar(
            select(func.count())
            .select_from(SalesOrder)
            .where(SalesOrder.customer_id == customer.id, ~done)
        )
        or 0
    )
    if not needed:
        _remove_name(db, customer, now)
    return needed


# --------------------------------------------------------------------------
# Deletion
# --------------------------------------------------------------------------


def _refuse_unsettled(db: Session, person: _Person) -> None:
    """Refuse while something is still being decided between buyer and shop."""
    user, customer = person.user, person.customer
    if user is not None and user.role is not UserRole.customer:
        raise ErasureRefused(
            "This sign-in is a manager's. Make it a customer first, then delete it."
        )
    if customer is None:
        return
    if customer.erased_at is not None:
        raise ErasureRefused("This customer's data is already deleted.")
    if customer.sales_venue_id is not None and customer.venue_username is None:
        raise ErasureRefused(
            "This is the platform's undisclosed buyer, which names no one."
        )
    mine = SalesOrder.customer_id == customer.id
    unfinished = list(
        db.scalars(
            select(SalesOrder.id)
            .join(
                SalesOrderStatus,
                SalesOrderStatus.id == SalesOrder.sales_order_status_id,
            )
            .where(mine, SalesOrderStatus.code.in_(sorted(OPEN_ORDER_STATUSES)))
            .order_by(SalesOrder.id)
        )
    )
    if unfinished:
        raise ErasureRefused(
            f"Order {_numbers(unfinished)} is not finished. The data can be "
            "deleted once it has shipped or been canceled."
        )
    held = list(
        db.scalars(
            select(SalesOrder.id)
            .join(Payment, Payment.sales_order_id == SalesOrder.id)
            .outerjoin(
                PaymentDispute,
                and_(
                    PaymentDispute.payment_id == Payment.id,
                    PaymentDispute.resolved_at.is_(None),
                ),
            )
            .where(
                mine,
                or_(
                    PaymentDispute.id.is_not(None),
                    and_(
                        Payment.status == PaymentStatus.created,
                        Payment.capture_pending_at.is_not(None),
                    ),
                ),
            )
            .distinct()
            .order_by(SalesOrder.id)
        )
    )
    if held:
        raise ErasureRefused(
            f"PayPal is still deciding a payment on order {_numbers(held)}. The "
            "data can be deleted once that is settled."
        )


def _numbers(ids: Iterable[int]) -> str:
    """Order numbers as text: `#4, #9`."""
    return ", ".join(f"#{i}" for i in ids)


def _load(db: Session, user_id: int | None, customer_id: int | None) -> _Person:
    """The person's rows, locked and freshly read; the one names the other.

    Their offers are locked first, then the sign-in, then the customer: an
    offer being accepted holds the offer while its order waits on the customer.
    """
    if customer_id is None:
        customer_id = db.scalar(select(Customer.id).where(Customer.user_id == user_id))
    db.scalars(
        select(BuyerOffer.id)
        .where(BuyerOffer.customer_id == customer_id)
        .order_by(BuyerOffer.id)
        .with_for_update()
    ).all()
    user = (
        None
        if user_id is None
        else db.get(User, user_id, with_for_update=True, populate_existing=True)
    )
    if customer_id is None:
        # Under the lock on the sign-in, no customer can be made for it now.
        customer_id = db.scalar(select(Customer.id).where(Customer.user_id == user_id))
    customer = (
        None
        if customer_id is None
        else db.get(Customer, customer_id, with_for_update=True, populate_existing=True)
    )
    if customer is None and user is None:
        raise ErasureRefused("This account's data is already deleted.")
    return _Person(user, customer)


def _tokens(db: Session, customer: Customer | None) -> set[str]:
    """The PayPal tokens of the customer's saved payment methods."""
    if customer is None:
        return set()
    return set(
        db.scalars(
            select(SavedPaymentMethod.paypal_token_id).where(
                SavedPaymentMethod.customer_id == customer.id
            )
        )
    )


def _forget_at_paypal(db: Session, person: _Person) -> set[str]:
    """Remove every saved method at PayPal, holding no lock; the tokens removed.

    A token PayPal no longer knows counts as removed, so a deletion that
    failed half way is simply asked for again.
    """
    tokens = _tokens(db, person.customer)
    # PayPal is called with no lock or transaction held.
    db.rollback()
    if tokens and not settings.payments_on:
        raise ErasureRefused(
            "Payments are not set up, so the saved payment methods cannot be "
            "removed at PayPal."
        )
    for token in sorted(tokens):
        paypal.client().delete_payment_token(token)
    return tokens


def _delete_belongings(db: Session, customer: Customer) -> None:
    """Delete the messages, offers and saved methods, and the PayPal references."""
    conversations = select(Conversation.id).where(
        Conversation.customer_id == customer.id
    )
    orders = select(SalesOrder.id).where(SalesOrder.customer_id == customer.id)
    for statement in (
        delete(Message).where(Message.conversation_id.in_(conversations)),
        delete(Conversation).where(Conversation.customer_id == customer.id),
        delete(BuyerOffer).where(BuyerOffer.customer_id == customer.id),
        delete(SavedPaymentMethod).where(SavedPaymentMethod.customer_id == customer.id),
        update(Payment)
        .where(Payment.sales_order_id.in_(orders))
        .values(paypal_token_id=None),
    ):
        db.execute(statement.execution_options(synchronize_session=False))
    # A card's hint is its last digits and stays with a kept order.
    _drop_hints(
        db,
        and_(
            Payment.sales_order_id.in_(orders),
            Payment.method.is_distinct_from(PaymentMethodKind.card),
        ),
    )


def erase(db: Session, *, user_id: int | None, customer_id: int | None) -> int:
    """Delete one person's data; how many orders keep their name for now.

    Named by their sign-in, their customer record, or both.

    Refused (`ErasureRefused`) while an order is unfinished or PayPal has a
    payment to decide. Saved payment methods are removed at PayPal first; a
    `PayPalError` there leaves everything here as it was. Commits.

    The owner is mailed the customer's number, never the name: a database
    restored from before today holds the person again, and that mail is what
    says to delete them again.
    """
    person = _load(db, user_id, customer_id)
    _refuse_unsettled(db, person)
    removed = _forget_at_paypal(db, person)

    # Again, under the lock: an order or a saved method may have landed.
    person = _load(db, user_id, customer_id)
    _refuse_unsettled(db, person)
    if _tokens(db, person.customer) - removed:
        raise ErasureRefused("A payment method was just saved. Try again.")

    now = utcnow()
    mail = _mail_to(person, erasing=True)
    if mail is not None:
        db.execute(
            delete(OutboundMail)
            .where(mail)
            .execution_options(synchronize_session=False)
        )
    kept = 0
    customer = person.customer
    number = None if customer is None else customer.id
    if customer is not None:
        _delete_belongings(db, customer)
        _forget_logins(db, person, customer)
        customer.user_id = None
        customer.email = None
        customer.phone = None
        customer.notes = None
        customer.paypal_customer_id = None
        customer.blocked_at = None
        # Both, or the row would pass for the platform's one undisclosed buyer,
        # and the platform's next sale to them would join this one.
        customer.venue_username = None
        customer.sales_venue_id = None
        customer.erased_at = now
        db.flush()
        kept = _settle(db, customer, now)
    if person.user is not None:
        db.flush()
        db.execute(
            delete(User)
            .where(User.id == person.user.id)
            .execution_options(synchronize_session=False)
        )
    who = (
        f"customer #{number}"
        if person.customer is not None
        else f"account #{user_id}, which had no customer record"
    )
    _tell_owner(db, who, kept)
    db.commit()
    db.expire_all()
    _log.info("deleted the data of %s; %s orders keep the name", who, kept)
    return kept


def _tell_owner(db: Session, who: str, kept: int) -> None:
    """Queue the owner's notice of a deletion, naming no one."""
    if not settings.shop_owner_email:
        return
    orders = (
        f"Their name and address stay on {kept} order(s) for the tax records, "
        f"and are removed {settings.shop_order_name_years} years after each.\n\n"
        if kept
        else ""
    )
    queue_mail(
        db,
        settings.shop_owner_email,
        f"Data deleted: {who}",
        f"The data of {who} was deleted.\n\n{orders}"
        "Keep this message. If you ever restore a database backup made before "
        f"it, delete the data of {who} again.\n",
    )


# --------------------------------------------------------------------------
# The daily sweep
# --------------------------------------------------------------------------


def sweep_once(db: Session, *, now: datetime) -> tuple[int, int]:
    """One pass; (customers whose last details went, mails deleted).

    Only a deleted customer's details are removed for their age: one who still
    has their account keeps it. Each customer is its own transaction, so one
    failure is logged and the sweep goes on.
    """
    ids = list(
        db.scalars(
            select(Customer.id)
            .where(
                Customer.erased_at.is_not(None), Customer.contact_removed_at.is_(None)
            )
            .order_by(Customer.id)
        )
    )
    db.rollback()
    cleared = 0
    for customer_id in ids:
        try:
            customer = db.get(
                Customer, customer_id, with_for_update=True, populate_existing=True
            )
            if customer is None:
                db.rollback()
                continue
            cleared += _settle(db, customer, now) == 0
            db.commit()
            db.expire_all()
        except Exception:
            db.rollback()
            _log.exception("data sweep: customer %s not cleared", customer_id)
    before = now - timedelta(days=settings.shop_mail_keep_days)
    old = db.scalars(
        delete(OutboundMail)
        .where(OutboundMail.created_at < before)
        .returning(OutboundMail.id)
        .execution_options(synchronize_session=False)
    ).all()
    db.commit()
    return cleared, len(old)


def _pass(provide: Callable[[], object]) -> None:
    """One sweep on its own session, at the real time."""
    with startup_session(provide) as db:
        cleared, mails = sweep_once(db, now=utcnow())
    if cleared or mails:
        _log.info("data sweep: %s customers cleared, %s mails deleted", cleared, mails)


async def run_sweeper(provide: Callable[[], object]) -> None:
    """Sweep ten minutes after start-up and then daily, until cancelled.

    A pass that fails (the database down, say) is logged and tried the next day.
    """
    await asyncio.sleep(FIRST_SWEEP_SECONDS)
    while True:
        try:
            await asyncio.to_thread(_pass, provide)
        except Exception:
            _log.exception("data sweep pass failed")
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
