# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Etsy's events (`app.marketplaces.events`, `POST /api/marketplaces/etsy/events`).

The spec's *Events* (`docs/specs/marketplace-listings-design.md`). Etsy is
`etsy_fake.FakeEtsy`; every event is signed here, as Etsy signs, with a
known `whsec_` secret. No request leaves the test.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from app import offering_writes
from app.config import settings
from app.main import app
from app.marketplaces import events, order_check, sealing, sync
from app.models import (
    InventoryItem,
    Listing,
    ListingEndReason,
    ListingFormat,
    ListingStatus,
    ListingStatusHistory,
    ListingSyncState,
    MarketplaceConnection,
    SalesOrder,
    SalesVenue,
    SalesVenueKind,
)
from app.references import require_code
from app.routers import marketplaces as marketplaces_router
from app.sales_venues import store_venue_id
from cryptography.fernet import Fernet
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.etsy_fake import (
    API_KEY,
    SHARED_SECRET,
    SHOP_ID,
    FakeEtsy,
    FakeListing,
    money,
)

URL = "/api/marketplaces/etsy/events"
KEY = b"0123456789abcdef0123456789abcdef"
SECRET = "whsec_" + base64.b64encode(KEY).decode()
ETSY_LISTING = 900000002
RECEIPTS = "getShopReceipts"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEtsy]:
    """Etsy's keys, a sealing key and the events secret; routes reach a fake Etsy."""
    monkeypatch.setattr(settings, "etsy_api_key", API_KEY)
    monkeypatch.setattr(settings, "etsy_shared_secret", SHARED_SECRET)
    monkeypatch.setattr(settings, "etsy_webhook_secret", SECRET)
    monkeypatch.setattr(settings, "market_token_key", Fernet.generate_key().decode())
    etsy = FakeEtsy()
    app.dependency_overrides[marketplaces_router.market_transport] = lambda: (
        etsy.transport
    )
    yield etsy
    app.dependency_overrides.pop(marketplaces_router.market_transport, None)


@dataclass
class Rig:
    """The item on the store and on Etsy, the Etsy copy already sent."""

    db: Session
    fake: FakeEtsy
    connection_id: int
    store_listing: Listing
    etsy_listing: Listing


@pytest.fixture
def rig(db: Session, fake: FakeEtsy, received_item: InventoryItem) -> Rig:
    """Etsy connected, enabled and signed in; the item offered on both."""
    venue = SalesVenue(
        code="etsy",
        name="Etsy",
        sales_venue_kind_id=require_code(db, SalesVenueKind, "marketplace", "kind"),
    )
    db.add(venue)
    db.flush()
    connection = MarketplaceConnection(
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
            "categories": {"coin": 3},
            "shipping_profile_id": 11,
            "return_policy_id": 21,
            "readiness_state_id": 31,
        },
    )
    db.add(connection)
    db.flush()
    store = db.get_one(SalesVenue, store_venue_id(db))
    in_store, on_etsy = (
        offering_writes.offer(
            db,
            item=received_item,
            venue=where,
            listing_format=ListingFormat.fixed_price,
            price=Decimal("125.50"),
            title="1881-S Morgan Dollar",
            description="",
            external_id=None,
        )
        for where in (store, venue)
    )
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
    return Rig(db, fake, connection.id, in_store, on_etsy)


def _receipt(receipt_id: int) -> dict[str, Any]:
    """A paid ShopReceipt for the Etsy listing, changed a minute ago."""
    return {
        "receipt_id": receipt_id,
        "status": "paid",
        "is_paid": True,
        "updated_timestamp": int(time.time()) - 60,
        "subtotal": money("125.50"),
        "total_shipping_cost": money("5.00"),
        "total_tax_cost": money("0.00"),
        "total_vat_cost": money("0.00"),
        "transactions": [{"listing_id": ETSY_LISTING, "quantity": 1}],
    }


