# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The eBay client (`app.marketplaces.ebay`) against `ebay_fake.FakeEbay`.

No database: the connection is built in memory, and no request leaves the
test.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.config import Settings
from app.marketplaces import ebay, sealing
from app.marketplaces.base import (
    ItemFacts,
    ListingPayload,
    MarketplaceError,
    RateLimited,
    Refused,
    SignedOut,
    Unreachable,
)
from app.marketplaces.ebay import EbayClient
from app.models import MarketplaceConnection
from cryptography.fernet import Fernet

from tests.ebay_fake import (
    CLIENT_ID,
    CLIENT_SECRET,
    COINS,
    PAPER,
    RUNAME,
    SETTINGS,
    USER_ID,
    USERNAME,
    FakeEbay,
    order,
)

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
CONFIG = Settings(
    _env_file=None,
    jwt_secret="k" * 32,
    ebay_client_id=CLIENT_ID,
    ebay_client_secret=CLIENT_SECRET,
    ebay_runame=RUNAME,
    market_token_key=Fernet.generate_key().decode(),
)
GRADED = ItemFacts(
    year=1881,
    grade_number=64,
    grade_plus=True,
    grade_prefix="MS",
    grader="PCGS",
    cert_number="0012345",
    country="United States",
    denomination="Dollar",
)
PAYLOAD = ListingPayload(
    title="1881-S Morgan Dollar MS64+",
    description="Bright <white> surfaces.\nStruck at San Francisco.",
    price=Decimal("125.50"),
    quantity=1,
    year=1881,
    photos=[b"\xff\xd8first", b"\x89PNGsecond"],
    kind="coin",
    reference="42",
    facts=GRADED,
)


@pytest.fixture
def fake() -> Iterator[FakeEbay]:
    """A fake eBay, with no category tree remembered from another test."""
    ebay.forget_categories()
    yield FakeEbay()
    ebay.forget_categories()


@pytest.fixture
def connection(fake: FakeEbay) -> MarketplaceConnection:
    """A signed-in connection with every choice made."""
    return MarketplaceConnection(
        provider="ebay",
        shop_id=USER_ID,
        signed_out=False,
        access_token_enc=sealing.seal(fake.access_token, config=CONFIG),
        refresh_token_enc=sealing.seal(fake.refresh_token, config=CONFIG),
        access_expires_at=NOW + timedelta(hours=2),
        settings=dict(SETTINGS),
    )


@pytest.fixture
def client(fake: FakeEbay, connection: MarketplaceConnection) -> Iterator[EbayClient]:
    """The client over the fake."""
    with EbayClient(
        connection, transport=fake.transport, config=CONFIG, now=lambda: NOW
    ) as made:
        yield made


def _with(facts: ItemFacts) -> ListingPayload:
    """The payload for an item with these facts."""
    return ListingPayload(**{**PAYLOAD.__dict__, "facts": facts})


# --- creating -----------------------------------------------------------------


def test_create_lists_the_item(client: EbayClient, fake: FakeEbay) -> None:
    """Item, offer and publishing carry the wording, price, policies and photos."""
    remote = client.create(PAYLOAD)

    offer = fake.only_offer()
    assert remote.external_id == "CCWEB42"
    assert remote.url == f"https://www.sandbox.ebay.com/itm/{offer.listing_id}"
    assert offer.price == "125.50"
    assert offer.quantity == 1
    assert offer.fields["categoryId"] == str(COINS)
    assert offer.fields["listingDescription"] == (
        "Bright &lt;white&gt; surfaces.<br>Struck at San Francisco."
    )
    assert offer.fields["listingPolicies"] == {
        "fulfillmentPolicyId": "61",
        "paymentPolicyId": "63",
        "returnPolicyId": "62",
    }
    item = fake.items["CCWEB42"]
    assert item["product"]["title"] == PAYLOAD.title
    assert item["product"]["aspects"] == {"Year": ["1881"]}
    assert item["product"]["imageUrls"] == [
        "https://i.ebayimg.test/1.jpg",
        "https://i.ebayimg.test/2.jpg",
    ]
    assert b"\xff\xd8first" in fake.photos[0]
    assert b"image/png" in fake.photos[1]
    address = fake.locations["ccweb-06001"]["location"]["address"]
    assert address == {"postalCode": "06001", "country": "US"}


