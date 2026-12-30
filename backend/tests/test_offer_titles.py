# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The public title an offer starts from (`app.offer_titles`).

`source_title` is the seller's wording from the purchase -- often "1" or
"$1 Bill", sometimes a Whatnot line in capitals -- and is not what should go
onto eBay. These tests pin the composed title for the shapes the collection
actually has, and the fallback for an item with nothing to compose from.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.models import (
    CoinDetail,
    Country,
    Currency,
    CurrencyDetail,
    Denomination,
    DenominationKind,
    GradingService,
    InventoryItem,
    ItemKind,
    Mint,
    NoteType,
    Series,
    SetForm,
)
from app.offer_titles import composed_title, name_of, suggested_title
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.builders import code_id
from tests.conftest import build_item


def test_a_graded_coin_is_titled_as_a_collector_writes_it(db: Session) -> None:
    """Year and mint mark, series, service and grade -- not the seller's text."""
    item = build_item(
        db,
        title="1",
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
        denomination_id=code_id(db, Denomination, "usd_coin_1_00"),
        grading_service_id=code_id(db, GradingService, "PCGS"),
    )
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()

    assert composed_title(db, item) == "1921-S Morgan Dollar PCGS MS64"


def test_a_span_of_years_carries_no_mint_mark(db: Session) -> None:
    """A mint mark on "1878-1904" would claim every year came from one mint."""
    item = build_item(
        db,
        year_start=1878,
        year_end=1904,
        series_id=code_id(db, Series, "morgan_dollar"),
    )
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()

    assert composed_title(db, item) == "1878-1904 Morgan Dollar MS64"