def _order_event(receipt_id: int, shop: object = None) -> dict[str, Any]:
    """Etsy's `order.paid` for a receipt, the shop id quoted as Etsy shows it."""
    shop_id = str(SHOP_ID) if shop is None else shop
    return {
        "event_type": "order.paid",
        "resource_url": (
            f"https://openapi.etsy.com/v3/application/shops/{shop_id}"
            f"/receipts/{receipt_id}"
        ),
        "shop_id": shop_id,
    }


def _listing_event(kind: str, listing_id: int = ETSY_LISTING) -> dict[str, Any]:
    """A listing event for the shop."""
    return {
        "event_type": kind,
        "resource_url": f"https://openapi.etsy.com/v3/application/listings/{listing_id}",
        "shop_id": SHOP_ID,
        "listing_id": listing_id,
    }


def _signature(body: bytes, webhook_id: str, timestamp: str) -> str:
    """The base64 HMAC-SHA256 Etsy sends for this delivery."""
    signed = f"{webhook_id}.{timestamp}.".encode() + body
    return base64.b64encode(hmac.new(KEY, signed, hashlib.sha256).digest()).decode()


def _headers(
    body: bytes, *, age: int = 0, signature: str | None = None
) -> dict[str, str]:
    """The three signing headers for `body`, sent `age` seconds ago."""
    webhook_id = "msg_2Kx9"
    timestamp = str(int(time.time()) - age)
    return {
        "content-type": "application/json",
        "webhook-id": webhook_id,
        "webhook-timestamp": timestamp,
        "webhook-signature": signature
        if signature is not None
        else "v1," + _signature(body, webhook_id, timestamp),
    }


def _post(client: TestClient, event: dict[str, Any]) -> httpx.Response:
    """Deliver `event`, signed, as Etsy would."""
    body = json.dumps(event).encode()
    return client.post(URL, content=body, headers=_headers(body))


def _sales(db: Session) -> list[SalesOrder]:
    """Every sale recorded for an Etsy receipt in these tests."""
    db.expire_all()
    return list(
        db.scalars(
            select(SalesOrder).where(SalesOrder.external_order_id.is_not(None))
        ).all()
    )