def test_a_graded_coin_says_so_by_name(client: EbayClient, fake: FakeEbay) -> None:
    """Grader, letter, number and certificate, each by the id eBay gave its name."""
    client.create(PAYLOAD)

    item = fake.items["CCWEB42"]
    assert item["condition"] == "LIKE_NEW"
    assert item["conditionDescriptors"] == [
        {"name": "g", "values": ["g1"]},
        {"name": "l", "values": ["l1"]},
        {"name": "n", "values": ["1064"]},
        {"name": "c", "additionalInfo": "0012345"},
    ]


@pytest.mark.parametrize(
    ("grader", "number", "values"),
    [
        ("SEGS", 58, ["g9", "l2", "1058"]),
        ("NGC", 12, ["g2", "l4", "1012"]),
        ("NGC", 40, ["g2", "l3", "1040"]),
    ],
)
def test_graders_and_letters(
    client: EbayClient, fake: FakeEbay, grader: str, number: int, values: list[str]
) -> None:
    """A grader eBay does not list is Other; F never matches VF or XF."""
    client.create(_with(ItemFacts(grader=grader, grade_number=number)))

    sent = fake.items["CCWEB42"]["conditionDescriptors"]
    assert [each["values"][0] for each in sent] == values


@pytest.mark.parametrize(
    ("number", "value"), [(63, "u1"), (45, "u2"), (12, "u3"), (8, "u4")]
)
def test_an_ungraded_coin_is_one_of_four(
    client: EbayClient, fake: FakeEbay, number: int, value: str
) -> None:
    """The four ungraded conditions, by the item's own grade."""
    client.create(_with(ItemFacts(grade_number=number)))

    item = fake.items["CCWEB42"]
    assert item["condition"] == "USED_VERY_GOOD"
    assert item["conditionDescriptors"] == [{"name": "u", "values": [value]}]


def test_a_coin_with_no_grade_is_refused(client: EbayClient, fake: FakeEbay) -> None:
    """Its condition is not made up, and nothing is listed."""
    with pytest.raises(Refused, match="give the item a grade"):
        client.create(_with(ItemFacts(year=1881)))
    assert fake.offers == {}
    assert fake.items == {}


def test_a_grade_ebay_does_not_list_is_refused(client: EbayClient) -> None:
    """A required descriptor with no match names itself."""
    with pytest.raises(Refused, match="Numerical Grade"):
        client.create(_with(ItemFacts(grader="PCGS", grade_number=61)))


def test_a_category_with_plain_conditions(client: EbayClient, fake: FakeEbay) -> None:
    """Without descriptors the item is pre-owned, never called new."""
    fake.conditions = [
        {
            "categoryId": str(COINS),
            "itemConditions": [{"conditionId": "1000"}, {"conditionId": "3000"}],
        }
    ]
    client.create(_with(ItemFacts()))

    item = fake.items["CCWEB42"]
    assert item["condition"] == "USED_EXCELLENT"
    assert "conditionDescriptors" not in item


def test_a_category_that_takes_no_condition(client: EbayClient, fake: FakeEbay) -> None:
    """Nothing is said where eBay lists none."""
    fake.conditions = []
    client.create(_with(ItemFacts()))
    assert "condition" not in fake.items["CCWEB42"]


def test_item_specifics(client: EbayClient, fake: FakeEbay) -> None:
    """Only what eBay lists and ccweb knows, in eBay's wording where it picks."""

    def aspect(name: str, mode: str, *values: str) -> dict[str, object]:
        return {
            "localizedAspectName": name,
            "aspectConstraint": {"aspectMode": mode},
            "aspectValues": [{"localizedValue": value} for value in values],
        }

    fake.aspects = [
        aspect("Certification", "SELECTION_ONLY", "PCGS", "NGC", "Uncertified"),
        aspect("Grade", "FREE_TEXT", "MS 64+", "MS 65"),
        aspect("Circulated/Uncirculated", "SELECTION_ONLY", "Uncirculated"),
        aspect("Country of Origin", "FREE_TEXT", "United States of America"),
        aspect("Denomination", "SELECTION_ONLY", "$1"),
        aspect("KM Number", "FREE_TEXT"),
    ]
    client.create(PAYLOAD)

    assert fake.items["CCWEB42"]["product"]["aspects"] == {
        "Certification": ["PCGS"],
        "Grade": ["MS 64+"],
        "Circulated/Uncirculated": ["Uncirculated"],
        "Country of Origin": ["United States of America"],
    }


