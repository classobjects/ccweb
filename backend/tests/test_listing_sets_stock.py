# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A store sale holds the item on every platform; a cancellation frees it.

The spec's *Sold everywhere, pages kept*, its store half
(`docs/specs/marketplace-listings-design.md`): checkout takes the store
listing to quantity 0, and at that moment every other listing in the item's
set drops to 0 too, each connected one marked to be told. `return_stock`
brings them back to 1 together. A pending store order counts as sold for
every other site, so a marketplace sale recorded meanwhile is refused.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from app import offering_writes
from app.models import (
    Customer,
    InventoryItem,
    Listing,
    ListingFormat,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    SalesLot,
    SalesLotStatus,
    SalesOrder,
    SalesVenue,
    SalesVenueKind,
    User,
)
from app.order_writes import (
    Line,
    change_status,
    orders_holding_stock,
    place_order,
    return_stock,
)
from app.references import require_code
from app.sales_venues import store_venue_id
from app.sales_writes import (
    SaleAlreadySoldInStore,
    SaleHeldByStoreOrder,
    SaleRefused,
    record_sale,
)
from sqlalchemy.orm import Session


@pytest.fixture
def etsy(db: Session) -> SalesVenue:
    """Etsy, connected: enabled and signed in."""
    venue = SalesVenue(
        code="etsy",
        name="Etsy",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
    )
    db.add(venue)
    db.flush()
    db.add(
        MarketplaceConnection(
            sales_venue_id=venue.id, provider="etsy", is_enabled=True, signed_out=False
        )
    )
    db.flush()
    return venue


@pytest.fixture
def store(db: Session) -> SalesVenue:
    """The web store."""
    venue = db.get(SalesVenue, store_venue_id(db))
    assert venue is not None
    return venue


@pytest.fixture
def buyer(db: Session) -> Customer:
    """A customer with no account, to place store orders for."""
    customer = Customer(display_name="Walk-in Buyer", email=None)
    db.add(customer)
    db.flush()
    return customer


def _offer(db: Session, item: InventoryItem, venue: SalesVenue) -> Listing:
    """Offer one item at a fixed price on one platform."""
    return offering_writes.offer(
        db,
        item=item,
        venue=venue,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("100.00"),
        title="1881-S Morgan Dollar",
        description="",
        external_id=None,
    )


def _on_store_and_etsy(
    db: Session, item: InventoryItem, store: SalesVenue, etsy: SalesVenue
) -> tuple[Listing, Listing]:
    """The item active on both, the Etsy listing already heard by Etsy."""
    in_store = _offer(db, item, store)
    on_etsy = _offer(db, item, etsy)
    # As if the send after the offer had run: whatever is pending afterwards
    # was marked by the code under test, not left over from the offer.
    on_etsy.sync_state = ListingSyncState.ok
    db.flush()
    return in_store, on_etsy


def _checkout(
    db: Session, listing: Listing, buyer: Customer, admin_user: User
) -> SalesOrder:
    """A store order for the listing's one unit, placed and flushed."""
    order = place_order(
        db, buyer, [Line(listing_id=listing.id, quantity=1)], admin_user
    )
    db.flush()
    return order


def test_checkout_zeroes_etsy_listing(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    buyer: Customer,
    admin_user: User,
) -> None:
    """The Etsy listing stays active at quantity 0, marked to be told."""
    in_store, on_etsy = _on_store_and_etsy(db, received_item, store, etsy)

    _checkout(db, in_store, buyer, admin_user)
    db.expire_all()

    assert in_store.status is ListingStatus.active
    assert in_store.quantity_available == 0
    assert in_store.sync_state is None
    assert on_etsy.status is ListingStatus.active
    assert on_etsy.quantity_available == 0
    assert on_etsy.sync_state is ListingSyncState.pending
    assert received_item.disposition.code == "sold"


def test_cancel_restores_etsy_listing(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    buyer: Customer,
    admin_user: User,
) -> None:
    """`return_stock` brings the set back to 1 together, marketplaces included."""
    in_store, on_etsy = _on_store_and_etsy(db, received_item, store, etsy)
    order = _checkout(db, in_store, buyer, admin_user)
    on_etsy.sync_state = ListingSyncState.ok  # the zero was sent
    db.flush()

    return_stock(db, order)
    db.flush()
    db.expire_all()

    assert in_store.quantity_available == 1
    assert in_store.sync_state is None
    assert on_etsy.status is ListingStatus.active
    assert on_etsy.quantity_available == 1
    assert on_etsy.sync_state is ListingSyncState.pending
    assert received_item.disposition.code == "listed"


