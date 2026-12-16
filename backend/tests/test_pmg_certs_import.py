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
    Grade,
    GradeDesignation,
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
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id
from tests.conftest import build_listing

PREVIEW = "/api/pmg-certs/preview"
APPLY = "/api/pmg-certs/apply"

NATIONAL = "The First NB Testville Kentucky, $10 1929 Ty. 1 Small Size"


def _page(
    cert: str,
    title: str = NATIONAL,
    at_grade: str = "531",
    higher: str = "6,012",
    *,
    serial: str = "B1",
    grade: str = "30 EPQ",
    imgs: list[str] | None = None,
) -> dict[str, object]:
    """One saved cert page, as the console script writes it; no image unless given."""
    population = (
        f"Total Graded by PMG In 30EPQ: {at_grade} In Higher Grades: {higher} "
        if at_grade
        else ""
    )
    return {
        "path": f"/certlookup/{cert}/30/",
        "status": 200,
        "title": "Cert lookup",
        "imgs": imgs or [],
        "text": (
            "Your search activity has exceeded our limits PMG Cert: "
            f"{cert} Note Description: {title} Note #: 1801-1 Serial #: {serial} "
            f"Region: US Grade: {grade} Grade Date 2026-12-01 {population}"
            "If the information displayed above is incorrect"
        ),
    }


