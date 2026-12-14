# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer-offer tables: what the database refuses."""

from __future__ import annotations

import pytest
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    Conversation,
    Customer,
    ListingFormat,
    Message,
    SalesOrder,
    SalesOrderStatus,
)
from app.sales_venues import store_venue_id
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.conftest import build_listing


def _refused(db: Session, row: object, constraint: str) -> None:
    """Assert the database refuses `row` by `constraint`, leaving the session usable."""
    savepoint = db.begin_nested()
    db.add(row)
    with pytest.raises(IntegrityError, match=constraint):
        db.flush()
    savepoint.rollback()


def _customer(db: Session) -> Customer:
    """A customer row, flushed."""
    customer = Customer(display_name="Buyer")
    db.add(customer)
    db.flush()
    return customer


def test_one_open_offer_per_buyer_and_listing(db: Session) -> None:
    listing = build_listing(db)
    customer = _customer(db)
    first = BuyerOffer(listing_id=listing.id, customer_id=customer.id)
    db.add(first)
    db.flush()

    _refused(
        db,
        BuyerOffer(listing_id=listing.id, customer_id=customer.id),
        "uq_buyer_offer_open",
    )

    first.status = BuyerOfferStatus.declined
    db.flush()
    again = BuyerOffer(listing_id=listing.id, customer_id=customer.id)
    db.add(again)
    db.flush()
    assert again.status is BuyerOfferStatus.open
    assert again.charge_attempts == 0
    assert again.steps == []


def test_another_buyer_may_offer_on_the_same_listing(db: Session) -> None:
    listing = build_listing(db)
    db.add(BuyerOffer(listing_id=listing.id, customer_id=_customer(db).id))
    db.add(BuyerOffer(listing_id=listing.id, customer_id=_customer(db).id))
    db.flush()


def test_only_a_fixed_price_listing_accepts_offers(db: Session) -> None:
    fixed = build_listing(db, accepts_offers=True)
    db.flush()
    assert fixed.accepts_offers is True
    assert build_listing(db).accepts_offers is False

    auction = build_listing(db, format=ListingFormat.auction)
    auction.accepts_offers = True
    with pytest.raises(IntegrityError, match="ck_listing_accepts_offers"):
        db.flush()
    db.rollback()


def test_a_message_names_an_order_or_an_offer_not_both(db: Session) -> None:
    listing = build_listing(db)
    customer = _customer(db)
    offer = BuyerOffer(listing_id=listing.id, customer_id=customer.id)
    conversation = Conversation(customer_id=customer.id)
    db.add_all([offer, conversation])
    db.flush()

    db.add(
        Message(
            conversation_id=conversation.id,
            from_owner=True,
            body="About your offer",
            buyer_offer_id=offer.id,
        )
    )
    db.flush()
    pending = db.execute(
        select(SalesOrderStatus.id).where(SalesOrderStatus.code == "pending")
    ).scalar_one()
    order = SalesOrder(
        customer_id=customer.id,
        sales_venue_id=store_venue_id(db),
        sales_order_status_id=pending,
    )
    db.add(order)
    db.flush()
    _refused(
        db,
        Message(
            conversation_id=conversation.id,
            from_owner=True,
            body="Both",
            buyer_offer_id=offer.id,
            sales_order_id=order.id,
        ),
        "ck_message_one_subject",
    )