def test_a_required_specific_ccweb_lacks_is_named(
    client: EbayClient, fake: FakeEbay
) -> None:
    """The refusal says which, and nothing is listed."""
    fake.aspects = [
        {"localizedAspectName": "Coin", "aspectConstraint": {"aspectRequired": True}}
    ]
    with pytest.raises(Refused, match="needs Coin, which ccweb does not have"):
        client.create(PAYLOAD)
    assert fake.offers == {}


@pytest.mark.parametrize(
    ("change", "says"),
    [({"title": "x" * 81}, "at most 80"), ({"photos": []}, "one photograph")],
)
def test_refused_before_anything_is_sent(
    client: EbayClient, fake: FakeEbay, change: dict[str, object], says: str
) -> None:
    """A long title or no photograph never reaches eBay."""
    with pytest.raises(Refused, match=says):
        client.create(ListingPayload(**{**PAYLOAD.__dict__, **change}))
    assert fake.requests == []


def test_missing_choices_are_named(
    client: EbayClient, connection: MarketplaceConnection
) -> None:
    """A create without a policy or ZIP code says which."""
    connection.settings = {**SETTINGS, "payment_policy_id": None, "postal_code": None}
    with pytest.raises(MarketplaceError, match="payment_policy_id, postal_code"):
        client.create(PAYLOAD)


def test_a_refused_publish_leaves_nothing_behind(
    client: EbayClient, fake: FakeEbay
) -> None:
    """EBay's reason is the answer; the item and its offer are deleted."""
    fake.fail_next("publish", 400, "The <b>title</b> is not allowed.")
    with pytest.raises(Refused, match="The title is not allowed") as refused:
        client.create(PAYLOAD)
    assert "<b>" not in str(refused.value)
    assert fake.items == {}
    assert fake.offers == {}


@pytest.mark.parametrize("lost", ["create_offer", "publish"])
def test_a_lost_answer_never_lists_twice(
    client: EbayClient, fake: FakeEbay, lost: str
) -> None:
    """The next create finds the offer by SKU and carries on from it."""
    fake.lose_next(lost)
    with pytest.raises(Unreachable):
        client.create(PAYLOAD)

    again = client.create(ListingPayload(**{**PAYLOAD.__dict__, "price": Decimal("9")}))

    offer = fake.only_offer()
    assert again.external_id == "CCWEB42"
    assert again.url.endswith(f"/{offer.listing_id}")
    assert offer.price == "9.00"


def test_a_second_listing_uses_the_same_place(
    client: EbayClient, fake: FakeEbay
) -> None:
    """The ship-from location already being there is not an error."""
    client.create(PAYLOAD)
    client.create(ListingPayload(**{**PAYLOAD.__dict__, "reference": "43"}))
    assert set(fake.items) == {"CCWEB42", "CCWEB43"}
    assert len(fake.locations) == 1


# --- changing a listing ---------------------------------------------------------


def test_price_and_quantity(client: EbayClient, fake: FakeEbay) -> None:
    """Both change the live listing in place; 0 keeps it, out of stock."""
    client.create(PAYLOAD)
    number = fake.only_offer().listing_id

    client.set_price("CCWEB42", Decimal("99.9"))
    assert client.set_quantity("CCWEB42", 0) is None
    offer = fake.only_offer()
    assert (offer.price, offer.quantity, offer.listing_id) == ("99.90", 0, number)

    assert client.set_quantity("CCWEB42", 1) is None
    assert (offer.quantity, offer.listing_id) == (1, number)


def test_zero_refused_ends_it_and_stock_lists_it_again(
    client: EbayClient, fake: FakeEbay
) -> None:
    """Where eBay refuses 0 the listing ends; 1 publishes it, at a new address."""
    client.create(PAYLOAD)
    first = fake.only_offer().listing_id
    fake.refuse_zero_quantity = True

    assert client.set_quantity("CCWEB42", 0) is None
    assert fake.only_offer().listing_id is None

    client.set_price("CCWEB42", Decimal("88"))
    remote = client.set_quantity("CCWEB42", 1)
    offer = fake.only_offer()
    assert remote is not None
    assert offer.listing_id not in (None, first)
    assert remote.url.endswith(f"/{offer.listing_id}")
    assert offer.price == "88.00"


def test_another_refusal_of_zero_is_an_error(
    client: EbayClient, fake: FakeEbay
) -> None:
    """Only a refusal of the quantity ends the listing."""
    client.create(PAYLOAD)
    fake.fail_next("bulk", 500, "try later")
    with pytest.raises(MarketplaceError, match="HTTP 500 try later"):
        client.set_quantity("CCWEB42", 0)
    assert fake.only_offer().listing_id