def test_lot_store_sale_unaffected(
    db: Session,
    lot_of_three: SalesLot,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    buyer: Customer,
    admin_user: User,
) -> None:
    """A lot's checkout ends the lot as before and reaches no other listing."""
    lot_listing = offering_writes.offer(
        db,
        lot=lot_of_three,
        venue=store,
        listing_format=ListingFormat.fixed_price,
        price=Decimal("1000.00"),
        title="Three Morgan Dollars",
        description="",
        external_id=None,
    )
    other_store, other_etsy = _on_store_and_etsy(db, received_item, store, etsy)

    _checkout(db, lot_listing, buyer, admin_user)
    db.expire_all()

    assert lot_listing.status is ListingStatus.ended
    assert lot_of_three.status is SalesLotStatus.sold
    assert other_store.quantity_available == 1
    assert other_etsy.quantity_available == 1
    assert other_etsy.sync_state is ListingSyncState.ok


def test_record_sale_refused_while_store_order_open(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    buyer: Customer,
    admin_user: User,
) -> None:
    """First sale wins: the store order came first, so the Etsy sale is refused.

    Refused as `SaleHeldByStoreOrder`, a `SaleRefused` (409), naming the
    order, before anything is written.
    """
    in_store, on_etsy = _on_store_and_etsy(db, received_item, store, etsy)
    order = _checkout(db, in_store, buyer, admin_user)
    db.commit()

    with pytest.raises(SaleHeldByStoreOrder) as refused:
        record_sale(
            db,
            on_etsy,
            price=Decimal("100.00"),
            buyer_username="etsyfan",
            external_order_id="ETSY-1",
            fees=[],
            recorded_by=admin_user,
        )
    db.rollback()

    assert isinstance(refused.value, SaleRefused)
    assert f"#{order.id}" in str(refused.value)
    assert on_etsy.status is ListingStatus.active
    assert in_store.status is ListingStatus.active
    assert (
        db.query(SalesOrder).filter(SalesOrder.external_order_id == "ETSY-1").count()
        == 0
    )


def _record_etsy_sale(db: Session, on_etsy: Listing, admin_user: User) -> SalesOrder:
    """Record the Etsy listing as sold, as the order check will."""
    return record_sale(
        db,
        on_etsy,
        price=Decimal("100.00"),
        buyer_username="etsyfan",
        external_order_id="ETSY-1",
        fees=[],
        recorded_by=admin_user,
    )


def test_record_sale_refused_after_store_order_shipped(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    buyer: Customer,
    admin_user: User,
) -> None:
    """A shipped store order holds nothing, but the coin is gone: still refused.

    `SaleAlreadySoldInStore`, a `SaleHeldByStoreOrder`, raised before any
    write and without rolling the caller's session back: a row the caller
    flushed beforehand is still there afterwards.
    """
    in_store, on_etsy = _on_store_and_etsy(db, received_item, store, etsy)
    order = _checkout(db, in_store, buyer, admin_user)
    db.commit()
    for step in ("paid", "packed", "shipped"):
        change_status(db, order.id, step, admin_user)
        db.commit()
    assert orders_holding_stock(db, in_store.id) == []
    callers_row = Customer(display_name="Caller's own row", email=None)
    db.add(callers_row)
    db.flush()

    with pytest.raises(SaleAlreadySoldInStore) as refused:
        _record_etsy_sale(db, on_etsy, admin_user)

    assert isinstance(refused.value, SaleHeldByStoreOrder)
    assert f"#{order.id}" in str(refused.value)
    assert db.in_transaction()
    assert db.get(Customer, callers_row.id) is callers_row
    assert on_etsy.status is ListingStatus.active
    assert (
        db.query(SalesOrder).filter(SalesOrder.external_order_id == "ETSY-1").count()
        == 0
    )


def test_store_quantity_zero_by_hand_does_not_refuse_a_sale(
    db: Session,
    received_item: InventoryItem,
    store: SalesVenue,
    etsy: SalesVenue,
    admin_user: User,
) -> None:
    """A store listing set to 0 with no store order sold nothing: the sale stands."""
    in_store, on_etsy = _on_store_and_etsy(db, received_item, store, etsy)
    in_store.quantity_available = 0
    db.flush()

    order = _record_etsy_sale(db, on_etsy, admin_user)

    assert order.external_order_id == "ETSY-1"
    assert on_etsy.status is ListingStatus.ended