def _note(
    db: Session,
    cert: str | None,
    *,
    grader: str | None = "PMG",
    note_type: str | None = "national_bank_note",
    grade: str | None = None,
    **detail: object,
) -> InventoryItem:
    """A banknote, graded and holding one certificate unless told otherwise."""
    item = build_bare_item(
        db,
        item_kind_id=code_id(db, ItemKind, "currency"),
        grading_service_id=code_id(db, GradingService, grader) if grader else None,
        grade_id=code_id(db, Grade, grade) if grade else None,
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
    if cert is not None:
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
    # Each page has a serial no note holds, so the serial finds none either.
    assert [miss["cert"] for miss in body["unmatched"]] == [
        "9900001-001",
        "9900001-002",
        "9900001-003",
    ]
    assert all("B1" in miss["reason"] for miss in body["unmatched"])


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
        # Nested past what a parser follows.
        (b"[" * 100_000 + b"]" * 100_000, "not JSON"),
        # A character no text column takes: a NUL, a lone surrogate.
        (
            json.dumps([_page("9900001-001", serial="A1\x00")]).encode(),
            "character no cert page",
        ),
        (
            json.dumps([_page("9900001-001", title="T\ud800")]).encode(),
            "character no cert page",
        ),
    ],
    ids=[
        "text",
        "object",
        "empty",
        "no_page",
        "not_utf8",
        "deep",
        "nul",
        "surrogate",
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
        "images": 0,
        "certs": 0,
        "grades": 0,
        "items": [item.item_code],
        "refused": [],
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
        "images": 0,
        "certs": 0,
        "grades": 0,
        "items": [first.item_code, second.item_code],
        "refused": [],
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


# ---------------------------------------------------------------------------
# A page whose cert no note holds: matched by the note's exact serial
# ---------------------------------------------------------------------------


def test_a_page_no_cert_matches_is_matched_by_exact_serial(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, grader=None, serial_number="a1234 5678a")
    body = _preview(client, admin_headers, [_page("9900001-001", serial="A12345678A")])
    assert body["unmatched"] == []
    row = _row(body, item)
    assert row["matched_by"] == "serial"
    assert row["serial"] == "A12345678A"
    assert row["cert_number"] == "9900001-001"
    assert row["grading_service"] is None
    assert (row["new_grade"], row["new_grade_designation"]) == ("N30", "EPQ")
    assert row["new_grade_label"] == "Very Fine 30"
    assert row["new_pop_at_grade"] == 531
    assert row["new_bank_name"] == "The First NB"


def test_a_national_is_matched_by_its_treasury_serial(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, serial_number="B175109")
    body = _preview(
        client, admin_headers, [_page("9900001-050", serial="B175109 / 23217")]
    )
    assert _row(body, item)["matched_by"] == "serial"


def test_a_cert_match_wins_over_a_serial_match(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    by_cert = _note(db, "9900001-001")
    _note(db, None, serial_number="A12345678A")
    body = _preview(client, admin_headers, [_page("9900001-001", serial="A12345678A")])
    assert [row["item_id"] for row in body["rows"]] == [by_cert.id]
    assert body["rows"][0]["matched_by"] == "cert"


def test_no_grade_is_offered_to_a_graded_note_or_from_an_odd_grade(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    graded = _note(db, None, grade="N40", serial_number="A00000001A")
    odd = _note(db, None, serial_number="A00000002A")
    body = _preview(
        client,
        admin_headers,
        [
            _page("9900001-001", serial="A00000001A"),
            _page("9900001-002", serial="A00000002A", grade="Altered Note"),
        ],
    )
    for item in (graded, odd):
        assert _row(body, item)["new_grade"] is None


@pytest.mark.parametrize(
    ("setup", "serial", "says"),
    [
        ("none", "None~1082817", "no serial"),
        ("none", "A12345678A", "No note has serial A12345678A"),
        # One digit off is not a match: no near serials here.
        ("near", "A12345678A", "No note has serial A12345678A"),
        ("twice", "A12345678A", "2 notes have serial A12345678A"),
        ("deleted", "A12345678A", "No note has serial A12345678A"),
        # A lot broken into its parts is no longer a note of the collection.
        ("split", "A12345678A", "No note has serial A12345678A"),
        ("pcgs", "A12345678A", "graded by PCGS"),
    ],
)
def test_a_page_matched_by_neither_says_why(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    setup: str,
    serial: str,
    says: str,
) -> None:
    if setup == "near":
        _note(db, None, serial_number="A12345679A")
    if setup == "twice":
        first = _note(db, None, serial_number="A12345678A")
        second = _note(db, None, serial_number="A12345678A")
    if setup == "deleted":
        gone = _note(db, None, serial_number="A12345678A")
        gone.deleted_at = gone.created_at
        db.commit()
    if setup == "split":
        lot = _note(db, None, serial_number="A12345678A")
        lot.split_at = lot.created_at
        db.commit()
    if setup == "pcgs":
        _note(db, None, grader="PCGS", serial_number="A12345678A")
    body = _preview(client, admin_headers, [_page("9900001-001", serial=serial)])
    assert body["rows"] == []
    [miss] = body["unmatched"]
    assert miss["cert"] == "9900001-001"
    assert says in miss["reason"]
    if setup == "twice":
        assert first.item_code in miss["reason"]
        assert second.item_code in miss["reason"]


def _record(
    serial: str = "A12345678A",
    grade: str | None = None,
    designation: str | None = None,
) -> dict[str, object]:
    """The record-the-cert change, as the console sends it from the preview."""
    return {"serial": serial, "grade": grade, "grade_designation": designation}


def test_apply_records_the_cert_and_its_population_as_an_edit_does(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, grader=None, serial_number="A12345678A")
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "record_cert": _record(grade="N30", designation="EPQ"),
                "population": {"pop_at_grade": 531, "pop_higher": 6012},
                "bank": _bank_change(),
            }
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "populations": 1,
        "banks": 1,
        "images": 0,
        "certs": 1,
        "grades": 1,
        "items": [item.item_code],
        "refused": [],
    }
    cert = _cert(db, item)
    pmg = code_id(db, GradingService, "PMG")
    assert (cert.cert_number, cert.grading_service_id) == ("9900001-001", pmg)
    assert (cert.pop_at_grade, cert.pop_higher, str(cert.pop_as_of)) == (
        531,
        6012,
        "2026-12-04",
    )
    refreshed = db.get_one(InventoryItem, item.id)
    assert refreshed.grading_service_id == pmg
    assert refreshed.grade_id == code_id(db, Grade, "N30")
    assert refreshed.grade_designation_id == code_id(db, GradeDesignation, "EPQ")
    logged = _changes(db, item)
    assert logged["cert_numbers"] == ([], ["9900001-001"])
    assert logged["grading_service"] == (None, "PMG")
    assert logged["grade"][1] == "N30"
    assert logged["bank_name"] == (None, "The First NB")


def test_apply_leaves_a_grading_service_already_pmg_and_an_unchosen_grade(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, serial_number="A12345678A")
    response = _apply(
        client,
        admin_headers,
        [{"item_id": item.id, "cert_number": "9900001-001", "record_cert": _record()}],
    )
    assert response.status_code == 200, response.text
    assert response.json()["grades"] == 0
    logged = _changes(db, item)
    assert "grading_service" not in logged
    assert "grade" not in logged
    assert _cert(db, item).cert_number == "9900001-001"


@pytest.mark.parametrize(
    "moved", ["serial", "twice", "grade", "graded_elsewhere", "deleted"]
)
def test_apply_refuses_a_serial_row_that_moved_and_writes_the_rest(
    client: TestClient, admin_headers: dict[str, str], db: Session, moved: str
) -> None:
    kept = _note(db, "9900001-001")
    stale = _note(db, None, grader=None, serial_number="A12345678A")
    detail = db.get_one(CurrencyDetail, stale.id)
    if moved == "serial":
        detail.serial_number = "A12345678B"
    if moved == "twice":
        _note(db, None, serial_number="A12345678A")
    if moved == "grade":
        stale.grade_id = code_id(db, Grade, "N40")
    if moved == "graded_elsewhere":
        stale.grading_service_id = code_id(db, GradingService, "PCGS")
    if moved == "deleted":
        stale.deleted_at = stale.created_at
    db.commit()
    population = {"pop_at_grade": 1, "pop_higher": 2}
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": kept.id,
                "cert_number": "9900001-001",
                "population": population,
            },
            {
                "item_id": stale.id,
                "cert_number": "9900001-002",
                "record_cert": _record(grade="N30"),
                "population": population,
            },
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"] == [kept.item_code]
    [refused] = body["refused"]
    assert (refused["item_code"], refused["cert"]) == (stale.item_code, "9900001-002")
    assert refused["reason"]
    assert _cert(db, kept).pop_at_grade == 1
    db.expire_all()
    assert (
        db.scalars(
            select(ItemCertification).where(
                ItemCertification.inventory_item_id == stale.id
            )
        ).all()
        == []
    )


