# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The PMG certs import: population and a National's bank, from saved cert pages.

The owner's browser saves the pages (docs/pmg-submission-results.md, step
3); the console uploads that file, previews what it would change, and
applies the changes chosen. Every page here is synthetic; the invoice
numbers are past any PMG has issued.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from app.models import (
    CurrencyDetail,
    GradingService,
    InventoryItem,
    ItemCertification,
    ItemFieldChange,
    ItemKind,
    NoteType,
)
from app.routers import pmg_certs
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id
from tests.conftest import build_listing

PREVIEW = "/api/pmg-certs/preview"
APPLY = "/api/pmg-certs/apply"

NATIONAL = "The First NB Testville Kentucky, $10 1929 Ty. 1 Small Size"


def _page(
    cert: str, title: str = NATIONAL, at_grade: str = "531", higher: str = "6,012"
) -> dict[str, object]:
    """One saved cert page, as the console script writes it."""
    population = (
        f"Total Graded by PMG In 30EPQ: {at_grade} In Higher Grades: {higher} "
        if at_grade
        else ""
    )
    return {
        "path": f"/certlookup/{cert}/30/",
        "status": 200,
        "title": "Cert lookup",
        "imgs": [],
        "text": (
            "Your search activity has exceeded our limits PMG Cert: "
            f"{cert} Note Description: {title} Note #: 1801-1 Serial #: B1 "
            f"Grade: 30 EPQ Grade Date 2026-12-01 {population}"
            "If the information displayed above is incorrect"
        ),
    }


def _note(
    db: Session,
    cert: str,
    *,
    grader: str = "PMG",
    note_type: str | None = "national_bank_note",
    **detail: object,
) -> InventoryItem:
    """A graded banknote holding one certificate."""
    item = build_bare_item(
        db,
        item_kind_id=code_id(db, ItemKind, "currency"),
        grading_service_id=code_id(db, GradingService, grader),
        description="",
    )
    db.add(
        CurrencyDetail(
            inventory_item_id=item.id,
            series_year=1929,
            note_type_id=code_id(db, NoteType, note_type) if note_type else None,
            **detail,
        )
    )
    db.add(
        ItemCertification(
            inventory_item_id=item.id,
            grading_service_id=item.grading_service_id,
            cert_number=cert,
        )
    )
    db.commit()
    db.refresh(item)
    return item


