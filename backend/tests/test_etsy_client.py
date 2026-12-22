# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The Etsy client against an in-memory Etsy (`etsy_fake`); no call leaves the test."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from app.config import Settings
from app.marketplaces import etsy, sealing
from app.marketplaces.base import (
    ListingPayload,
    MarketplaceError,
    RateLimited,
    Refused,
    SignedOut,
)
from app.marketplaces.text import plain_text
from app.models.marketplaces import MarketplaceConnection
from cryptography.fernet import Fernet

from tests.etsy_fake import API_KEY, SHARED_SECRET, SHOP_ID, FakeEtsy, money

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _config() -> Settings:
    """Settings with Etsy keys and a sealing key, reading no .env file."""
    return Settings(
        _env_file=None,
        jwt_secret="k" * 32,
        etsy_api_key=API_KEY,
        etsy_shared_secret=SHARED_SECRET,
        market_token_key=Fernet.generate_key().decode(),
    )


def _connection(
    fake: FakeEtsy, config: Settings, *, expires_in: timedelta = timedelta(hours=1)
) -> MarketplaceConnection:
    """A signed-in Etsy connection holding the fake's current tokens."""
    return MarketplaceConnection(
        provider="etsy",
        is_enabled=True,
        shop_id=str(SHOP_ID),
        shop_name="Fake shop",
        signed_out=False,
        access_token_enc=sealing.seal(fake.access_token, config=config),
        refresh_token_enc=sealing.seal(fake.refresh_token, config=config),
        access_expires_at=NOW + expires_in,
        settings={
            "categories": {"coin": 3},
            "shipping_profile_id": 11,
            "return_policy_id": 21,
            "readiness_state_id": 31,
        },
    )


def _client(
    fake: FakeEtsy, config: Settings, connection: MarketplaceConnection
) -> etsy.EtsyClient:
    return etsy.EtsyClient(
        connection, transport=fake.transport, config=config, now=lambda: NOW
    )


@dataclass
class _Rig:
    fake: FakeEtsy
    config: Settings
    connection: MarketplaceConnection
    client: etsy.EtsyClient


def _setup(expires_in: timedelta = timedelta(hours=1)) -> _Rig:
    fake = FakeEtsy()
    config = _config()
    connection = _connection(fake, config, expires_in=expires_in)
    return _Rig(fake, config, connection, _client(fake, config, connection))


_PAYLOAD = ListingPayload(
    title="1921 Morgan Dollar MS-63 PCGS",
    description="A bright Morgan dollar.\n\nSlabbed.",
    price=Decimal("125.50"),
    quantity=1,
    year=1921,
    photos=[b"photo-%d" % n for n in range(12)],
    kind="coin",
)


def _form(body: str) -> dict[str, str]:
    return {key: values[-1] for key, values in parse_qs(body).items()}


def test_create_sends_required_fields() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client

    remote = client.create(_PAYLOAD)

    listing_id = int(remote.external_id)
    listing = fake.listings[listing_id]
    assert remote.url == f"https://www.etsy.com/listing/{listing_id}/fake"
    assert fake.operations() == [
        "createDraftListing",
        *["uploadListingImage"] * 10,
        "updateListing",
    ]
    sent = _form(fake.requests[0][2])
    assert sent == {
        "quantity": "1",
        "title": "1921 Morgan Dollar MS-63 PCGS",
        "description": "A bright Morgan dollar.\n\nSlabbed.",
        "price": "125.50",
        "who_made": "someone_else",
        "when_made": "1920s",
        "taxonomy_id": "3",
        "shipping_profile_id": "11",
        "return_policy_id": "21",
        "readiness_state_id": "31",
        "type": "physical",
    }
    assert listing.images == [(n + 1, b"photo-%d" % n) for n in range(10)]
    assert _form(fake.requests[-1][2]) == {"state": "active"}
    assert listing.state == "active"


def test_title_over_140_refused_before_sending() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client

    with pytest.raises(Refused, match="141"):
        client.create(replace(_PAYLOAD, title="x" * 141))

    assert fake.requests == []
    client.create(replace(_PAYLOAD, title="x" * etsy.TITLE_MAX))
    assert len(fake.listings) == 1


def test_no_year_refused() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client

    with pytest.raises(Refused, match="year"):
        client.create(replace(_PAYLOAD, year=None))

    assert fake.requests == []


def test_no_photograph_refused() -> None:
    rig = _setup()

    with pytest.raises(Refused, match="photograph"):
        rig.client.create(replace(_PAYLOAD, photos=[]))

    assert rig.fake.requests == []