def test_pages_whose_serial_names_one_note_twice_match_neither(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """Two certificates for one note is a mistake to settle, not to record."""
    item = _note(db, None, grader=None, serial_number="A12345678A")
    body = _preview(
        client,
        admin_headers,
        [
            _page("9900001-001", serial="A12345678A"),
            _page("9900001-002", serial="A12345678A"),
        ],
    )
    assert body["rows"] == []
    assert [miss["cert"] for miss in body["unmatched"]] == [
        "9900001-001",
        "9900001-002",
    ]
    for miss in body["unmatched"]:
        assert item.item_code in miss["reason"]
        assert "9900001-001" in miss["reason"]
        assert "9900001-002" in miss["reason"]


def test_apply_refuses_two_certs_recorded_on_one_note(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, grader=None, serial_number="A12345678A")
    response = _apply(
        client,
        admin_headers,
        [
            {"item_id": item.id, "cert_number": cert, "record_cert": _record()}
            for cert in ("9900001-001", "9900001-002")
        ],
    )
    assert response.status_code == 422, response.text
    assert item.item_code in response.json()["detail"]
    db.expire_all()
    assert (
        db.scalars(
            select(ItemCertification).where(
                ItemCertification.inventory_item_id == item.id
            )
        ).all()
        == []
    )


def test_apply_refuses_a_paper_quality_without_its_grade(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, grader=None, serial_number="A12345678A")
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "record_cert": _record(designation="EPQ"),
            }
        ],
    )
    assert response.status_code == 422, response.text
    assert "EPQ" in response.json()["detail"]
    assert db.get_one(InventoryItem, item.id).grade_designation_id is None