def test_withdraw_is_safe_to_repeat(client: EbayClient, fake: FakeEbay) -> None:
    """It ends the listing once; one ended or gone is left as it is."""
    client.create(PAYLOAD)
    client.withdraw("CCWEB42")
    assert fake.only_offer().listing_id is None
    client.withdraw("CCWEB42")
    client.withdraw("CCWEB99")
    assert client.set_quantity("CCWEB99", 0) is None
    assert fake.operations().count("withdraw") == 1


@pytest.mark.parametrize("stuck", [False, True])
def test_a_withdrawn_listing_can_be_listed_again(
    client: EbayClient, fake: FakeEbay, stuck: bool
) -> None:
    """Resumed, it is published anew, even where eBay still calls it published."""
    client.create(PAYLOAD)
    first = fake.only_offer().listing_id
    fake.stuck_on_withdraw = stuck

    client.withdraw("CCWEB42")
    client.set_price("CCWEB42", Decimal("77"))
    remote = client.set_quantity("CCWEB42", 1)

    offer = fake.only_offer()
    assert offer.listing_id not in (None, first)
    assert remote is not None
    assert remote.url.endswith(f"/{offer.listing_id}")
    assert (offer.price, offer.quantity) == ("77.00", 1)


def test_a_withdrawal_cut_short_is_finished_by_the_next(
    client: EbayClient, fake: FakeEbay
) -> None:
    """A failure after eBay ended the listing is an error; a repeat succeeds."""
    client.create(PAYLOAD)
    fake.fail_next("delete_offer", 500, "try later")
    with pytest.raises(MarketplaceError, match="HTTP 500 try later"):
        client.withdraw("CCWEB42")
    client.withdraw("CCWEB42")
    assert fake.only_offer().listing_id is None


def test_changing_a_listing_ebay_lost_is_an_error(client: EbayClient) -> None:
    """A price for a listing removed on eBay says so."""
    with pytest.raises(MarketplaceError, match="removed there"):
        client.set_price("CCWEB42", Decimal("1"))


# --- orders ---------------------------------------------------------------------


def test_orders(client: EbayClient, fake: FakeEbay) -> None:
    """Paid orders with their money, by SKU, oldest change first."""
    fake.orders = [
        order("o-2", "CCWEB42", lastModifiedDate="2026-12-20T16:00:00.000Z"),
        order("o-1", None),
        order("o-3", "CCWEB7", orderPaymentStatus="PENDING"),
    ]
    since = NOW - timedelta(days=1)

    by_hand, ours = client.orders_since(since)

    assert (by_hand.external_order_id, by_hand.listing_ids) == ("o-1", ["110099"])
    assert ours.external_order_id == "o-2"
    assert ours.listing_ids == ["CCWEB42"]
    assert ours.paid
    assert not ours.cancelled
    assert (ours.item_total, ours.shipping) == (Decimal("125.50"), Decimal("4.00"))
    assert (ours.tax, ours.fees) == (Decimal("8.79"), Decimal("17.25"))
    assert ours.updated_at == datetime(2026, 12, 20, 16, tzinfo=UTC)
    assert "private-buyer" not in repr(ours)
    _operation, query, _body = fake.requests[-1]
    assert query["filter"] == "lastmodifieddate:[2026-12-19T12:00:00.000Z..]"


def test_orders_are_read_page_by_page(client: EbayClient, fake: FakeEbay) -> None:
    """Every page is read, and never further back than eBay goes."""
    fake.orders = [order(f"o-{n}", "CCWEB1") for n in range(201)]
    found = client.orders_since(NOW - timedelta(days=3000))
    assert len(found) == 201
    assert [query["offset"] for _o, query, _b in fake.requests] == ["0", "200"]
    assert fake.requests[0][1]["filter"].startswith("lastmodifieddate:[2024-12-21")


@pytest.mark.parametrize(
    "changes",
    [
        {"cancelStatus": {"cancelState": "CANCELED"}},
        {"orderPaymentStatus": "FULLY_REFUNDED"},
    ],
)
def test_cancelled_and_refunded_orders(
    client: EbayClient, fake: FakeEbay, changes: dict[str, object]
) -> None:
    """Both count as cancelled."""
    fake.orders = [order("o-1", "CCWEB42", **changes)]
    [found] = client.orders_since(None)
    assert found.cancelled


# --- choices ----------------------------------------------------------------------


