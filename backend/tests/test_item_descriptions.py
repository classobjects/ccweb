# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The description the item editor's Suggest button offers (`app.item_descriptions`).

In the owner's style: grade, designation, grading service and attributes
first, then year, face value and serial, then the note type and seal, then
the Friedberg number when known, then the certificate numbers -- no field
labels, district or signatures.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.item_descriptions import _without_serial, suggested_description
from app.models import (
    BullionForm,
    Catalog,
    CoinDetail,
    Country,
    Currency,
    CurrencyDetail,
    Denomination,
    DenominationKind,
    ErrorType,
    FedDistrict,
    FriedbergNumber,
    GradeDesignation,
    GradingService,
    InventoryItem,
    ItemAttribute,
    ItemAttributeLink,
    ItemCatalogNumber,
    ItemCertification,
    ItemError,
    Metal,
    NoteType,
    ReferenceMixin,
    SealColor,
    Series,
    SetForm,
    SignatureCombination,
    StorageForm,
    StrikeType,
)
from app.models.reference import Grade
from app.offer_titles import composed_title
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import code_id
from tests.conftest import build_item


def _label(db: Session, model: type[ReferenceMixin], code: str) -> str:
    """The label of the vocabulary value with this code."""
    return db.execute(select(model.label).where(model.code == code)).scalar_one()


def _short(grade_label: str) -> str:
    """A grade's label as a description writes it: Uncirculated as Unc."""
    return grade_label.replace("Uncirculated", "Unc")


def _note(db: Session, **overrides: object) -> InventoryItem:
    """A graded $1 note with its currency detail, the overrides applied."""
    fields: dict[str, object] = {
        "kind": "currency",
        "denomination_id": code_id(db, Denomination, "usd_note_1"),
        "grade_id": code_id(db, Grade, "N67"),
        "grade_designation_id": code_id(db, GradeDesignation, "EPQ"),
        "grading_service_id": code_id(db, GradingService, "PMG"),
        "year_start": None,
    }
    item = build_item(db, **{**fields, **overrides})
    signers = db.scalars(select(SignatureCombination)).first()
    assert signers is not None
    db.add(
        CurrencyDetail(
            inventory_item_id=item.id,
            note_type_id=code_id(db, NoteType, "frn"),
            seal_color_id=code_id(db, SealColor, "green"),
            fed_district_id=code_id(db, FedDistrict, "F"),
            signature_combination_id=signers.id,
            series_year=1999,
            serial_number="F12344321R",
        )
    )
    db.flush()
    db.refresh(item)
    return item


def _link(db: Session, item: InventoryItem, code: str) -> str:
    """Give the item the attribute with this code, and return its label."""
    attribute = db.scalars(
        select(ItemAttribute).where(ItemAttribute.code == code)
    ).one()
    db.add(ItemAttributeLink(inventory_item_id=item.id, item_attribute_id=attribute.id))
    db.flush()
    return attribute.label


def test_a_note_reads_as_the_owner_writes_it(db: Session) -> None:
    """The owner's own example of a note described well."""
    item = _note(db)
    radar = _link(db, item, "radar")
    assert radar.endswith(" Serial")
    assert suggested_description(db, item) == (
        f"{_short(_label(db, Grade, 'N67'))} EPQ PMG Radar 1999 $1 S/N F12344321R. "
        f"{_label(db, NoteType, 'frn')} {_label(db, SealColor, 'green')}."
    )


@pytest.mark.parametrize(
    ("code", "words"), [("frbn", "FRBN"), ("us_note", "Legal Tender")]
)
def test_a_note_type_is_named_as_pmg_names_it(
    db: Session, code: str, words: str
) -> None:
    """FRBN and Legal Tender, as on a PMG holder; the type keeps its label."""
    item = _note(db)
    assert item.currency_detail is not None
    item.currency_detail.note_type_id = code_id(db, NoteType, code)
    db.flush()
    text = suggested_description(db, item)
    assert text.endswith(f"S/N F12344321R. {words} {_label(db, SealColor, 'green')}.")
    assert _label(db, NoteType, code) not in text