def test_a_split_lot_s_cert_is_matched_by_no_rule(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot = _note(db, "9900001-001", serial_number="A12345678A")
    lot.split_at = lot.created_at
    db.commit()
    body = _preview(client, admin_headers, [_page("9900001-001", serial="A12345678A")])
    assert body["rows"] == []
    assert [miss["cert"] for miss in body["unmatched"]] == ["9900001-001"]


def test_apply_locks_the_notes_it_checks_before_checking_them(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """Nothing moves between the checks and the writes: the rows are locked."""
    first = _note(db, "9900001-001")
    second = _note(db, None, grader=None, serial_number="A12345678A")
    statements: list[str] = []

    def seen(
        _conn: object,
        _cursor: object,
        statement: str,
        _params: object,
        _context: object,
        _many: bool,
    ) -> None:
        """Keep each statement the apply sends."""
        statements.append(" ".join(statement.split()))

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", seen)
    try:
        response = _apply(
            client,
            admin_headers,
            [
                {
                    "item_id": second.id,
                    "cert_number": "9900001-002",
                    "record_cert": _record(),
                },
                {
                    "item_id": first.id,
                    "cert_number": "9900001-001",
                    "population": {"pop_at_grade": 1, "pop_higher": 2},
                },
            ],
        )
    finally:
        event.remove(bind, "before_cursor_execute", seen)
    assert response.status_code == 200, response.text
    locks = [
        sql
        for sql in statements
        if "FROM inventory_item" in sql and sql.endswith("FOR UPDATE")
    ]
    assert locks, statements
    assert "ORDER BY inventory_item.id" in locks[0]
    assert statements.index(locks[0]) < min(
        i for i, sql in enumerate(statements) if "item_certification" in sql
    )


# --------------------------------------------------------------------------
# Image addresses: kept on the certificate, never fetched
# --------------------------------------------------------------------------

FOLDER = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
HOST = "https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/"


def _image(cert: str, pmg_file: str, folder: str = FOLDER, host: str = HOST) -> str:
    """A full-size image address as PMG names it: `_REV` is the holder's front."""
    return f"{host}{folder}/PMG{cert}_{pmg_file}.jpg"


def _images(
    cert: str, was: tuple[str | None, str | None] = (None, None)
) -> dict[str, object]:
    """An image change as the console sends it from the preview."""
    return {
        "front_url": _image(cert, "REV"),
        "back_url": _image(cert, "OBV"),
        "was_front_url": was[0],
        "was_back_url": was[1],
    }


def test_a_cert_already_recorded_gains_its_image_addresses_on_a_new_import(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """The owner's files were imported before the addresses were kept."""
    item = _note(db, "9900001-001")
    # Only the thumbnail on the page: the full-size address is built from it.
    page = _page("9900001-001", imgs=[f"{HOST}{FOLDER}/TN_PMG9900001-001_OBV.jpg"])
    row = _row(_preview(client, admin_headers, [page]), item)
    assert (row["image_front_url"], row["image_back_url"]) == (None, None)
    assert row["new_image_front_url"] == _image("9900001-001", "REV")
    assert row["new_image_back_url"] == _image("9900001-001", "OBV")
    version = item.version

    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "images": _images("9900001-001"),
            }
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json()["images"] == 1
    cert = _cert(db, item)
    assert (cert.image_front_url, cert.image_back_url) == (
        _image("9900001-001", "REV"),
        _image("9900001-001", "OBV"),
    )
    # Not an item field: neither the version nor the history moves.
    assert db.get_one(InventoryItem, item.id).version == version
    assert _changes(db, item) == {}
    detail = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert detail["certifications"][0]["image_front_url"] == cert.image_front_url
    assert detail["certifications"][0]["image_back_url"] == cert.image_back_url
    # Read again, the page's addresses are the ones held.
    row = _row(_preview(client, admin_headers, [page]), item)
    assert row["image_front_url"] == row["new_image_front_url"]


def test_a_note_matched_by_serial_gets_its_image_addresses_with_its_cert(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, None, grader=None, serial_number="A12345678A")
    page = _page(
        "9900001-001",
        serial="A12345678A",
        imgs=[_image("9900001-001", "REV"), _image("9900001-001", "OBV")],
    )
    row = _row(_preview(client, admin_headers, [page]), item)
    assert row["matched_by"] == "serial"
    assert row["new_image_front_url"] == _image("9900001-001", "REV")
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "record_cert": _record(),
                "images": _images("9900001-001"),
            }
        ],
    )
    assert response.status_code == 200, response.text
    assert response.json()["certs"] == 1
    assert _cert(db, item).image_back_url == _image("9900001-001", "OBV")


