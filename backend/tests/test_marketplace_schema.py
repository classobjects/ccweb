# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace connections, orders, a listing's end reason, claims per platform.

The suite's own database is built from the models, so the migration is
exercised twice: `backfill_end_reason`, imported from its module, runs here
on listings built through `offering_writes`; and `test_migrations.py` holds
the migrated schema against the models (`test_migrations_match_models`),
which covers the tables, columns and both claim indexes.
"""

from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest
from app import offering_writes
from app.models import (
    ClaimState,
    InventoryItem,
    Listing,
    ListingEndReason,
    ListingFormat,
    ListingStatus,
    ListingStatusHistory,
    MarketplaceConnection,
    MarketplaceOrder,
    OfferClaim,
    SalesVenue,
)
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.builders import ItemFactory

_MIGRATION = next(
    (Path(__file__).resolve().parents[1] / "alembic" / "versions").glob(
        "*_marketplace_listings.py"
    )
)


def _backfill(db: Session) -> None:
    """Run the migration's own `backfill_end_reason` on the test connection."""
    spec = importlib.util.spec_from_file_location("marketplace_revision", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.backfill_end_reason(db.connection())
    db.expire_all()


def _offer(db: Session, item: InventoryItem, venue: SalesVenue) -> Listing:
    """An item offered on `venue` through the one writer of listings."""
    return offering_writes.offer(
        db,
        item=item,
        venue=venue,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("10.00"),
        title="",
        description="",
        external_id=None,
        quantity=1,
    )


def _second_listing(db: Session, first: Listing, venue: SalesVenue) -> Listing:
    """A listing and active claim written around `offering_writes`.

    Its rules refuse a second platform (a later task changes that); this
    tests only the database.
    """
    second = Listing(
        inventory_item_id=first.inventory_item_id,
        price=Decimal("10.00"),
        currency_id=first.currency_id,
        sales_venue_id=venue.id,
    )
    db.add(second)
    db.flush()
    db.add(
        OfferClaim(
            inventory_item_id=first.inventory_item_id,
            listing_id=second.id,
            sales_venue_id=venue.id,
            state=ClaimState.active,
        )
    )
    return second


def _connection(db: Session, venue: SalesVenue) -> MarketplaceConnection:
    """A connection for `venue`, as a fresh install would hold it."""
    connection = MarketplaceConnection(sales_venue_id=venue.id, provider="etsy")
    db.add(connection)
    db.flush()
    return connection


def test_end_reason_backfill(
    db: Session,
    make_item: ItemFactory,
    ebay_venue: SalesVenue,
    whatnot_venue: SalesVenue,
) -> None:
    """Sold where the last note says so, withdrawn otherwise, active stays null."""
    sold = _offer(db, make_item(), ebay_venue)
    offering_writes.end_offer(db, sold, sold=True)
    withdrawn = _offer(db, make_item(), ebay_venue)
    offering_writes.end_offer(db, withdrawn)
    through = _offer(db, make_item(), whatnot_venue)
    offering_writes.end_offer(db, through)
    db.execute(
        update(ListingStatusHistory)
        .where(
            ListingStatusHistory.listing_id == through.id,
            ListingStatusHistory.to_status == ListingStatus.ended,
        )
        .values(note="ended: sold through listing #1")
    )
    active = _offer(db, make_item(), whatnot_venue)

    _backfill(db)

    reasons = {
        listing.id: listing.end_reason
        for listing in db.scalars(
            select(Listing).where(
                Listing.id.in_([sold.id, withdrawn.id, through.id, active.id])
            )
        )
    }
    assert reasons == {
        sold.id: ListingEndReason.sold,
        withdrawn.id: ListingEndReason.withdrawn,
        through.id: ListingEndReason.sold,
        active.id: None,
    }


def test_two_active_claims_on_two_venues_allowed(
    db: Session,
    make_item: ItemFactory,
    ebay_venue: SalesVenue,
    whatnot_venue: SalesVenue,
) -> None:
    """One item may be held on two platforms at once: the stock is sold in both."""
    item = make_item()
    first = _offer(db, item, ebay_venue)
    second = _second_listing(db, first, whatnot_venue)
    db.flush()

    claims = db.scalars(
        select(OfferClaim).where(OfferClaim.inventory_item_id == item.id)
    ).all()

    assert {claim.listing_id for claim in claims} == {first.id, second.id}
    assert {claim.state for claim in claims} == {ClaimState.active}
    assert {claim.sales_venue_id for claim in claims} == {
        ebay_venue.id,
        whatnot_venue.id,
    }


def test_two_active_claims_same_venue_refused(
    db: Session, make_item: ItemFactory, ebay_venue: SalesVenue
) -> None:
    """On one platform an item is still offered once: the database says so."""
    item = make_item()
    first = _offer(db, item, ebay_venue)
    _second_listing(db, first, ebay_venue)

    with pytest.raises(IntegrityError, match="uq_offer_claim_active_venue"):
        db.flush()


def test_marketplace_order_unique_per_connection(
    db: Session, ebay_venue: SalesVenue, whatnot_venue: SalesVenue
) -> None:
    """The platform's order number is kept once per connection, not once overall."""
    mine = _connection(db, ebay_venue)
    other = _connection(db, whatnot_venue)
    db.add(
        MarketplaceOrder(
            connection_id=mine.id, external_order_id="1001", external_status="paid"
        )
    )
    db.add(
        MarketplaceOrder(
            connection_id=other.id, external_order_id="1001", external_status="paid"
        )
    )
    db.flush()  # the same number on another connection is fine

    db.add(
        MarketplaceOrder(
            connection_id=mine.id, external_order_id="1001", external_status="paid"
        )
    )
    with pytest.raises(IntegrityError, match="uq_marketplace_order_connection"):
        db.flush()


def test_a_connection_starts_disabled_and_signed_out(
    db: Session, ebay_venue: SalesVenue
) -> None:
    """The column defaults: nothing is sent or read until the owner signs in."""
    connection = _connection(db, ebay_venue)
    db.refresh(connection)

    assert connection.is_enabled is False
    assert connection.signed_out is True
    assert connection.settings == {}
    assert connection.refresh_token_enc is None


def test_a_venue_has_one_connection(db: Session, ebay_venue: SalesVenue) -> None:
    """`sales_venue_id` is unique."""
    _connection(db, ebay_venue)
    db.add(MarketplaceConnection(sales_venue_id=ebay_venue.id, provider="etsy"))

    with pytest.raises(IntegrityError):
        db.flush()