@pytest.fixture
def handled(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The events handed to `events.handle`, which then does nothing."""
    seen: list[dict[str, Any]] = []

    def record(_bind: object, event: dict[str, Any], _client_for: object) -> None:
        """Keep the event."""
        seen.append(event)

    monkeypatch.setattr(events, "handle", record)
    return seen


# --- checking the delivery -----------------------------------------------------


@pytest.mark.parametrize("form", ["bare", "v1", "several"])
def test_valid_signature_accepted(
    rig: Rig, client: TestClient, handled: list[dict[str, Any]], form: str
) -> None:
    """One entry, bare or `v1,`, or several with one right: the event is taken."""
    body = json.dumps(_listing_event("listing.updated")).encode()
    headers = _headers(body)
    right = headers["webhook-signature"].removeprefix("v1,")
    wrong = base64.b64encode(b"x" * 32).decode()
    headers["webhook-signature"] = {
        "bare": right,
        "v1": f"v1,{right}",
        "several": f"v1,{wrong} v1a,{right}x v1,{right}",
    }[form]

    response = client.post(URL, content=body, headers=headers)

    assert response.status_code == 200, response.text
    assert handled == [json.loads(body)]


@pytest.mark.parametrize("fault", ["wrong", "missing", "stale", "future"])
def test_unverified_delivery_refused(
    rig: Rig,
    client: TestClient,
    handled: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
    fault: str,
) -> None:
    """A wrong signature, missing headers, or 301 s old or ahead: 401, nothing run."""
    body = json.dumps(_order_event(71)).encode()
    if fault == "wrong":
        headers = _headers(body)
        headers["webhook-signature"] = "v1," + _signature(b"{}", "msg_2Kx9", "1")
    elif fault == "missing":
        headers = {"content-type": "application/json"}
    elif fault == "stale":
        headers = _headers(body, age=301)
    else:
        headers = _headers(body, age=-301)

    response = client.post(URL, content=body, headers=headers)

    assert response.status_code == 401
    assert handled == []
    assert rig.fake.requests == []
    assert "receipts/71" not in caplog.text
    for value in headers.values():
        if value != "application/json":
            assert value not in caplog.text


def test_timestamp_within_five_minutes_accepted(
    rig: Rig, client: TestClient, handled: list[dict[str, Any]]
) -> None:
    """299 s old is inside the tolerance."""
    body = json.dumps(_listing_event("listing.updated")).encode()

    response = client.post(URL, content=body, headers=_headers(body, age=299))

    assert response.status_code == 200
    assert len(handled) == 1


def test_secret_unset_is_503(
    rig: Rig,
    client: TestClient,
    handled: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without `ETSY_WEBHOOK_SECRET` nothing is taken: Etsy sends it again."""
    monkeypatch.setattr(settings, "etsy_webhook_secret", None)

    response = _post(client, _order_event(72))

    assert response.status_code == 503
    assert response.json()["detail"] == "Etsy events are not set up"
    assert handled == []


def test_body_over_64_kib_is_413(
    rig: Rig, client: TestClient, handled: list[dict[str, Any]]
) -> None:
    """A body past 64 KiB is refused unread."""
    event = _listing_event("listing.updated")
    event["padding"] = "x" * events.MAX_BODY
    body = json.dumps(event).encode()

    response = client.post(URL, content=body, headers=_headers(body))

    assert response.status_code == 413
    assert handled == []


def test_signed_body_not_json_is_400(
    rig: Rig, client: TestClient, handled: list[dict[str, Any]]
) -> None:
    """A correctly signed body that is not a JSON object: 400."""
    body = b"not json"

    response = client.post(URL, content=body, headers=_headers(body))

    assert response.status_code == 400
    assert handled == []


# --- acting on it --------------------------------------------------------------


def test_order_paid_records_the_sale_after_the_answer(rig: Rig) -> None:
    """`order.paid` answers at once; the check that records the sale runs after."""
    db = rig.db
    rig.fake.add_receipt(_receipt(73))
    body = json.dumps(_order_event(73)).encode()
    headers = _headers(body)
    background = BackgroundTasks()

    response = marketplaces_router.etsy_events(
        background=background,
        db=db,
        clients=sync.clients_over(rig.fake.transport),
        body=body,
        webhook_id=headers["webhook-id"],
        webhook_timestamp=headers["webhook-timestamp"],
        webhook_signature=headers["webhook-signature"],
    )

    assert response.status_code == 200
    assert _sales(db) == []
    assert rig.fake.requests == []
    for task in background.tasks:
        task.func(*task.args, **task.kwargs)
    [sale] = _sales(db)
    assert sale.external_order_id == "73"
    assert sale.subtotal_amount == Decimal("125.50")


def test_order_paid_through_the_route_records_the_sale(
    rig: Rig, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """End to end: the delivery's check finds the receipt and records it."""
    rig.fake.add_receipt(_receipt(74))

    response = _post(client, _order_event(74))

    assert response.status_code == 200
    [sale] = _sales(rig.db)
    assert sale.external_order_id == "74"
    assert "receipts/74" not in caplog.text


def test_same_delivery_twice_is_one_sale(rig: Rig, client: TestClient) -> None:
    """Etsy's resend of a delivery records nothing more."""
    rig.fake.add_receipt(_receipt(75))

    first = _post(client, _order_event(75))
    second = _post(client, _order_event(75))

    assert (first.status_code, second.status_code) == (200, 200)
    assert [sale.external_order_id for sale in _sales(rig.db)] == ["75"]
    assert rig.fake.operations().count(RECEIPTS) == 2


def test_order_paid_while_a_pass_runs_leads_to_one_more(
    rig: Rig, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event during a pass is not lost: the running pass's caller runs again."""
    rig.fake.add_receipt(_receipt(76))
    answer = rig.fake.handle
    posted: list[int] = []

    def deliver_during_the_read(request: httpx.Request) -> httpx.Response:
        """Etsy's event arrives while the pass reads the receipts."""
        if not posted and request.url.path.endswith("/receipts"):
            posted.append(_post(client, _order_event(76)).status_code)
        return answer(request)

    monkeypatch.setattr(rig.fake, "handle", deliver_during_the_read)

    result = order_check.check_once(
        lambda: nullcontext(rig.db),
        rig.connection_id,
        client_for=sync.clients_over(rig.fake.transport),
        now=datetime.now(UTC),
    )

    assert posted == [200]
    # The event's own check found the lock held; the pass ran once more.
    assert rig.fake.operations().count(RECEIPTS) == 2
    assert result.error is None
    assert [sale.external_order_id for sale in _sales(rig.db)] == ["76"]
    assert not order_check._was_asked(rig.connection_id)


def test_unknown_shop_ignored(rig: Rig, client: TestClient) -> None:
    """An event for a shop no connection has: 200, and nothing is read."""
    rig.fake.add_receipt(_receipt(77))

    response = _post(client, _order_event(77, shop="1234"))

    assert response.status_code == 200
    assert rig.fake.requests == []
    assert _sales(rig.db) == []


def test_disabled_connection_ignored(rig: Rig, client: TestClient) -> None:
    """A connection turned off hears nothing from its events."""
    connection = rig.db.get_one(MarketplaceConnection, rig.connection_id)
    connection.is_enabled = False
    rig.db.commit()
    rig.fake.add_receipt(_receipt(78))

    response = _post(client, _order_event(78, shop=SHOP_ID))

    assert response.status_code == 200
    assert rig.fake.requests == []


def test_listing_deleted_ends_that_listing_withdrawn(
    rig: Rig, client: TestClient
) -> None:
    """Deleted on Etsy: that listing ends withdrawn, noted; the store's stays."""
    db = rig.db

    response = _post(client, _listing_event("listing.deleted"))

    assert response.status_code == 200
    db.expire_all()
    on_etsy = db.get_one(Listing, rig.etsy_listing.id)
    assert on_etsy.status is ListingStatus.ended
    assert on_etsy.end_reason is ListingEndReason.withdrawn
    assert on_etsy.sync_state is ListingSyncState.ok
    note = db.scalar(
        select(ListingStatusHistory.note)
        .where(ListingStatusHistory.listing_id == on_etsy.id)
        .order_by(ListingStatusHistory.id.desc())
        .limit(1)
    )
    assert note == events.DELETED_NOTE
    assert db.get_one(Listing, rig.store_listing.id).status is ListingStatus.active
    assert rig.fake.requests == []


def test_listing_deleted_twice_or_not_ours_changes_nothing(
    rig: Rig, client: TestClient
) -> None:
    """A resend after the ending, or another listing of the shop: left alone."""
    db = rig.db
    assert _post(client, _listing_event("listing.deleted")).status_code == 200
    db.expire_all()
    ended_at = db.get_one(Listing, rig.etsy_listing.id).ended_at

    again = _post(client, _listing_event("listing.deleted"))
    other = _post(client, _listing_event("listing.deleted", listing_id=123))

    assert (again.status_code, other.status_code) == (200, 200)
    db.expire_all()
    assert db.get_one(Listing, rig.etsy_listing.id).ended_at == ended_at
    assert db.get_one(Listing, rig.store_listing.id).status is ListingStatus.active


def test_listing_updated_changes_nothing(rig: Rig, client: TestClient) -> None:
    """`listing.updated`, which ccweb's own sends cause, is acknowledged and left."""
    db = rig.db
    version = rig.etsy_listing.version

    response = _post(client, _listing_event("listing.updated"))

    assert response.status_code == 200
    db.expire_all()
    on_etsy = db.get_one(Listing, rig.etsy_listing.id)
    assert on_etsy.status is ListingStatus.active
    assert on_etsy.version == version
    assert rig.fake.requests == []


def test_failure_logged_by_type_and_class_only(
    rig: Rig,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failure after the answer logs the event type and the exception's class."""

    def broken(*_args: object) -> None:
        """Fail quoting a value from the event."""
        raise RuntimeError("receipts/79 from the event")

    monkeypatch.setattr(events, "_handle", broken)

    response = _post(client, _order_event(79))

    assert response.status_code == 200
    assert "Etsy event order.paid could not be handled: RuntimeError" in caplog.text
    assert "receipts/79" not in caplog.text