def test_an_image_on_another_host_is_neither_offered_nor_stored(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    elsewhere = "https://images.example.com/"
    page = _page("9900001-001", imgs=[_image("9900001-001", "REV", host=elsewhere)])
    row = _row(_preview(client, admin_headers, [page]), item)
    assert (row["new_image_front_url"], row["new_image_back_url"]) == (None, None)

    change = _images("9900001-001")
    change["front_url"] = _image("9900001-001", "REV", host=elsewhere)
    response = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "population": {"pop_at_grade": 1, "pop_higher": 2},
                "images": change,
            }
        ],
    )
    assert response.status_code == 422
    cert = _cert(db, item)
    assert (cert.image_front_url, cert.image_back_url, cert.pop_at_grade) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("front", "back"),
    [
        # The sides swapped: `_OBV` is the holder's back, not its front.
        ("OBV", "REV"),
        # Another note's image.
        ("REV", "OBV-other"),
    ],
)
def test_apply_refuses_an_address_that_is_not_this_cert_s_side(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    front: str,
    back: str,
) -> None:
    item = _note(db, "9900001-001")
    change = _images("9900001-001")
    change["front_url"] = _image("9900001-001", front)
    change["back_url"] = (
        _image("9900001-002", "OBV")
        if back == "OBV-other"
        else _image("9900001-001", back)
    )
    response = _apply(
        client,
        admin_headers,
        [{"item_id": item.id, "cert_number": "9900001-001", "images": change}],
    )
    assert response.status_code == 422
    assert _cert(db, item).image_front_url is None


def test_addresses_held_are_replaced_only_as_the_preview_showed_them(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _note(db, "9900001-001")
    cert = _cert(db, item)
    old = ("https://old.example/front.jpg", "https://old.example/back.jpg")
    cert.image_front_url, cert.image_back_url = old
    db.commit()
    page = _page("9900001-001", imgs=[_image("9900001-001", "REV")])
    row = _row(_preview(client, admin_headers, [page]), item)
    assert (row["image_front_url"], row["image_back_url"]) == old
    assert row["new_image_front_url"] == _image("9900001-001", "REV")

    # Sent as if the certificate held none: refused, nothing written.
    stale = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "images": _images("9900001-001"),
            }
        ],
    )
    assert stale.status_code == 409
    assert item.item_code in stale.json()["detail"]
    assert _cert(db, item).image_front_url == old[0]

    # Sent with what the preview showed: the owner chose to replace them.
    chosen = _apply(
        client,
        admin_headers,
        [
            {
                "item_id": item.id,
                "cert_number": "9900001-001",
                "images": _images("9900001-001", was=old),
            }
        ],
    )
    assert chosen.status_code == 200, chosen.text
    assert _cert(db, item).image_front_url == _image("9900001-001", "REV")
