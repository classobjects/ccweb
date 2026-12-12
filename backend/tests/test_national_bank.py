# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A National Bank Note's charter number, bank name and bank town.

A National's value depends heavily on the bank that issued it and its
charter, so the three are recorded on the note's currency detail. The bank
and charter here are made up.
"""

from __future__ import annotations

import pytest
from app.models import CurrencyDetail, PurchaseOrder
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.builders import build_purchase_order, patch_current
from tests.test_inventory_search import note, search


def _order(db: Session) -> PurchaseOrder:
    """A purchase for the test's notes to be entered on."""
    return build_purchase_order(db, vendor_name="Nationals Vendor")


def _create(
    client: TestClient, headers: dict[str, str], db: Session, **fields: object
) -> dict[str, object]:
    """Enter a Series 1929 note through the API; the created item's body."""
    body = {
        "purchase_order_id": _order(db).id,
        "source_title": "t",
        "item_kind": "currency",
        "series_year": 1929,
        **fields,
    }
    response = client.post("/api/inventory", json=body, headers=headers)
    assert response.status_code == 201, response.text
    created: dict[str, object] = response.json()
    return created


def _bank(body: dict[str, object]) -> tuple[object, object, object]:
    """The charter, bank and town a response holds."""
    return body["charter_number"], body["bank_name"], body["bank_town"]


def test_the_bank_fields_are_entered_and_read_back(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create(
        client,
        admin_headers,
        db,
        note_type="national_bank_note",
        charter_number=99001,
        bank_name="  The First NB  ",
        bank_town=" Testville, Kentucky ",
    )
    assert _bank(created) == (99001, "The First NB", "Testville, Kentucky")
    detail = client.get(f"/api/inventory/{created['id']}", headers=admin_headers)
    assert _bank(detail.json()) == (99001, "The First NB", "Testville, Kentucky")


def test_the_bank_fields_are_edited_and_cleared(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create(client, admin_headers, db, note_type="national_bank_note")
    assert _bank(created) == (None, None, None)
    url = f"/api/inventory/{created['id']}"

    edited = patch_current(
        client,
        url,
        json={"charter_number": 99002, "bank_name": "The Second NB", "bank_town": "X"},
        headers=admin_headers,
    )
    assert edited.status_code == 200, edited.text
    read = client.get(url, headers=admin_headers).json()
    assert _bank(read) == (99002, "The Second NB", "X")

    # Blank is none, as a cleared box sends it.
    cleared = patch_current(
        client,
        url,
        json={"charter_number": None, "bank_name": "  ", "bank_town": ""},
        headers=admin_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert _bank(client.get(url, headers=admin_headers).json()) == (None, None, None)


@pytest.mark.parametrize(
    "fields",
    [
        {"charter_number": 0},
        {"charter_number": 100000},
        {"bank_name": "B" * 201},
        {"bank_town": "T" * 101},
    ],
)
def test_a_value_out_of_range_is_refused(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    fields: dict[str, object],
) -> None:
    response = client.post(
        "/api/inventory",
        json={
            "purchase_order_id": _order(db).id,
            "source_title": "t",
            "item_kind": "currency",
            **fields,
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    assert next(iter(fields)) in response.text


@pytest.mark.parametrize("field", ["charter_number", "bank_name", "bank_town"])
def test_a_coin_is_refused_the_bank_fields_on_entry(
    client: TestClient, admin_headers: dict[str, str], db: Session, field: str
) -> None:
    value: object = 99003 if field == "charter_number" else "Somewhere"
    refused = client.post(
        "/api/inventory",
        json={
            "purchase_order_id": _order(db).id,
            "source_title": "t",
            "item_kind": "coin",
            field: value,
        },
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert field in refused.text


def test_a_coin_is_refused_the_bank_fields_on_edit(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = client.post(
        "/api/inventory",
        json={
            "purchase_order_id": _order(db).id,
            "source_title": "t",
            "item_kind": "coin",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    refused = patch_current(
        client,
        f"/api/inventory/{created.json()['id']}",
        json={"bank_name": "The First NB"},
        headers=admin_headers,
    )
    assert refused.status_code == 422
    assert "bank_name" in refused.text
    assert "not banknotes" in refused.text


def test_the_database_refuses_a_charter_out_of_range(db: Session) -> None:
    item = note(db, source_title="t")
    detail = db.get(CurrencyDetail, item.id)
    assert detail is not None
    detail.charter_number = 0
    with pytest.raises(IntegrityError, match="ck_currency_detail_charter_number"):
        db.flush()
    db.rollback()


def test_the_free_text_search_finds_a_note_by_its_bank_or_town(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wanted = note(db, source_title="1", description="Lot #1")
    other = note(db, source_title="1", description="Lot #2")
    for item, bank, town in (
        (wanted, "The Zebulon NB", "Quuxville, Kentucky"),
        (other, "The Merchants NB", "Elsewhere, Ohio"),
    ):
        detail = db.get(CurrencyDetail, item.id)
        assert detail is not None
        detail.bank_name = bank
        detail.bank_town = town
    db.commit()

    def found(q: str) -> set[int]:
        """The ids of the notes a free-text search returns."""
        body = search(client, "currency", admin_headers, q=q).json()
        return {r["id"] for r in body["rows"]}

    assert found("zebulon") == {wanted.id}
    assert found("quuxville") == {wanted.id}
    assert found("NB") >= {wanted.id, other.id}