def test_the_denomination_names_a_coin_with_no_series(db: Session) -> None:
    item = build_item(
        db,
        year_start=1964,
        denomination_id=code_id(db, Denomination, "usd_coin_0_50"),
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "1964 Half Dollar"


def _goldback(db: Session, face: str, label: str, series_label: str) -> InventoryItem:
    """A bullion Goldback of this face value, in a series of this name."""
    currency = Currency(code="gb_title_test", label="Goldback")
    db.add(currency)
    db.flush()
    denomination = Denomination(
        code=f"gb_title_test_{face.replace('.', '_')}",
        label=label,
        currency_id=currency.id,
        face_value=Decimal(face),
        kind=DenominationKind.coin,
    )
    series = Series(code="gb_title_series", label=series_label, applies_to="coin")
    db.add_all([denomination, series])
    db.flush()
    return build_item(
        db,
        item_kind_id=code_id(db, ItemKind, "bullion"),
        denomination_id=denomination.id,
        series_id=series.id,
        grade_id=None,
        year_start=None,
    )


def test_a_series_named_for_a_coins_face_unit_takes_its_amount(db: Session) -> None:
    """A ½ Goldback of the Florida Goldback is a ½ Florida Goldback."""
    item = _goldback(db, "0.5", "½ Goldback", "Florida Goldback")

    assert name_of(db, item) == "½ Florida Goldback"


def test_a_series_that_is_the_face_unit_is_not_said_twice(db: Session) -> None:
    """A 1 Goldback of the series Goldback is a 1 Goldback."""
    item = _goldback(db, "1", "1 Goldback", "Goldback")

    assert name_of(db, item) == "1 Goldback"


def test_a_worded_face_value_leaves_the_series_alone(db: Session) -> None:
    """A worded amount, Half Dollar's, is not added: the half keeps its name."""
    item = build_item(
        db,
        series_id=code_id(db, Series, "walking_liberty_half"),
        denomination_id=code_id(db, Denomination, "usd_coin_0_50"),
        grade_id=None,
        year_start=None,
    )

    assert name_of(db, item) == "Walking Liberty Half Dollar"


def test_a_self_graded_coin_does_not_name_the_owner_as_a_service(
    db: Session,
) -> None:
    """`SELF` is the owner's own opinion, not a service a buyer recognizes."""
    item = build_item(
        db,
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
        grading_service_id=code_id(db, GradingService, "SELF"),
    )

    assert composed_title(db, item) == "1921 Morgan Dollar MS64"


def test_a_set_is_named_by_its_form(db: Session) -> None:
    item = build_item(
        db,
        kind="set",
        title="Mint Set",
        year_start=1988,
        set_form_id=code_id(db, SetForm, "mint_set"),
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "1988 Mint Set"


@pytest.mark.parametrize(
    ("form", "series", "face", "title"),
    [
        (
            "coin_set",
            "kennedy_half",
            None,
            "1971 Kennedy Half Dollar Coin Set P, D & S",
        ),
        ("coin_set", None, "usd_coin_0_50", "1971 Half Dollar Coin Set P, D & S"),
        ("coin_set", None, None, "1971 Coin Set P, D & S"),
        # A mint's own set is known by its form, whatever else is recorded.
        ("proof_set", "kennedy_half", None, "1971 Proof Set P, D & S"),
    ],
)
def test_a_coin_set_says_which_coin_it_holds(
    db: Session, form: str, series: str | None, face: str | None, title: str
) -> None:
    item = build_item(
        db,
        kind="set",
        year_start=1971,
        set_form_id=code_id(db, SetForm, form),
        series_id=code_id(db, Series, series) if series else None,
        denomination_id=code_id(db, Denomination, face) if face else None,
        grade_id=None,
        strike_type_id=None,
    )
    db.add(CoinDetail(inventory_item_id=item.id, variety="P, D & S"))
    db.flush()
    db.refresh(item)

    assert composed_title(db, item) == title


def test_a_note_is_titled_by_series_face_value_and_type(db: Session) -> None:
    """``$1 Bill`` becomes ``$1`` beside the note type, as it is said."""
    item = build_item(
        db,
        kind="currency",
        title="$1 Bill",
        year_start=1935,
        denomination_id=code_id(db, Denomination, "usd_note_1"),
        grade_id=None,
        strike_type_id=None,
        grading_service_id=code_id(db, GradingService, "PMG"),
    )
    db.add(
        CurrencyDetail(
            inventory_item_id=item.id,
            series_year=1935,
            series_letter="A",
            note_type_id=code_id(db, NoteType, "silver_certificate"),
        )
    )
    db.flush()

    assert composed_title(db, item) == "Series 1935A $1 Silver Certificate PMG"


def test_an_unclassified_item_keeps_the_seller_wording(db: Session) -> None:
    """Nothing to compose from but a year: the seller's wording is the fallback."""
    item = build_item(
        db,
        title="Copper Round 1oz",
        year_start=2021,
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "Copper Round 1oz"


def test_a_foreign_coin_is_titled_with_its_country(db: Session) -> None:
    item = build_item(
        db,
        country_id=code_id(db, Country, "CA"),
        year_start=1964,
        denomination_id=code_id(db, Denomination, "usd_coin_0_50"),
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "1964 Canada Half Dollar"


def test_a_country_alone_does_not_make_a_title(db: Session) -> None:
    """A date and a country say where and when, not what a buyer searches for."""
    item = build_item(
        db,
        title="10 Corona Gold Coin",
        country_id=code_id(db, Country, "AT"),
        year_start=1912,
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "10 Corona Gold Coin"


def test_a_date_and_mint_mark_alone_do_not_make_a_title(db: Session) -> None:
    """A date, mint mark and grade name nothing a buyer searches for."""
    item = build_item(db, title="Silver dollar, S mint", year_start=1921)
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()

    assert composed_title(db, item) == "Silver dollar, S mint"


def test_a_note_known_only_by_its_years_keeps_the_wording(db: Session) -> None:
    item = build_item(
        db,
        kind="currency",
        title="Old note",
        year_start=1935,
        year_end=1940,
        grade_id=None,
        strike_type_id=None,
    )

    assert composed_title(db, item) == "Old note"


def test_the_endpoint_answers_per_item_and_skips_unknown_ids(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    item = build_item(
        db,
        description="",
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
    )

    response = client.get(
        "/api/offers/titles",
        params={"item_ids": [item.id, 999_999_999]},
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["titles"] == {str(item.id): "1921 Morgan Dollar MS64"}


def test_the_endpoint_is_for_the_owner_only(client: TestClient) -> None:
    response = client.get("/api/offers/titles", params={"item_ids": [1]})
    assert response.status_code == 401


def test_a_listing_starts_from_the_store_title_when_there_is_one(
    db: Session,
) -> None:
    """The owner's store title wins over the description and the facts."""
    item = build_item(
        db,
        description="1921 Morgan Dollar",
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
    )
    item.store_title = "  Bright 1921 Morgan  "

    assert suggested_title(db, item) == "Bright 1921 Morgan"


def test_a_listing_starts_from_the_description_without_a_store_title(
    db: Session,
) -> None:
    """The description is what the store heads the item with, so it leads."""
    item = build_item(
        db,
        description="1921 Morgan Dollar, toned",
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
    )

    assert suggested_title(db, item) == "1921 Morgan Dollar, toned"


def test_a_listing_with_no_wording_starts_from_the_facts(db: Session) -> None:
    """No store title and no description: the composed title."""
    item = build_item(
        db,
        description=" ",
        year_start=1921,
        series_id=code_id(db, Series, "morgan_dollar"),
    )

    assert suggested_title(db, item) == composed_title(db, item)
    assert suggested_title(db, item) == "1921 Morgan Dollar MS64"