def test_a_note_from_abroad_names_its_country(db: Session) -> None:
    item = _note(db, country_id=code_id(db, Country, "CA"))
    canada = _label(db, Country, "CA")
    assert f"1999 {canada} $1 S/N" in suggested_description(db, item)


@pytest.mark.parametrize(
    ("series_label", "expected"),
    [("Florida Goldback", "½ Florida Goldback"), ("Goldback", "½ Goldback")],
)
def test_a_series_named_for_the_face_values_unit_takes_its_place(
    db: Session, series_label: str, expected: str
) -> None:
    currency = Currency(code="gb_test", label="Goldback")
    db.add(currency)
    db.flush()
    half = Denomination(
        code="gb_test_0_5",
        label="½ Goldback",
        currency_id=currency.id,
        face_value=Decimal("0.5"),
        kind=DenominationKind.note,
    )
    series = Series(code="gb_series_test", label=series_label, applies_to="currency")
    db.add_all([half, series])
    db.flush()
    item = _note(db, denomination_id=half.id, series_id=series.id)
    text = suggested_description(db, item)
    assert f"1999 {expected} S/N" in text
    assert text.count("Goldback") == 1


def test_a_notes_design_series_follows_its_face_value(db: Session) -> None:
    item = _note(db, series_id=code_id(db, Series, "barr_note"))
    barr = _label(db, Series, "barr_note")
    assert f"1999 $1 {barr} S/N F12344321R." in suggested_description(db, item)


def test_a_design_series_an_attribute_has_named_is_not_said_twice(
    db: Session,
) -> None:
    star = _label(db, ItemAttribute, "star")
    series = Series(code="star_series_test", label=star, applies_to="currency")
    db.add(series)
    db.flush()
    item = _note(db, series_id=series.id)
    _link(db, item, "star")
    assert suggested_description(db, item).count(star) == 1


@pytest.mark.parametrize(
    ("code", "label"),
    [
        # Its series year and class are written already.
        ("series_1929_nbn_test", "Series 1999 Federal Reserve Note"),
        # Only the series again.
        ("only_the_year_test", "1999"),
    ],
)
def test_a_design_series_that_only_repeats_the_note_is_left_out(
    db: Session, code: str, label: str
) -> None:
    series = Series(code=code, label=label, applies_to="currency")
    db.add(series)
    db.flush()
    item = _note(db, series_id=series.id)
    assert suggested_description(db, item) == (
        f"{_short(_label(db, Grade, 'N67'))} EPQ PMG 1999 $1 S/N F12344321R. "
        f"{_label(db, NoteType, 'frn')} {_label(db, SealColor, 'green')}."
    )


def test_fancy_serial_is_left_out_beside_the_pattern_it_sums_up(db: Session) -> None:
    item = _note(db)
    radar = _link(db, item, "radar").removesuffix(" Serial")
    _link(db, item, "fancy_serial")
    text = suggested_description(db, item)
    assert f"EPQ PMG {radar} 1999" in text
    assert "Fancy" not in text


def test_fancy_serial_alone_is_still_said(db: Session) -> None:
    item = _note(db)
    fancy = _link(db, item, "fancy_serial").removesuffix(" Serial")
    assert f"EPQ PMG {fancy} 1999" in suggested_description(db, item)


def test_fancy_serial_is_said_beside_an_attribute_that_is_no_digit_pattern(
    db: Session,
) -> None:
    # A star, a low serial or No Motto says nothing of the digits' pattern, so
    # beside one of those "Fancy" is still the only word for it.
    item = _note(db)
    star = _link(db, item, "star")
    fancy = _link(db, item, "fancy_serial").removesuffix(" Serial")
    _link(db, item, "low_serial")
    text = suggested_description(db, item)
    assert star in text
    assert fancy in text


def test_no_district_signatures_or_labels(db: Session) -> None:
    text = suggested_description(db, _note(db))
    for left_out in ("District", "signatures", "Serial number", "Graded"):
        assert left_out not in text


def test_the_grading_service_follows_the_grade(db: Session) -> None:
    text = suggested_description(db, _note(db))
    assert text.startswith(f"{_short(_label(db, Grade, 'N67'))} EPQ PMG 1999 $1 ")