def test_policies_by_name(client: EbayClient) -> None:
    """The seller's business policies, each as id and name."""
    choices = client.shop_choices()
    assert choices.shipping_profiles == [("61", "My fulfillment policy")]
    assert choices.return_policies == [("62", "My return policy")]
    assert choices.payment_policies == [("63", "My payment policy")]
    assert choices.readiness_states == []


def test_categories_by_name(client: EbayClient, fake: FakeEbay) -> None:
    """Leaves only, by every word of the path; the tree is read once."""
    assert client.search_categories("money coins") == [
        (COINS, "Coins & Paper Money > Morgan Dollars"),
        (PAPER, "Coins & Paper Money > Paper Money: US"),
    ]
    assert client.search_categories("  ") == []
    assert client.category_paths([PAPER, 12345]) == {
        PAPER: "Coins & Paper Money > Paper Money: US"
    }
    assert client.category_paths([]) == {}
    assert fake.operations().count("tree") == 1


# --- tokens and errors --------------------------------------------------------------


def test_a_code_never_given_is_refused(client: EbayClient) -> None:
    """A code the seller did not approve is refused, and signs nobody in."""
    with pytest.raises(MarketplaceError, match="invalid_grant"):
        client.sign_in("not-a-code", "", RUNAME)


def test_sign_in_reads_who_it_is(
    client: EbayClient, connection: MarketplaceConnection, fake: FakeEbay
) -> None:
    """The tokens are sealed and the account is named."""
    connection.signed_out = True
    client.sign_in(fake.authorize(), "", RUNAME)
    assert (connection.shop_id, connection.shop_name) == (USER_ID, USERNAME)
    assert connection.signed_out is False
    assert connection.refresh_token_enc is not None
    assert "signed-in" not in connection.refresh_token_enc
    assert (
        sealing.unseal(connection.refresh_token_enc, config=CONFIG)
        == fake.refresh_token
    )


def test_a_renewal_keeps_the_refresh_token(
    client: EbayClient, connection: MarketplaceConnection, fake: FakeEbay
) -> None:
    """EBay sends no new one, so the stored one stays."""
    connection.access_expires_at = NOW
    before = connection.refresh_token_enc
    client.shop_choices()
    assert fake.refresh_count == 1
    assert connection.refresh_token_enc == before
    assert connection.access_expires_at == NOW + timedelta(hours=2)


def test_a_refused_renewal_signs_out(
    client: EbayClient, connection: MarketplaceConnection, fake: FakeEbay
) -> None:
    """Only a dead grant does; no secret is in the message."""
    connection.access_expires_at = NOW
    fake.refuse_refresh = True
    with pytest.raises(SignedOut) as refused:
        client.shop_choices()
    assert connection.signed_out
    assert fake.refresh_token not in str(refused.value)


def test_wrong_app_keys_do_not_sign_the_seller_out(
    connection: MarketplaceConnection, fake: FakeEbay
) -> None:
    """An app secret eBay refuses is a setting to fix, not a sign-in to repeat."""
    connection.access_expires_at = NOW
    wrong = CONFIG.model_copy(update={"ebay_client_secret": "wrong-secret-value"})
    with (
        EbayClient(
            connection, transport=fake.transport, config=wrong, now=lambda: NOW
        ) as client,
        pytest.raises(MarketplaceError, match="invalid_client") as refused,
    ):
        client.shop_choices()
    assert not isinstance(refused.value, SignedOut)
    assert connection.signed_out is False


def test_rate_limit_and_hidden_secrets(client: EbayClient, fake: FakeEbay) -> None:
    """A 429 says how long; an echoed token is hidden, in the text and in repr."""
    fake.rate_limit_next(9)
    with pytest.raises(RateLimited) as limited:
        client.shop_choices()
    assert limited.value.retry_after == 9

    fake.fail_next("policies", 500, f"bad token {fake.access_token} {CLIENT_SECRET}")
    with pytest.raises(MarketplaceError) as failed:
        client.shop_choices()
    assert fake.access_token not in str(failed.value)
    assert CLIENT_SECRET not in str(failed.value)
    assert "[hidden]" in str(failed.value)
    assert fake.access_token not in repr(client)


def test_live_and_sandbox_never_mix(
    connection: MarketplaceConnection, fake: FakeEbay
) -> None:
    """`EBAY_ENV=live` goes to the live hosts, which the fake refuses to be."""
    live = CONFIG.model_copy(update={"ebay_env": "live"})
    with (
        EbayClient(
            connection, transport=fake.transport, config=live, now=lambda: NOW
        ) as client,
        pytest.raises(AssertionError, match=r"https://api\.ebay\.com/"),
    ):
        client.shop_choices()
