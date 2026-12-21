# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The marketplace order check (`app.marketplaces.order_check`).

The spec's *The order check* and *A sale found on a marketplace*
(`docs/specs/marketplace-listings-design.md`), and the plan's Review Focus
1, 3 and 4. Etsy is `etsy_fake.FakeEtsy`; no request leaves the test.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from app import offering_writes
from app.config import settings
from app.main import app
from app.marketplaces import order_check, sealing, sync
from app.marketplaces.base import MarketplaceClient
from app.marketplaces.order_check import (
    CANCELLED_AFTER_RECORDED,
    CHECK_LOCK,
    CheckResult,
    check_once,
)
from app.models import (
    Customer,
    InventoryItem,
    Listing,
    ListingEndReason,
    ListingFormat,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    MarketplaceOrder,
    OutboundMail,
    SalesFeeKind,
    SalesOrder,
    SalesOrderFee,
    SalesOrderStatus,
    SalesVenue,
    SalesVenueKind,
    User,
)
from app.order_writes import Line, change_status, place_order
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.sales_venues import store_venue_id
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from tests.etsy_fake import (
    API_KEY,
    SHARED_SECRET,
    SHOP_ID,
    FakeEtsy,
    FakeListing,
    money,
)

ETSY_LISTING = 900000001
OWNER = "owner@example.com"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEtsy]:
    """Etsy keys, a sealing key and an owner to mail; routes talk to a fake Etsy."""
    monkeypatch.setattr(settings, "etsy_api_key", API_KEY)
    monkeypatch.setattr(settings, "etsy_shared_secret", SHARED_SECRET)
    monkeypatch.setattr(settings, "market_token_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "shop_owner_email", OWNER)
    etsy = FakeEtsy()
    app.dependency_overrides[marketplaces_router.etsy_transport] = lambda: (
        etsy.transport
    )
    yield etsy
    app.dependency_overrides.pop(marketplaces_router.etsy_transport, None)


@pytest.fixture
def etsy(db: Session, fake: FakeEtsy) -> SalesVenue:
    """Etsy, connected and signed in, with fee rates recorded for estimates."""
    venue = SalesVenue(
        code="etsy",
        name="Etsy",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
        commission_rate=Decimal("0.0650"),
        processing_rate=Decimal("0.0300"),
        processing_fixed=Decimal("0.25"),
        listing_fee=Decimal("0.20"),
    )
    db.add(venue)
    db.flush()
    db.add(
        MarketplaceConnection(
            sales_venue_id=venue.id,
            provider="etsy",
            is_enabled=True,
            signed_out=False,
            shop_id=str(SHOP_ID),
            shop_name="Fake shop",
            access_token_enc=sealing.seal(fake.access_token),
            refresh_token_enc=sealing.seal(fake.refresh_token),
            access_expires_at=datetime.now(UTC) + timedelta(hours=1),
            settings={
                "taxonomy_id": 3,
                "shipping_profile_id": 11,
                "return_policy_id": 21,
                "readiness_state_id": 31,
            },
        )
    )
    db.commit()
    return venue


@dataclass
class Rig:
    """The item offered on the store and on Etsy, and how to check."""

    db: Session
    fake: FakeEtsy
    connection_id: int
    store_listing: Listing
    etsy_listing: Listing

    def check(self) -> CheckResult:
        """One pass of the order check over the fake Etsy."""
        return check_once(
            lambda: nullcontext(self.db),
            self.connection_id,
            client_for=sync.clients_over(self.fake.transport),
            now=NOW,
        )


@pytest.fixture
def rig(
    db: Session, fake: FakeEtsy, etsy: SalesVenue, received_item: InventoryItem
) -> Rig:
    """The item active on the store and on Etsy, Etsy's copy already sent."""
    store = db.get_one(SalesVenue, store_venue_id(db))
    listings = []
    for venue in (store, etsy):
        listings.append(
            offering_writes.offer(
                db,
                item=received_item,
                venue=venue,
                listing_format=ListingFormat.fixed_price,
                price=Decimal("125.50"),
                title="1881-S Morgan Dollar",
                description="",
                external_id=None,
            )
        )
    in_store, on_etsy = listings
    on_etsy.external_id = str(ETSY_LISTING)
    on_etsy.sync_state = ListingSyncState.ok
    db.commit()
    fake.listings[ETSY_LISTING] = FakeListing(
        listing_id=ETSY_LISTING,
        fields={},
        price=Decimal("125.50"),
        quantity=1,
        state="active",
        readiness_state_id=31,
    )
    connection_id = db.scalar(
        select(MarketplaceConnection.id).where(
            MarketplaceConnection.sales_venue_id == etsy.id
        )
    )
    assert connection_id is not None
    return Rig(db, fake, connection_id, in_store, on_etsy)


def _receipt(receipt_id: int, updated: datetime, **changes: object) -> dict[str, Any]:
    """A paid ShopReceipt for the Etsy listing, in Etsy's field names."""
    receipt: dict[str, Any] = {
        "receipt_id": receipt_id,
        "status": "paid",
        "is_paid": True,
        "updated_timestamp": int(updated.timestamp()),
        "subtotal": money("125.50"),
        "total_shipping_cost": money("5.00"),
        "total_tax_cost": money("8.79"),
        "total_vat_cost": money("1.21"),
        "transactions": [{"listing_id": ETSY_LISTING, "quantity": 1}],
        "name": "Private Buyer",
        "buyer_email": "buyer@example.net",
        "first_line": "1 Private Lane",
    }
    receipt.update(changes)
    return receipt


def _orders(db: Session, external_id: str) -> list[SalesOrder]:
    """The ccweb orders recorded for this marketplace order number."""
    return list(
        db.scalars(
            select(SalesOrder).where(SalesOrder.external_order_id == external_id)
        ).all()
    )


def _seen(db: Session, external_id: str) -> MarketplaceOrder:
    """The order as the check kept it."""
    db.expire_all()
    found = db.scalar(
        select(MarketplaceOrder).where(
            MarketplaceOrder.external_order_id == external_id
        )
    )
    assert found is not None
    return found


def _mails(db: Session) -> list[OutboundMail]:
    """Everything queued for the owner."""
    return list(
        db.scalars(select(OutboundMail).where(OutboundMail.to_address == OWNER)).all()
    )


def _connection(db: Session, connection_id: int) -> MarketplaceConnection:
    """The connection as the database holds it now."""
    db.expire_all()
    return db.get_one(MarketplaceConnection, connection_id)


def _store_order(db: Session, rig: Rig, admin_user: User) -> SalesOrder:
    """A store order for the item's one unit, committed."""
    buyer = Customer(display_name="Walk-in Buyer", email=None)
    db.add(buyer)
    db.flush()
    order = place_order(
        db, buyer, [Line(listing_id=rig.store_listing.id, quantity=1)], admin_user
    )
    db.commit()
    return order


def test_paid_order_recorded_once_across_two_passes(rig: Rig) -> None:
    """Review Focus 4: a receipt read twice is one sale, with its money and no buyer."""
    db = rig.db
    rig.fake.add_receipt(_receipt(41, NOW - timedelta(minutes=5)))

    first = rig.check()
    second = rig.check()

    assert first == CheckResult(recorded=1, attention=0, retried=0, error=None)
    assert second.recorded == 0
    assert second.error is None
    [order] = _orders(db, "41")
    assert order.subtotal_amount == Decimal("125.50")
    assert order.shipping_amount == Decimal("5.00")
    assert order.total_amount == Decimal("130.50")
    assert order.tax_amount == Decimal("0.00")
    assert order.placed_by_id is None
    assert order.customer.venue_username is None
    fees = {
        code: (amount, note)
        for code, amount, note in db.execute(
            select(SalesFeeKind.code, SalesOrderFee.amount, SalesOrderFee.note)
            .join(SalesFeeKind, SalesFeeKind.id == SalesOrderFee.sales_fee_kind_id)
            .where(SalesOrderFee.sales_order_id == order.id)
        )
    }
    estimate = "estimate from Etsy's rates"
    assert fees == {
        "commission": (Decimal("8.16"), estimate),
        "processing": (Decimal("4.02"), estimate),
        "listing": (Decimal("0.20"), estimate),
    }
    seen = _seen(db, "41")
    assert seen.sales_order_id == order.id
    assert seen.listing_id == rig.etsy_listing.id
    assert seen.tax_amount == Decimal("10.00")
    assert seen.needs_attention is False
    assert _mails(db) == []
    connection = _connection(db, rig.connection_id)
    assert connection.orders_checked_until == NOW - timedelta(minutes=5)
    assert connection.last_checked_at == NOW
    assert connection.last_error is None
    # Nothing of the buyer's reached ccweb.
    for text in (seen.note or "", order.notes or "", order.customer.display_name):
        assert "Private" not in text
        assert "buyer@example.net" not in text


def test_order_for_item_with_pending_store_order_needs_attention(
    rig: Rig, admin_user: User
) -> None:
    """Review Focus 1: the store sold it first; not recorded, owner mailed once."""
    db = rig.db
    _store_order(db, rig, admin_user)
    rig.fake.add_receipt(_receipt(42, NOW - timedelta(minutes=5)))

    first = rig.check()
    second = rig.check()

    assert first.attention == 1
    assert first.recorded == 0
    assert second.attention == 0
    assert _orders(db, "42") == []
    seen = _seen(db, "42")
    assert seen.needs_attention is True
    assert seen.note == f"already sold through listing #{rig.store_listing.id}"
    assert seen.sales_order_id is None
    [mail] = _mails(db)
    assert "42" in mail.subject
    assert seen.note in mail.body
    assert "Private" not in mail.body


def test_already_sold_in_store_refusal_needs_attention_mailed_once(
    rig: Rig, admin_user: User
) -> None:
    """`record_sale`'s `SaleAlreadySoldInStore` goes to Needs attention, mailed once."""
    db = rig.db
    order = _store_order(db, rig, admin_user)
    for step in ("paid", "packed", "shipped"):
        change_status(db, order.id, step, admin_user)
        db.commit()
    # As if Etsy's copy had been put back to 1 by hand: the pre-check passes
    # and `record_sale` itself refuses.
    listing = db.get_one(Listing, rig.etsy_listing.id)
    listing.quantity_available = 1
    db.commit()
    rig.fake.add_receipt(_receipt(43, NOW - timedelta(minutes=5)))

    first = rig.check()
    second = rig.check()

    assert (first.attention, second.attention) == (1, 0)
    assert _orders(db, "43") == []
    seen = _seen(db, "43")
    assert seen.needs_attention is True
    assert seen.note == f"already sold through listing #{rig.store_listing.id}"
    assert len(_mails(db)) == 1


def test_cancelled_after_recorded_needs_attention(rig: Rig) -> None:
    """A recorded sale cancelled on Etsy: flagged and mailed once, never reversed."""
    db = rig.db
    rig.fake.add_receipt(_receipt(44, NOW - timedelta(minutes=10)))
    assert rig.check().recorded == 1
    rig.fake.receipts[0].update(
        status="canceled",
        updated_timestamp=int((NOW - timedelta(minutes=2)).timestamp()),
    )

    flagged = rig.check()
    again = rig.check()

    assert (flagged.attention, again.attention) == (1, 0)
    [order] = _orders(db, "44")
    assert db.get_one(SalesOrderStatus, order.sales_order_status_id).code == "paid"
    seen = _seen(db, "44")
    assert seen.needs_attention is True
    assert seen.note == CANCELLED_AFTER_RECORDED
    assert seen.external_status == "canceled"
    assert len(_mails(db)) == 1


def test_refunded_before_recorded_is_kept_not_recorded(rig: Rig) -> None:
    """A receipt fully refunded before ccweb saw it: kept, never recorded, no mail."""
    db = rig.db
    rig.fake.add_receipt(
        _receipt(45, NOW - timedelta(minutes=5), status="fully refunded")
    )

    result = rig.check()

    assert result == CheckResult(error=None)
    assert _orders(db, "45") == []
    seen = _seen(db, "45")
    assert seen.needs_attention is False
    assert seen.sales_order_id is None
    assert _mails(db) == []
    assert db.get_one(Listing, rig.etsy_listing.id).status is ListingStatus.active


def test_unknown_listing_ignored(rig: Rig) -> None:
    """A receipt for a listing the owner made by hand on Etsy is not stored."""
    db = rig.db
    rig.fake.add_receipt(
        _receipt(46, NOW - timedelta(minutes=5), transactions=[{"listing_id": 123}])
    )

    result = rig.check()

    assert result == CheckResult(error=None)
    assert _orders(db, "46") == []
    db.expire_all()
    assert db.scalars(select(MarketplaceOrder)).all() == []
    assert _mails(db) == []
    # Still read past: the next check starts after it.
    connection = _connection(db, rig.connection_id)
    assert connection.orders_checked_until == NOW - timedelta(minutes=5)


def test_signed_out_connection_skipped_no_exception(rig: Rig) -> None:
    """Review Focus 3: a refused refresh signs it out; the next pass calls nothing."""
    db = rig.db
    fake = rig.fake
    connection = db.get_one(MarketplaceConnection, rig.connection_id)
    connection.access_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    fake.refuse_refresh = True
    fake.add_receipt(_receipt(47, NOW - timedelta(minutes=5)))

    refused = rig.check()
    calls = len(fake.requests)
    skipped = rig.check()

    assert refused.error is not None
    assert skipped.error is not None
    assert "signed out" in skipped.error
    assert len(fake.requests) == calls
    connection = _connection(db, rig.connection_id)
    assert connection.signed_out is True
    assert connection.last_error is not None
    for token in (fake.access_token, fake.refresh_token):
        assert token not in connection.last_error
    assert _orders(db, "47") == []


def test_sale_ends_store_listing_sold_and_visible(rig: Rig, client: TestClient) -> None:
    """The Etsy sale ends the store listing as sold; its page stays up."""
    db = rig.db
    rig.fake.add_receipt(_receipt(48, NOW - timedelta(minutes=5)))

    assert rig.check().recorded == 1

    db.expire_all()
    in_store = db.get_one(Listing, rig.store_listing.id)
    on_etsy = db.get_one(Listing, rig.etsy_listing.id)
    assert in_store.status is ListingStatus.ended
    assert in_store.end_reason is ListingEndReason.sold
    assert on_etsy.status is ListingStatus.ended
    assert on_etsy.end_reason is ListingEndReason.sold
    page = client.get(f"/api/catalog/{in_store.id}")
    assert page.status_code == 200, page.text


def test_rate_limited_ends_pass(rig: Rig) -> None:
    """A 429 ends the pass: nothing handled, nothing advanced; the next one reads it."""
    db = rig.db
    rig.fake.add_receipt(_receipt(49, NOW - timedelta(minutes=5)))
    rig.fake.rate_limit_next(30)

    limited = rig.check()

    assert limited.error is not None
    assert limited.recorded == 0
    assert _orders(db, "49") == []
    connection = _connection(db, rig.connection_id)
    assert connection.orders_checked_until is None
    assert connection.last_error == limited.error

    assert rig.check().recorded == 1
    assert _connection(db, rig.connection_id).last_error is None


def test_pending_listings_retried(rig: Rig) -> None:
    """A pass first sends the connection's pending listings."""
    db = rig.db
    listing = db.get_one(Listing, rig.etsy_listing.id)
    listing.price = Decimal("130.00")
    listing.sync_state = ListingSyncState.pending
    db.commit()

    result = rig.check()

    assert result.retried == 1
    assert rig.fake.listings[ETSY_LISTING].price == Decimal("130.00")
    db.expire_all()
    assert db.get_one(Listing, listing.id).sync_state is ListingSyncState.ok


def test_unexpected_failure_contained_by_the_loop(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """One connection's surprise is stored safely and never escapes the pass."""
    db = rig.db

    def broken(_transport: object) -> sync.ClientFor:
        """Clients that fail as no marketplace error does."""

        def client_for(connection: MarketplaceConnection) -> MarketplaceClient:
            """Fail unexpectedly."""
            raise RuntimeError("surprise")

        return client_for

    monkeypatch.setattr(order_check.sync, "clients_over", broken)

    order_check._pass(lambda: db)

    connection = _connection(db, rig.connection_id)
    assert connection.last_error is not None
    assert "server log" in connection.last_error
    assert rig.fake.access_token not in caplog.text


# --- Check now -------------------------------------------------------------------


def test_check_now_route(
    rig: Rig, client: TestClient, admin_headers: dict[str, str]
) -> None:
    """A manager's Check now runs one pass and answers its result."""
    rig.fake.add_receipt(_receipt(50, NOW - timedelta(minutes=5)))

    response = client.post(
        f"/api/marketplaces/{rig.connection_id}/check", headers=admin_headers
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "recorded": 1,
        "attention": 0,
        "retried": 0,
        "error": None,
    }
    assert len(_orders(rig.db, "50")) == 1


def test_check_now_refused_to_a_customer(
    rig: Rig, client: TestClient, customer_headers: dict[str, str]
) -> None:
    """Check now is the manager's alone."""
    response = client.post(
        f"/api/marketplaces/{rig.connection_id}/check", headers=customer_headers
    )

    assert response.status_code == 403


def test_check_now_while_a_check_runs(
    rig: Rig, client: TestClient, admin_headers: dict[str, str], engine: Engine
) -> None:
    """A check already under way holds the lock: 409, and nothing is read."""
    rig.fake.add_receipt(_receipt(51, NOW - timedelta(minutes=5)))
    with engine.connect() as other:
        assert other.scalar(
            select(func.pg_try_advisory_lock(CHECK_LOCK, rig.connection_id))
        )
        try:
            response = client.post(
                f"/api/marketplaces/{rig.connection_id}/check", headers=admin_headers
            )
        finally:
            other.scalar(select(func.pg_advisory_unlock(CHECK_LOCK, rig.connection_id)))

    assert response.status_code == 409
    assert response.json()["detail"] == "A check is already running"
    assert _orders(rig.db, "51") == []