def test_the_owners_own_grading_is_no_service_to_name(db: Session) -> None:
    item = _note(db, grading_service_id=code_id(db, GradingService, "SELF"))
    text = suggested_description(db, item)
    assert text.startswith(f"{_short(_label(db, Grade, 'N67'))} EPQ 1999 $1 ")


def test_the_certificate_number_is_its_own_sentence_before_the_packing(
    db: Session,
) -> None:
    item = _note(db, storage_form_id=code_id(db, StorageForm, "strap"), piece_count=2)
    db.add(ItemCertification(inventory_item_id=item.id, cert_number="8012345-001"))
    db.flush()
    text = suggested_description(db, item)
    strap = _label(db, StorageForm, "strap")
    assert text.endswith(f"Green Seal. Cert #8012345-001. {strap} of 2.")


def _with_friedberg(db: Session, item: InventoryItem, status: str) -> None:
    """Give the note a (synthetic) Friedberg number with this status."""
    number = FriedbergNumber(fr_number="9901-F*")
    db.add(number)
    db.flush()
    assert item.currency_detail is not None
    item.currency_detail.friedberg_id = number.id
    item.currency_detail.friedberg_status = status
    db.flush()


@pytest.mark.parametrize("status", ["confirmed", "proposed"])
def test_a_known_friedberg_number_follows_the_seal_before_the_certificate(
    db: Session, status: str
) -> None:
    item = _note(db)
    db.add(ItemCertification(inventory_item_id=item.id, cert_number="8012345-001"))
    db.flush()
    _with_friedberg(db, item, status)
    text = suggested_description(db, item)
    assert text.endswith("Green Seal. Fr 9901-F*. Cert #8012345-001.")


@pytest.mark.parametrize("status", ["unknown", "conflicting"])
def test_a_friedberg_number_not_known_is_not_said(db: Session, status: str) -> None:
    item = _note(db)
    _with_friedberg(db, item, status)
    text = suggested_description(db, item)
    assert "9901" not in text
    assert text.endswith("Green Seal.")


def _national(db: Session, **bank: object) -> InventoryItem:
    """A National Bank Note with these bank fields (made-up bank and charter)."""
    item = _note(db)
    detail = item.currency_detail
    assert detail is not None
    detail.note_type_id = code_id(db, NoteType, "national_bank_note")
    detail.seal_color_id = code_id(db, SealColor, "brown")
    for column, value in bank.items():
        setattr(detail, column, value)
    db.flush()
    return item


@pytest.mark.parametrize(
    ("bank", "sentence"),
    [
        (
            {
                "bank_name": "The First NB",
                "bank_town": "Testville, Kentucky",
                "charter_number": 99001,
            },
            "The First NB, Testville, Kentucky. Charter 99001.",
        ),
        (
            {"bank_name": "The First NB", "bank_town": "Testville, Kentucky"},
            "The First NB, Testville, Kentucky.",
        ),
        ({"charter_number": 99001}, "Charter 99001."),
        ({"bank_name": "The First NB"}, "The First NB."),
        (
            {"bank_town": "Testville, Kentucky", "charter_number": 99001},
            "Testville, Kentucky. Charter 99001.",
        ),
    ],
)
def test_a_nationals_bank_and_charter_follow_its_class_and_seal(
    db: Session, bank: dict[str, object], sentence: str
) -> None:
    item = _national(db, **bank)
    words = _label(db, NoteType, "national_bank_note")
    seal = _label(db, SealColor, "brown")
    assert suggested_description(db, item).endswith(
        f"S/N F12344321R. {words} {seal}. {sentence}"
    )


def test_the_bank_comes_before_the_friedberg_number(db: Session) -> None:
    item = _national(db, bank_name="The First NB", charter_number=99001)
    _with_friedberg(db, item, "confirmed")
    seal = _label(db, SealColor, "brown")
    assert suggested_description(db, item).endswith(
        f"{seal}. The First NB. Charter 99001. Fr 9901-F*."
    )


def test_a_national_with_no_bank_recorded_says_nothing_of_one(db: Session) -> None:
    text = suggested_description(db, _national(db))
    assert text.endswith(f"{_label(db, SealColor, 'brown')}.")
    assert "Charter" not in text