@pytest.mark.parametrize("failing", ["uploadListingImage", "updateListing"])
def test_failed_create_deletes_the_draft(failing: str) -> None:
    rig = _setup()
    rig.fake.fail_next(failing, 400, "refused")

    with pytest.raises(Refused, match="refused") as caught:
        rig.client.create(_PAYLOAD)

    assert caught.value.draft_id is None
    assert rig.fake.listings == {}
    assert rig.fake.operations()[-1] == "deleteListing"


def test_failed_create_names_a_draft_it_could_not_delete() -> None:
    rig = _setup()
    rig.fake.fail_next("updateListing", 400, "needs a tag")
    rig.fake.fail_next("deleteListing", 403, "insufficient scope")

    with pytest.raises(Refused, match="needs a tag") as caught:
        rig.client.create(_PAYLOAD)

    (draft_id,) = rig.fake.listings
    assert caught.value.draft_id == str(draft_id)
    assert caught.value.status == 400


def test_year_past_the_newest_bucket_is_refused() -> None:
    rig = _setup()

    with pytest.raises(Refused, match="when_made"):
        rig.client.create(replace(_PAYLOAD, year=2099))

    assert rig.fake.requests == []


@pytest.mark.parametrize(
    ("operation", "status"),
    [
        ("createDraftListing", 503),
        ("createDraftListing", 403),
        ("uploadListingImage", 500),
        ("token", 400),
    ],
)
def test_create_failures_not_about_the_listing_are_not_refusals(
    operation: str, status: int
) -> None:
    """Etsy's own failures, a 403 and a refused token renewal can be retried."""
    rig = _setup(expires_in=timedelta(minutes=-5))
    rig.fake.fail_next(operation, status, "invalid_client")

    with pytest.raises(MarketplaceError) as caught:
        rig.client.create(_PAYLOAD)

    assert not isinstance(caught.value, Refused)
    assert caught.value.status == status


def test_ccweb_side_create_failures_are_not_refusals() -> None:
    """No keys, unreadable tokens or a missing shop choice are ccweb's to fix."""
    rig = _setup()
    no_keys = _config()
    no_keys.etsy_api_key = None
    other_key = _config()
    clients = [
        _client(rig.fake, no_keys, rig.connection),
        _client(rig.fake, other_key, rig.connection),
    ]
    for client in clients:
        with pytest.raises(MarketplaceError) as caught:
            client.create(_PAYLOAD)
        assert not isinstance(caught.value, Refused)
    rig.connection.settings = {"categories": {"coin": 3}}
    with pytest.raises(MarketplaceError) as missing:
        rig.client.create(_PAYLOAD)
    assert not isinstance(missing.value, Refused)
    assert rig.fake.requests == []


def test_create_refused_without_shop_choices() -> None:
    rig = _setup()
    fake = rig.fake
    connection = rig.connection
    client = rig.client
    connection.settings = {"categories": {"coin": 3}}

    with pytest.raises(MarketplaceError, match="shipping_profile_id"):
        client.create(_PAYLOAD)

    assert fake.requests == []


def test_set_price_updates_inventory() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    listing_id = client.create(_PAYLOAD).external_id

    client.set_price(listing_id, Decimal("99.95"))

    listing = fake.listings[int(listing_id)]
    assert listing.price == Decimal("99.95")
    assert listing.quantity == 1
    assert fake.operations()[-2:] == ["getListingInventory", "updateListingInventory"]


def test_set_quantity_zero_and_back() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    listing_id = client.create(_PAYLOAD).external_id
    listing = fake.listings[int(listing_id)]

    client.set_quantity(listing_id, 0)
    assert listing.quantity == 0
    assert listing.state == "sold_out"
    assert listing.price == Decimal("125.50")

    client.set_quantity(listing_id, 1)
    assert listing.quantity == 1
    assert listing.state == "active"
    assert listing.renewals == 1
    assert fake.operations()[-3:] == [
        "getListingInventory",
        "updateListingInventory",
        "updateListing",
    ]
    assert _form(fake.requests[-1][2]) == {"state": "active"}


def test_quantity_zero_refused_makes_inactive_and_back() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    listing_id = client.create(_PAYLOAD).external_id
    listing = fake.listings[int(listing_id)]
    fake.refuse_zero_quantity = True

    client.set_quantity(listing_id, 0)
    assert listing.state == "inactive"
    assert listing.quantity == 1
    assert fake.operations()[-3:] == [
        "getListingInventory",
        "updateListingInventory",
        "updateListing",
    ]
    assert _form(fake.requests[-1][2]) == {"state": "inactive"}

    client.set_quantity(listing_id, 1)
    assert listing.state == "active"
    assert listing.quantity == 1
    assert listing.renewals == 0