def _preview(
    client: TestClient, headers: dict[str, str], pages: object
) -> dict[str, Any]:
    """The preview of these pages uploaded as the saved file; its body."""
    response = client.post(
        PREVIEW,
        files={
            "file": ("pmg-9900001-certs.json", json.dumps(pages), "application/json")
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _row(body: dict[str, Any], item: InventoryItem) -> dict[str, Any]:
    """The preview's row for one item."""
    rows = [row for row in body["rows"] if row["item_id"] == item.id]
    assert len(rows) == 1, body
    return rows[0]


def test_the_preview_matches_a_cert_with_or_without_its_dash(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    dashed = _note(db, "9900001-001")
    typed = _note(db, "9900001002")
    body = _preview(
        client,
        admin_headers,
        [_page("9900001-001"), _page("9900001-002", at_grade="7", higher="12")],
    )
    assert body["pages"] == 2
    assert body["unmatched"] == []
    first = _row(body, dashed)
    assert first["cert"] == "9900001-001"
    assert first["cert_number"] == "9900001-001"
    assert first["item_code"] == dashed.item_code
    assert (first["pop_at_grade"], first["pop_higher"]) == (None, None)
    assert (first["new_pop_at_grade"], first["new_pop_higher"]) == (531, 6012)
    second = _row(body, typed)
    assert second["cert_number"] == "9900001002"
    assert (second["new_pop_at_grade"], second["new_pop_higher"]) == (7, 12)


def test_the_preview_proposes_a_national_s_bank_and_town(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    national = _note(db, "9900001-001", bank_name="The Old NB")
    other = _note(db, "9900001-002", note_type="frn")
    body = _preview(client, admin_headers, [_page("9900001-001"), _page("9900001-002")])
    row = _row(body, national)
    assert (row["bank_name"], row["bank_town"]) == ("The Old NB", None)
    assert (row["new_bank_name"], row["new_bank_town"]) == (
        "The First NB",
        "Testville, Kentucky",
    )
    # Not a National: its population is offered, its bank is not.
    row = _row(body, other)
    assert row["new_pop_at_grade"] == 531
    assert (row["new_bank_name"], row["new_bank_town"]) == (None, None)


def test_a_description_that_does_not_split_proposes_no_bank(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    body = _preview(
        client,
        admin_headers,
        [
            _page(
                "9900001-001",
                title="North Carolina, Raleigh, $3 1863 Obsolete Bank Note",
            )
        ],
    )
    assert _row(body, item)["new_bank_name"] is None


def test_the_preview_lists_the_certs_no_pmg_note_holds(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    _note(db, "9900001-001", grader="PCGS")
    deleted = _note(db, "9900001-002")
    deleted.deleted_at = deleted.created_at
    db.commit()
    body = _preview(
        client,
        admin_headers,
        [_page("9900001-001"), _page("9900001-002"), _page("9900001-003")],
    )
    assert body["rows"] == []
    assert body["unmatched"] == ["9900001-001", "9900001-002", "9900001-003"]


def test_the_preview_says_which_notes_are_for_sale(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    build_listing(db, inventory_item_id=item.id)
    body = _preview(client, admin_headers, [_page("9900001-001")])
    assert _row(body, item)["for_sale"] is True


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (b"not json", "not JSON"),
        (b'{"path": "/x/"}', "list of pages"),
        (b"[]", "no PMG cert page"),
        (json.dumps([{"text": "Blocked"}]).encode(), "no PMG cert page"),
        (b"\xff\xfe", "not JSON"),
    ],
)
def test_the_preview_refuses_anything_but_the_saved_file(
    client: TestClient,
    admin_headers: dict[str, str],
    content: bytes,
    says: str,
) -> None:
    response = client.post(
        PREVIEW, files={"file": ("x.json", content)}, headers=admin_headers
    )
    assert response.status_code == 422
    assert says in response.json()["detail"]


def test_the_preview_refuses_a_file_over_the_cap(
    client: TestClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pmg_certs, "MAX_FILE_BYTES", 100)
    content = json.dumps([_page("9900001-001")]).encode()
    response = client.post(
        PREVIEW, files={"file": ("x.json", content)}, headers=admin_headers
    )
    assert response.status_code == 422
    assert "larger than" in response.json()["detail"]


def test_both_routes_are_the_manager_s(
    client: TestClient, customer_headers: dict[str, str]
) -> None:
    files = {"file": ("x.json", b"[]")}
    assert client.post(PREVIEW, files=files).status_code == 401
    assert (
        client.post(PREVIEW, files=files, headers=customer_headers).status_code == 403
    )
    body = {"pop_as_of": "2026-12-04", "changes": []}
    assert client.post(APPLY, json=body).status_code == 401
    assert client.post(APPLY, json=body, headers=customer_headers).status_code == 403


def _bank_change(
    name: str = "The First NB",
    town: str = "Testville, Kentucky",
    was: tuple[str | None, str | None] = (None, None),
) -> dict[str, object]:
    """A bank change as the console sends it from the preview."""
    return {
        "bank_name": name,
        "bank_town": town,
        "was_bank_name": was[0],
        "was_bank_town": was[1],
    }


def _apply(
    client: TestClient,
    headers: dict[str, str],
    changes: list[dict[str, object]],
    **extra: object,
) -> Response:
    """Apply these changes, read on 2026-12-04."""
    return client.post(
        APPLY,
        json={"pop_as_of": "2026-12-04", "changes": changes, **extra},
        headers=headers,
    )


def _cert(db: Session, item: InventoryItem) -> ItemCertification:
    """The item's one certificate, as stored now."""
    db.expire_all()
    return db.scalars(
        select(ItemCertification).where(ItemCertification.inventory_item_id == item.id)
    ).one()


def _changes(db: Session, item: InventoryItem) -> dict[str, tuple[object, object]]:
    """The item's logged field changes: field to (old, new)."""
    rows = db.scalars(
        select(ItemFieldChange).where(ItemFieldChange.inventory_item_id == item.id)
    )
    return {row.field_name: (row.old_value, row.new_value) for row in rows}


def test_apply_writes_the_population_with_the_date_sent(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001002")
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001002",
                "population": {"pop_at_grade": 531, "pop_higher": 6012},
            }
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "populations": 1,
        "banks": 0,
        "items": [item.item_code],
    }
    cert = _cert(db, item)
    assert (cert.pop_at_grade, cert.pop_higher, str(cert.pop_as_of)) == (
        531,
        6012,
        "2026-12-04",
    )


def test_apply_writes_the_bank_as_an_edit_does(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    version = item.version
    response = _apply(
        client,
        admin_headers,
        [{"item_id": item.id, "cert_number": "9900001-001", "bank": _bank_change()}],
    )
    assert response.status_code == 200, response.text
    assert response.json()["banks"] == 1
    db.expire_all()
    detail = db.get_one(CurrencyDetail, item.id)
    assert (detail.bank_name, detail.bank_town) == (
        "The First NB",
        "Testville, Kentucky",
    )
    # In the item's history, its version moved, and the blank description
    # is written from the record, the bank in it -- as an edit leaves it.
    logged = _changes(db, item)
    assert logged["bank_name"] == (None, "The First NB")
    assert logged["bank_town"] == (None, "Testville, Kentucky")
    refreshed = db.get_one(InventoryItem, item.id)
    assert refreshed.version != version
    assert "The First NB, Testville, Kentucky" in refreshed.description


def test_a_population_survives_a_later_note_s_bank_edit(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """The edit's steps expire the session; a population set before is kept."""
    first = _note(db, "9900001-001")
    second = _note(db, "9900001-002")
    population = {"pop_at_grade": 531, "pop_higher": 6012}
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": first.id,
                "cert_number": "9900001-001",
                "population": population,
            },
            {
                "item_id": second.id,
                "cert_number": "9900001-002",
                "population": population,
                "bank": _bank_change(),
            },
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "populations": 2,
        "banks": 1,
        "items": [first.item_code, second.item_code],
    }
    for item in (first, second):
        assert _cert(db, item).pop_at_grade == 531


def test_apply_refuses_a_bank_changed_since_the_preview(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001", bank_name="Typed meanwhile")
    response = _apply(
        client,
        admin_headers,
        [{"item_id": item.id, "cert_number": "9900001-001", "bank": _bank_change()}],
    )
    assert response.status_code == 409
    assert item.item_code in response.json()["detail"]


def test_apply_asks_before_changing_a_note_for_sale(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    build_listing(db, inventory_item_id=item.id)
    change = [
        {"item_id": item.id, "cert_number": "9900001-001", "bank": _bank_change()}
    ]
    refused = _apply(client, admin_headers, change)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("For sale")
    done = _apply(client, admin_headers, change, acknowledge_for_sale=True)
    assert done.status_code == 200, done.text


@pytest.mark.parametrize(
    "fault",
    ["wrong_cert", "not_pmg", "not_national", "no_fields", "deleted"],
)
def test_apply_writes_nothing_when_one_change_is_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session, fault: str
) -> None:
    good = _note(db, "9900001-001")
    bad = _note(
        db,
        "9900001-002",
        grader="PCGS" if fault == "not_pmg" else "PMG",
        note_type="frn" if fault == "not_national" else "national_bank_note",
    )
    if fault == "deleted":
        bad.deleted_at = bad.created_at
        db.commit()
    population = {"pop_at_grade": 1, "pop_higher": 2}
    bad_change: dict[str, object] = {
        "item_id": bad.id,
        "cert_number": "9900001-009" if fault == "wrong_cert" else "9900001-002",
    }
    if fault == "not_national":
        bad_change["bank"] = _bank_change()
    elif fault != "no_fields":
        bad_change["population"] = population
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": good.id,
                "cert_number": "9900001-001",
                "population": population,
            },
            bad_change,
        ],
    )
    assert response.status_code == 422, response.text
    assert _cert(db, good).pop_at_grade is None