def test_any_note_holding_a_bank_says_it(db: Session) -> None:
    """Said wherever recorded: a note whose type is not yet set, or is wrong."""
    item = _note(db)
    assert item.currency_detail is not None
    item.currency_detail.bank_name = "The First NB"
    db.flush()
    assert suggested_description(db, item).endswith("Green Seal. The First NB.")


def test_several_certificates_are_listed_in_the_order_recorded(db: Session) -> None:
    item = build_item(
        db,
        year_start=1975,
        series_id=code_id(db, Series, "roosevelt_dime"),
        grading_service_id=code_id(db, GradingService, "PCGS"),
        grade_id=None,
    )
    for number in ("44012345", "00012"):
        db.add(ItemCertification(inventory_item_id=item.id, cert_number=number))
    db.flush()
    text = suggested_description(db, item)
    assert text.startswith("PCGS 1975 ")
    assert text.endswith(" Certs #44012345, #00012.")


def test_the_editor_suggests_from_certificates_not_yet_saved(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item_id = _note(db).id
    db.commit()
    response = client.post(
        f"/api/inventory/{item_id}/suggested-description",
        headers=admin_headers,
        json={"changes": {"cert_numbers": ["8012345-001"]}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"].endswith(" Cert #8012345-001.")
    db.expire_all()
    held = db.scalars(
        select(ItemCertification).where(ItemCertification.inventory_item_id == item_id)
    ).all()
    assert held == []


def _catalog_number(
    db: Session, item: InventoryItem, catalog: str, number: str
) -> None:
    """Record one catalog number on the item."""
    db.add(
        ItemCatalogNumber(
            inventory_item_id=item.id,
            catalog_id=code_id(db, Catalog, catalog),
            number=number,
        )
    )
    db.flush()


def test_catalog_numbers_follow_the_friedberg_number_by_catalog_name(
    db: Session,
) -> None:
    item = _note(db)
    db.add(ItemCertification(inventory_item_id=item.id, cert_number="8012345-001"))
    _with_friedberg(db, item, "confirmed")
    _catalog_number(db, item, "criswell", "NC-125")
    _catalog_number(db, item, "pick", "123a")
    text = suggested_description(db, item)
    assert text.endswith(
        "Green Seal. Fr 9901-F*. Criswell NC-125, Pick 123a. Cert #8012345-001."
    )


def test_a_coin_names_its_catalog_numbers_before_its_certificate(db: Session) -> None:
    item = build_item(db, source_title="1882 Spain")
    db.add(ItemCertification(inventory_item_id=item.id, cert_number="44012345"))
    _catalog_number(db, item, "km", "688")
    text = suggested_description(db, item)
    assert text.endswith("KM (Krause) 688. Cert #44012345.")


def test_the_editor_suggests_from_a_friedberg_number_held_for_save(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """A number chosen in the lookup is attached only by Save; Suggest says it."""
    item = _note(db)
    number = FriedbergNumber(fr_number="9902-G")
    db.add(number)
    db.commit()
    item_id, number_id = item.id, number.id

    response = client.post(
        f"/api/inventory/{item_id}/suggested-description",
        headers=admin_headers,
        json={
            "changes": {},
            "friedberg": {"friedberg_id": number_id, "status": "proposed"},
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["description"].endswith("Green Seal. Fr 9902-G.")
    db.expire_all()
    detail = db.get(CurrencyDetail, item_id)
    assert detail is not None
    # Nothing was attached: the dry run is rolled back.
    assert detail.friedberg_id is None


def test_a_coin_made_a_note_is_described_and_saved_with_its_friedberg_number(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """A bill entered as a coin: the kind and the number go in one edit."""
    item = build_item(db, source_title="1957 $1 blue seal")
    number = FriedbergNumber(fr_number="9902")
    db.add(number)
    db.commit()
    url = f"/api/inventory/{item.id}"
    changes = {"item_kind": "currency", "denomination": "usd_note_1"}
    held = {"friedberg_id": number.id, "status": "proposed"}

    suggested = client.post(
        f"{url}/suggested-description",
        headers=admin_headers,
        json={"changes": changes, "friedberg": held},
    )
    assert suggested.status_code == 200, suggested.text
    assert "Fr 9902" in suggested.json()["description"]

    version = client.get(url, headers=admin_headers).json()["version"]
    saved = client.patch(
        url, headers=admin_headers, json={**changes, "version": version}
    )
    assert saved.status_code == 200, saved.text
    attached = client.post(f"{url}/friedberg", headers=admin_headers, json=held)
    assert attached.status_code == 200, attached.text
    assert attached.json()["fr_number"] == "9902"


def test_the_editor_suggests_without_a_friedberg_number_held_cleared(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db)
    _with_friedberg(db, item, "confirmed")
    db.commit()

    response = client.post(
        f"/api/inventory/{item.id}/suggested-description",
        headers=admin_headers,
        json={"changes": {}, "friedberg": {"friedberg_id": None}},
    )

    assert response.status_code == 200, response.text
    assert "9901" not in response.json()["description"]


@pytest.mark.parametrize(
    ("held", "reason"),
    [
        ({"friedberg_id": 987654321}, "Unknown friedberg_id"),
        ({"friedberg_id": 1, "status": "unknown"}, "Unknown friedberg_status"),
    ],
)
def test_a_held_friedberg_number_that_cannot_be_attached_is_refused(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    held: dict[str, object],
    reason: str,
) -> None:
    item = _note(db)
    db.commit()
    response = client.post(
        f"/api/inventory/{item.id}/suggested-description",
        headers=admin_headers,
        json={"changes": {}, "friedberg": held},
    )
    assert response.status_code == 422
    assert reason in response.text


def test_the_editor_suggests_from_catalog_numbers_not_yet_saved(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item_id = _note(db).id
    db.commit()
    response = client.post(
        f"/api/inventory/{item_id}/suggested-description",
        headers=admin_headers,
        json={
            "changes": {
                "catalog_numbers": [{"catalog": "criswell", "number": "NC-125"}]
            }
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"].endswith(" Criswell NC-125.")


def test_errors_are_promoted_beside_the_attributes(db: Session) -> None:
    item = _note(db)
    star = _link(db, item, "star")
    radar = _link(db, item, "radar").removesuffix(" Serial")
    error = db.scalars(select(ErrorType).order_by(ErrorType.id)).first()
    assert error is not None
    db.add(ItemError(inventory_item_id=item.id, error_type_id=error.id, details="left"))
    db.flush()
    text = suggested_description(db, item)
    grade = _short(_label(db, Grade, "N67"))
    # Right after the grade, before what the note is: the attributes, then
    # the error with its details.
    assert text.startswith(f"{grade} EPQ PMG ")
    features = text.removeprefix(f"{grade} EPQ PMG ").split(" 1999 $1")[0]
    assert features in (
        f"{star}, {radar}, {error.label} (left)",
        f"{radar}, {star}, {error.label} (left)",
    )
    assert text.endswith("Green Seal.")


def test_a_coin_leads_with_its_name_then_its_metal(db: Session) -> None:
    item = build_item(
        db,
        year_start=1947,
        series_id=code_id(db, Series, "morgan_dollar"),
        metal_id=code_id(db, Metal, "silver"),
        fine_weight_ozt=Decimal("0.773400"),
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == (
        f"1947 {_label(db, Series, 'morgan_dollar')}. "
        f"{_label(db, Metal, 'silver')}, 0.7734 ozt fine."
    )


def test_a_bullion_serial_ends_the_first_sentence(db: Session) -> None:
    """As a note's does: what identifies the piece, then its metal.

    Its year is written though nothing names the piece: the owner does not
    want a description to lose the year.
    """
    item = build_item(
        db,
        year_start=2024,
        metal_id=code_id(db, Metal, "gold"),
        fine_weight_ozt=Decimal("1.000000"),
        grading_service_id=None,
        grade_id=None,
    )
    db.add(CoinDetail(inventory_item_id=item.id, serial_number="PAMP-0042"))
    db.flush()
    db.refresh(item)
    assert suggested_description(db, item) == (
        f"2024 S/N PAMP-0042. {_label(db, Metal, 'gold')}, 1 ozt fine."
    )


def test_a_round_is_named_by_its_bullion_form(db: Session) -> None:
    """``Copper Round``: the form is what a piece with no series is."""
    item = build_item(
        db,
        kind="bullion",
        bullion_form_id=code_id(db, BullionForm, "copper_round"),
        metal_id=code_id(db, Metal, "copper"),
        fine_weight_ozt=Decimal("0.999000"),
        year_start=None,
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == (
        f"{_label(db, BullionForm, 'copper_round')}. "
        f"{_label(db, Metal, 'copper')}, 0.999 ozt fine."
    )
    assert _label(db, BullionForm, "copper_round") in composed_title(db, item)


def test_a_round_carrying_a_coins_design_is_still_a_round(db: Session) -> None:
    """A Walking Liberty round is not a half dollar: its form follows the series."""
    item = build_item(
        db,
        kind="bullion",
        series_id=code_id(db, Series, "walking_liberty_half"),
        bullion_form_id=code_id(db, BullionForm, "copper_round"),
        metal_id=code_id(db, Metal, "copper"),
        year_start=None,
        grading_service_id=None,
        grade_id=None,
    )
    series = _label(db, Series, "walking_liberty_half")
    form = _label(db, BullionForm, "copper_round")
    assert suggested_description(db, item).startswith(f"{series} {form}. ")


def test_a_bullion_product_is_not_named_twice(db: Session) -> None:
    """A Silver Eagle form beside a series already naming it adds nothing."""
    item = build_item(
        db,
        kind="bullion",
        series_id=code_id(db, Series, "morgan_dollar"),
        bullion_form_id=code_id(db, BullionForm, "silver_eagle"),
        year_start=None,
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == f"{_label(db, Series, 'morgan_dollar')}."


def _designation(db: Session, code: str, label: str) -> int:
    """A designation added by hand, whose code is not its abbreviation."""
    row = GradeDesignation(code=code, label=label, source="manual")
    db.add(row)
    db.flush()
    return row.id


def _proof(db: Session, designation_id: int, strike: str = "proof") -> InventoryItem:
    """A 68 coin of this strike, with this designation."""
    return build_item(
        db,
        year_start=1959,
        series_id=code_id(db, Series, "washington_quarter"),
        grade_id=code_id(db, Grade, "68"),
        strike_type_id=code_id(db, StrikeType, strike),
        grade_designation_id=designation_id,
        grading_service_id=None,
    )


def test_a_designation_naming_the_strike_stands_by_the_number(db: Session) -> None:
    """PF (Proof) on a proof is the holder's prefix: "PF (Proof) 68", once."""
    item = _proof(db, _designation(db, "pf_test", "PF (Proof)"))
    text = suggested_description(db, item)
    assert text.startswith("PF (Proof) 68 1959")
    assert "pf_test" not in text
    assert "PR68" not in text
    assert "PMG" not in composed_title(db, item)
    assert "PF (Proof) 68" in composed_title(db, item)


def test_a_designation_is_written_by_its_abbreviation_not_its_code(
    db: Session,
) -> None:
    """A hand-added designation's code is a database key, not what is written."""
    item = _proof(db, _designation(db, "xd_test", "XD (Extra Deep)"))
    text = suggested_description(db, item)
    assert text.startswith("PR68 XD 1959")
    assert "xd_test" not in text
    assert "PR68 XD" in composed_title(db, item)


def test_a_coins_variety_follows_its_name(db: Session) -> None:
    """An overmintmark is entered as the variety and read after the name.

    "O/S" goes in Variety, and the description and the listing title both
    carry it.
    """
    item = build_item(
        db,
        year_start=1900,
        series_id=code_id(db, Series, "morgan_dollar"),
        metal_id=code_id(db, Metal, "silver"),
        fine_weight_ozt=Decimal("0.773440"),
        grading_service_id=None,
        grade_id=None,
    )
    db.add(CoinDetail(inventory_item_id=item.id, variety="O/S"))
    db.commit()
    db.refresh(item)

    assert suggested_description(db, item) == (
        f"1900 {_label(db, Series, 'morgan_dollar')} O/S. "
        f"{_label(db, Metal, 'silver')}, 0.77344 ozt fine."
    )
    assert "Morgan Dollar O/S" in composed_title(db, item)


def test_a_rounds_design_comes_before_its_name(db: Session) -> None:
    """A round is known by its design, so its variety leads."""
    item = build_item(
        db,
        kind="bullion",
        year_start=None,
        grading_service_id=None,
        grade_id=None,
        bullion_form_id=code_id(db, BullionForm, "copper_round"),
        metal_id=code_id(db, Metal, "copper"),
    )
    db.add(CoinDetail(inventory_item_id=item.id, variety="F-15 Eagle Air Force"))
    db.flush()
    db.refresh(item)
    form = _label(db, BullionForm, "copper_round")
    assert suggested_description(db, item).startswith(f"F-15 Eagle Air Force {form}.")
    assert composed_title(db, item).startswith(f"F-15 Eagle Air Force {form}")
    item.year_start = 2026
    db.flush()
    assert composed_title(db, item).startswith(f"2026 F-15 Eagle Air Force {form}")


def test_a_variety_the_name_already_says_is_not_said_twice(db: Session) -> None:
    """A variety entered as the series' own words adds nothing after it.

    CC-005959 held "Egyptian Eye of Ra" as both series and variety, and read
    "2025 Egyptian Eye of Ra Egyptian Eye of Ra".
    """
    item = build_item(
        db,
        year_start=1900,
        series_id=code_id(db, Series, "morgan_dollar"),
        grading_service_id=None,
        grade_id=None,
    )
    db.add(CoinDetail(inventory_item_id=item.id, variety="morgan dollar"))
    db.commit()
    db.refresh(item)

    name = _label(db, Series, "morgan_dollar")
    assert suggested_description(db, item) == f"1900 {name}."
    assert composed_title(db, item) == f"1900 {name}"


def test_a_foreign_coin_names_its_country_before_what_it_is(db: Session) -> None:
    item = build_item(
        db,
        country_id=code_id(db, Country, "AT"),
        year_start=1912,
        denomination_id=code_id(db, Denomination, "usd_coin_0_50"),
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == (
        f"1912 {_label(db, Country, 'AT')} {_label(db, Denomination, 'usd_coin_0_50')}."
    )


def test_a_foreign_coin_with_no_series_or_face_value_is_its_year_and_country(
    db: Session,
) -> None:
    """Its country is what is known of it: the year is not dropped with the name."""
    item = build_item(
        db,
        country_id=code_id(db, Country, "AT"),
        year_start=1912,
        metal_id=code_id(db, Metal, "gold"),
        fine_weight_ozt=Decimal("0.098020"),
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == (
        f"1912 {_label(db, Country, 'AT')}. "
        f"{_label(db, Metal, 'gold')}, 0.09802 ozt fine."
    )


@pytest.mark.parametrize("country", ["US", "XX", None])
def test_no_country_is_named_at_home_or_when_it_is_not_known(
    db: Session, country: str | None
) -> None:
    item = build_item(
        db,
        country_id=None if country is None else code_id(db, Country, country),
        year_start=1912,
        metal_id=code_id(db, Metal, "gold"),
        grading_service_id=None,
        grade_id=None,
    )
    assert suggested_description(db, item) == f"1912. {_label(db, Metal, 'gold')}."


def test_an_item_with_nothing_recorded_gets_an_empty_suggestion(db: Session) -> None:
    item = build_item(
        db,
        year_start=None,
        denomination_id=None,
        series_id=None,
        grade_id=None,
        grading_service_id=None,
    )
    assert suggested_description(db, item) == ""


def test_the_listing_title_carries_the_designation(db: Session) -> None:
    item = _note(db)
    assert composed_title(db, item).endswith(f"PMG {_label(db, Grade, 'N67')} EPQ")


def test_the_route_writes_nothing(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item_id = _note(db).id
    db.commit()
    item = db.get(InventoryItem, item_id)
    assert item is not None
    before = (item.version, item.description)
    response = client.get(
        f"/api/inventory/{item_id}/suggested-description", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    assert "1999 $1 S/N F12344321R" in response.json()["description"]
    db.expire_all()
    item = db.get(InventoryItem, item_id)
    assert item is not None
    assert item.version == before[0]
    assert item.description == before[1]


@pytest.mark.parametrize(
    ("label", "written"),
    [
        ("Radar Serial", "Radar"),
        ("Super  Radar \t Serial", "Super  Radar"),
        # All of a run of space goes with the noun, wherever the run begins.
        ("  Serial", ""),
        ("Radar" + " " * 200 + "Serial", "Radar"),
        # Only the noun at the very end, and only after space.
        ("Serial", "Serial"),
        ("Serial Number", "Serial Number"),
        ("Radar Serial ", "Radar Serial "),
        ("RadarSerial", "RadarSerial"),
        ("Radar serial", "Radar serial"),
        ("Low Serial Serial", "Low Serial"),
        # A line break counts as space before the noun, and one closing the
        # label is kept.
        ("Radar\nSerial", "Radar"),
        ("Radar \x0b\xa0Serial", "Radar"),
        ("Radar Serial\n", "Radar\n"),
        ("Serial\n", "Serial\n"),
        ("Radar Serial\n\n", "Radar Serial\n\n"),
    ],
)
def test_a_serial_feature_s_label_loses_the_noun_it_ends_in(
    label: str, written: str
) -> None:
    assert _without_serial(label) == written


def test_a_note_in_a_strap_ends_with_its_packaging(db: Session) -> None:
    item = _note(db, storage_form_id=code_id(db, StorageForm, "strap"), piece_count=100)
    assert suggested_description(db, item).endswith(
        f"{_label(db, SealColor, 'green')}. {_label(db, StorageForm, 'strap')} of 100."
    )


def test_a_roll_of_coins_says_so_after_its_metal(db: Session) -> None:
    item = build_item(
        db,
        year_start=1947,
        series_id=code_id(db, Series, "morgan_dollar"),
        metal_id=code_id(db, Metal, "silver"),
        grading_service_id=None,
        grade_id=None,
        storage_form_id=code_id(db, StorageForm, "roll"),
        piece_count=20,
    )
    assert suggested_description(db, item) == (
        f"1947 {_label(db, Series, 'morgan_dollar')}. "
        f"{_label(db, Metal, 'silver')}. {_label(db, StorageForm, 'roll')} of 20."
    )


@pytest.mark.parametrize(
    ("form", "pieces", "ending"),
    [
        # One piece kept singly is every item that says nothing about it.
        ("single", 1, "Morgan Dollar."),
        # Loose: a count and no form.
        ("single", 12, "Morgan Dollar. 12 pieces."),
        # A holder with one piece in it is named without a count.
        ("box", 1, "Morgan Dollar. Box."),
        # An album is where the owner keeps a coin, not what it is sold in:
        # it goes unsaid, as a single does, and only a count is told.
        ("album", 1, "Morgan Dollar."),
        ("album", 12, "Morgan Dollar. 12 pieces."),
    ],
)
def test_packaging_is_said_only_where_it_says_something(
    db: Session, form: str, pieces: int, ending: str
) -> None:
    item = build_item(
        db,
        year_start=None,
        series_id=code_id(db, Series, "morgan_dollar"),
        grading_service_id=None,
        grade_id=None,
        storage_form_id=code_id(db, StorageForm, form),
        piece_count=pieces,
    )
    expected = ending.replace("Morgan Dollar", _label(db, Series, "morgan_dollar"))
    expected = expected.replace("Box", _label(db, StorageForm, "box"))
    assert suggested_description(db, item) == expected


def test_a_set_kept_as_that_set_is_not_named_twice(db: Session) -> None:
    item = build_item(
        db,
        kind="set",
        year_start=2019,
        set_form_id=code_id(db, SetForm, "proof_set"),
        series_id=None,
        denomination_id=None,
        grading_service_id=None,
        grade_id=None,
        storage_form_id=code_id(db, StorageForm, "proof_set"),
        piece_count=1,
    )
    assert suggested_description(db, item) == (
        f"2019 {_label(db, SetForm, 'proof_set')}."
    )


def test_suggest_describes_a_storage_form_chosen_but_not_saved(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item_id = _note(db).id
    db.commit()
    response = client.post(
        f"/api/inventory/{item_id}/suggested-description",
        json={"changes": {"storage_form": "strap", "piece_count": 100}},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"].endswith(
        f"{_label(db, StorageForm, 'strap')} of 100."
    )