def test_quantity_zero_other_refusal_is_raised() -> None:
    rig = _setup()
    listing_id = rig.client.create(_PAYLOAD).external_id
    rig.fake.fail_next("updateListingInventory", 400, "listing is locked")

    with pytest.raises(MarketplaceError, match="locked") as caught:
        rig.client.set_quantity(listing_id, 0)

    assert caught.value.status == 400
    assert rig.fake.listings[int(listing_id)].state == "active"


def test_set_quantity_on_an_active_listing_keeps_it_active() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    listing_id = client.create(_PAYLOAD).external_id
    fake.requests.clear()

    client.set_quantity(listing_id, 1)

    assert fake.operations() == [
        "getListingInventory",
        "updateListingInventory",
        "updateListing",
    ]
    assert fake.listings[int(listing_id)].renewals == 0
    assert fake.listings[int(listing_id)].state == "active"


def test_withdraw_sets_inactive() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    listing_id = client.create(_PAYLOAD).external_id

    client.withdraw(listing_id)

    assert fake.listings[int(listing_id)].state == "inactive"
    assert _form(fake.requests[-1][2]) == {"state": "inactive"}


def _sent_offering(fake: FakeEtsy) -> dict[str, Any]:
    (body,) = [
        body
        for operation, _path, body in fake.requests
        if operation == "updateListingInventory"
    ][-1:]
    offering: dict[str, Any] = json.loads(body)["products"][0]["offerings"][0]
    return offering


def test_set_price_on_an_inactive_listing_names_the_chosen_profile() -> None:
    rig = _setup()
    fake = rig.fake
    listing_id = rig.client.create(_PAYLOAD).external_id
    rig.client.withdraw(listing_id)
    fake.listings[int(listing_id)].readiness_state_id = None

    rig.client.set_price(listing_id, Decimal("80.00"))

    assert fake.listings[int(listing_id)].price == Decimal("80.00")
    assert _sent_offering(fake)["readiness_state_id"] == 31


def test_stock_back_names_the_chosen_profile() -> None:
    rig = _setup()
    fake = rig.fake
    listing_id = rig.client.create(_PAYLOAD).external_id
    rig.client.set_quantity(listing_id, 0)
    assert fake.listings[int(listing_id)].state == "sold_out"

    rig.client.set_quantity(listing_id, 1)

    assert fake.listings[int(listing_id)].state == "active"
    assert _sent_offering(fake)["readiness_state_id"] == 31


def test_inventory_write_without_a_processing_profile_is_refused() -> None:
    rig = _setup()
    fake = rig.fake
    listing_id = rig.client.create(_PAYLOAD).external_id
    rig.client.withdraw(listing_id)
    rig.connection.settings = {"categories": {"coin": 3}}
    fake.requests.clear()

    with pytest.raises(MarketplaceError, match="processing profile") as caught:
        rig.client.set_quantity(listing_id, 1)

    assert caught.value.status is None
    assert "updateListingInventory" not in fake.operations()


def test_malformed_listing_id_refused_before_sending() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client

    with pytest.raises(MarketplaceError, match="listing id"):
        client.withdraw("12/../34")

    assert fake.requests == []


def _receipt(receipt_id: int, updated: datetime, **changes: object) -> dict[str, Any]:
    receipt: dict[str, Any] = {
        "receipt_id": receipt_id,
        "status": "paid",
        "is_paid": True,
        "updated_timestamp": int(updated.timestamp()),
        "subtotal": money("125.50"),
        "total_shipping_cost": money("5.00"),
        "total_tax_cost": money("8.79"),
        "total_vat_cost": money("1.21"),
        "transactions": [{"listing_id": 900000001, "quantity": 1}],
    }
    receipt.update(changes)
    return receipt


def test_orders_since_maps_receipts() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    since = NOW - timedelta(hours=2)
    fake.add_receipt(_receipt(1, NOW - timedelta(hours=3)))
    fake.add_receipt(
        _receipt(
            3,
            NOW - timedelta(minutes=10),
            status="canceled",
            total_vat_cost=None,
            subtotal={"amount": 1001, "divisor": 1000, "currency_code": "USD"},
            transactions=[{"listing_id": 7}, {"listing_id": 8}],
        )
    )
    fake.add_receipt(_receipt(2, NOW - timedelta(hours=1)))
    fake.add_receipt(_receipt(4, NOW, is_paid=False, status="open"))

    orders = client.orders_since(since)

    assert [order.external_order_id for order in orders] == ["2", "3"]
    first, cancelled = orders
    assert first.status == "paid"
    assert first.paid is True
    assert first.cancelled is False
    assert first.listing_ids == ["900000001"]
    assert first.item_total == Decimal("125.50")
    assert first.shipping == Decimal("5.00")
    assert first.tax == Decimal("10.00")
    assert first.fees is None
    assert first.updated_at == NOW - timedelta(hours=1)
    assert cancelled.cancelled is True
    assert cancelled.listing_ids == ["7", "8"]
    assert cancelled.item_total == Decimal("1.001")
    assert cancelled.tax == Decimal("8.79")
    assert fake.queries[0] == {
        "was_paid": "true",
        "min_last_modified": str(int(since.timestamp())),
        "sort_on": "updated",
        "sort_order": "asc",
        "limit": "100",
        "offset": "0",
    }


def test_orders_since_pages_by_100() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    for n in range(250):
        fake.add_receipt(_receipt(n + 1, NOW - timedelta(seconds=1000 - n)))

    orders = client.orders_since(None)

    assert [order.external_order_id for order in orders] == [
        str(n + 1) for n in range(250)
    ]
    assert fake.operations() == ["getShopReceipts"] * 3


def test_full_refund_counts_as_cancelled_partial_does_not() -> None:
    rig = _setup()
    rig.fake.add_receipt(_receipt(1, NOW, status="fully refunded"))
    rig.fake.add_receipt(_receipt(2, NOW, status="partially refunded"))

    full, partial = rig.client.orders_since(None)

    assert full.cancelled is True
    assert partial.cancelled is False


def test_shop_choices() -> None:
    rig = _setup()
    client = rig.client

    choices = client.shop_choices()

    assert choices.shipping_profiles == [("11", "Coins, first class")]
    assert choices.return_policies == [
        ("21", "Returns within 30 days"),
        ("22", "No returns or exchanges"),
    ]
    assert choices.readiness_states == [("31", "Ready to ship, 1-2 days")]


def test_search_categories() -> None:
    rig = _setup()
    fake = rig.fake
    connection = rig.connection
    client = rig.client
    connection.signed_out = True

    assert client.search_categories("coin") == [
        (2, "Collectibles > Coins & Money"),
        (3, "Collectibles > Coins & Money > Coins"),
        (4, "Collectibles > Coins & Money > Paper Money"),
    ]
    assert client.search_categories("paper MONEY") == [
        (4, "Collectibles > Coins & Money > Paper Money")
    ]
    assert client.search_categories("  ") == []
    # Every word is matched against the full path, so a parent's name finds
    # its children and a word from each level together finds the leaf.
    assert client.search_categories("paper coins") == [
        (4, "Collectibles > Coins & Money > Paper Money")
    ]
    assert fake.operations() == ["getSellerTaxonomyNodes"] * 3


def test_refresh_on_expiry_reseals() -> None:
    rig = _setup(expires_in=timedelta(seconds=30))
    fake = rig.fake
    config = rig.config
    connection = rig.connection
    client = rig.client
    old_access = connection.access_token_enc

    client.withdraw(str(client.create(replace(_PAYLOAD, photos=[b"p"])).external_id))

    assert fake.refresh_count == 1
    assert fake.operations()[0] == "token"
    assert connection.access_token_enc != old_access
    assert (
        sealing.unseal(connection.access_token_enc or "", config=config)
        == fake.access_token
    )
    assert (
        sealing.unseal(connection.refresh_token_enc or "", config=config)
        == fake.refresh_token
    )
    assert connection.access_expires_at == NOW + timedelta(seconds=3600)
    assert connection.signed_out is False


def test_a_401_refreshes_once_and_retries() -> None:
    rig = _setup()
    fake = rig.fake
    connection = rig.connection
    client = rig.client
    fake.access_token = "777.revoked-elsewhere"

    client.shop_choices()

    assert fake.refresh_count == 1
    assert fake.operations()[:3] == [
        "getShopShippingProfiles",
        "token",
        "getShopShippingProfiles",
    ]
    assert connection.signed_out is False


def test_refresh_refused_signs_out() -> None:
    rig = _setup(expires_in=timedelta(seconds=-5))
    fake = rig.fake
    connection = rig.connection
    client = rig.client
    access = fake.access_token
    refresh = fake.refresh_token
    fake.refuse_refresh = True

    with pytest.raises(SignedOut) as caught:
        client.set_price("900000001", Decimal("10.00"))

    assert connection.signed_out is True
    message = str(caught.value)
    for secret in (access, refresh, SHARED_SECRET, API_KEY):
        assert secret not in message
        assert secret not in repr(caught.value)
    assert fake.operations() == ["token"]
    with pytest.raises(SignedOut):
        client.orders_since(None)
    assert fake.operations() == ["token"]


def test_failed_call_error_holds_no_secret() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    access = fake.access_token
    refresh = fake.refresh_token
    fake.fail_next(
        "createDraftListing",
        400,
        f"bad request {access} {refresh} {API_KEY}:{SHARED_SECRET} Bearer {access}",
    )

    with pytest.raises(MarketplaceError) as caught:
        client.create(_PAYLOAD)

    text = f"{caught.value} {caught.value!r} {caught.value.args!r}"
    for secret in (access, refresh, SHARED_SECRET):
        assert secret not in text
    assert "HTTP 400" in text
    assert "createDraftListing" in text or "/listings" in text
    assert repr(client).count(SHARED_SECRET) == 0


def test_429_raises_rate_limited() -> None:
    rig = _setup()
    fake = rig.fake
    client = rig.client
    fake.rate_limit_next(retry_after=42)

    with pytest.raises(RateLimited) as caught:
        client.orders_since(None)

    assert caught.value.retry_after == 42.0
    assert isinstance(caught.value, MarketplaceError)


def test_unreachable_etsy_is_a_marketplace_error() -> None:
    rig = _setup()
    config = rig.config
    connection = rig.connection

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    client = etsy.EtsyClient(
        connection,
        transport=httpx.MockTransport(refuse),
        config=config,
        now=lambda: NOW,
    )
    with pytest.raises(MarketplaceError, match="unreachable"):
        client.withdraw("1")


@pytest.mark.parametrize(
    ("year", "bucket"),
    [
        (2026, "2020_2026"),
        (2020, "2020_2026"),
        (2019, "2010_2019"),
        (2007, "2007_2009"),
        (2006, "2000_2006"),
        (2000, "2000_2006"),
        (1999, "1990s"),
        (1921, "1920s"),
        (1900, "1900s"),
        (1899, "1800s"),
        (1801, "1800s"),
        (1700, "1700s"),
        (1699, "before_1700"),
        (1650, "before_1700"),
    ],
)
def test_when_made_buckets(year: int, bucket: str) -> None:
    assert etsy.when_made(year, this_year=2026) == bucket


def test_when_made_refuses_a_year_past_the_current_one() -> None:
    with pytest.raises(MarketplaceError, match="2027"):
        etsy.when_made(2027, this_year=2026)


def test_when_made_newest_period_runs_to_the_current_year() -> None:
    """In 2027 a 2027 coin is in the newest period, not refused before sending."""
    newest = etsy.WHEN_MADE_PERIODS[0][1]

    assert etsy.when_made(2026, this_year=2027) == newest
    assert etsy.when_made(2027, this_year=2027) == newest


def test_create_of_a_2027_coin_in_2027_is_sent() -> None:
    fake = FakeEtsy()
    config = _config()
    connection = _connection(fake, config)
    client = etsy.EtsyClient(
        connection,
        transport=fake.transport,
        config=config,
        now=lambda: datetime(2027, 1, 2, 12, 0, tzinfo=UTC),
    )

    remote = client.create(replace(_PAYLOAD, year=2027))

    listing = fake.listings[int(remote.external_id)]
    assert listing.fields["when_made"] == etsy.WHEN_MADE_PERIODS[0][1]


def test_when_made_refused_by_etsy_is_not_a_refusal_of_the_listing() -> None:
    """Etsy renaming a period is ccweb's table gone stale: retried, not ended."""
    rig = _setup()
    rig.fake.fail_next(
        "createDraftListing", 400, "when_made must be one of made_to_order, 2020_2027"
    )

    with pytest.raises(MarketplaceError) as caught:
        rig.client.create(_PAYLOAD)

    assert not isinstance(caught.value, Refused)
    assert str(caught.value) == etsy.PERIODS_CHANGED
    assert rig.fake.listings == {}


def test_plain_text() -> None:
    html = (
        "<h2>1921 Morgan</h2><p>Bright &amp; <b>lustrous</b>,<br>well struck.</p>"
        "\n\n<p>  </p><p>Slabbed&nbsp;by PCGS &#8212; MS-63.</p>"
        "<ul><li>One</li><li>Two</li></ul><script>alert(1)</script>"
    )

    assert plain_text(html) == (
        "1921 Morgan\n\nBright & lustrous,\nwell struck.\n\n"
        "Slabbed by PCGS \u2014 MS-63.\n\nOne\nTwo"
    )
    assert plain_text("") == ""
    assert plain_text("Plain   text\nkept on one line") == "Plain text kept on one line"
