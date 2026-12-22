# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The grading flag (send, sent, or none) and the Grading report that lists it."""

from __future__ import annotations

import pytest
from app.models import (
    CurrencyDetail,
    Disposition,
    Grade,
    GradingService,
    InventoryItem,
    ItemKind,
)
from app.reports.grading import CB_GRADING
from app.reports.live_params import NOTHING_MATCHES, LiveParams
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id, patch_current


def _note(db: Session, **over: object) -> InventoryItem:
    """A banknote with its currency detail row."""
    note = build_bare_item(
        db, item_kind_id=code_id(db, ItemKind, "currency"), year_start=None, **over
    )
    db.add(CurrencyDetail(inventory_item_id=note.id))
    db.commit()
    return note


def test_the_flag_is_set_changed_and_cleared_on_one_item(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = build_bare_item(db)
    path = f"/api/inventory/{item.id}"
    assert client.get(path, headers=admin_headers).json()["grading_flag"] is None

    for flag in ("send", "sent", None):
        answer = patch_current(
            client, path, json={"grading_flag": flag}, headers=admin_headers
        )
        assert answer.status_code == 200, answer.text
        assert client.get(path, headers=admin_headers).json()["grading_flag"] == flag
    db.refresh(item)
    assert item.grading_flag is None


def test_any_other_word_is_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = build_bare_item(db)
    answer = patch_current(
        client,
        f"/api/inventory/{item.id}",
        json={"grading_flag": "graded"},
        headers=admin_headers,
    )
    assert answer.status_code == 422, answer.text


def test_the_database_holds_only_the_two_words(db: Session) -> None:
    item = build_bare_item(db)
    item.grading_flag = "done"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_a_bulk_edit_flags_and_clears_many(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    items = [build_bare_item(db), _note(db)]
    ids = [item.id for item in items]

    for flag in ("send", None):
        answer = client.post(
            "/api/inventory/bulk",
            json={"ids": ids, "changes": {"grading_flag": flag}},
            headers=admin_headers,
        )
        assert answer.status_code == 200, answer.text
        for item in items:
            db.refresh(item)
            assert item.grading_flag == flag


def test_the_report_lists_send_then_sent_each_by_item_code(db: Session) -> None:
    grade = code_id(db, Grade, "64")
    pcgs = code_id(db, GradingService, "PCGS")
    sent_coin = build_bare_item(
        db, grading_flag="sent", grade_id=grade, grading_service_id=pcgs
    )
    send_note = _note(db, grading_flag="send", description="A $1 note.")
    send_coin = build_bare_item(db, grading_flag="send")
    build_bare_item(db)  # not being considered: not listed

    result = CB_GRADING.run(db, LiveParams())

    send = sorted([send_coin.item_code, send_note.item_code])
    assert [row["item"] for row in result.rows] == [*send, sent_coin.item_code]
    assert [row["grading"] for row in result.rows] == ["Send", "Send", "Sent"]
    by_item = {row["item"]: row for row in result.rows}
    assert by_item[sent_coin.item_code]["grade"] == "64"
    assert by_item[sent_coin.item_code]["grading_service"] == "PCGS"
    assert by_item[send_note.item_code]["kind"] == "Currency"
    assert result.totals is not None
    assert result.totals["item"] == "3 items"
    assert result.totals["grading"] == "2 to send, 1 sent"
    assert result.link_column == "item"
    note_row = [row["item"] for row in result.rows].index(send_note.item_code)
    assert result.drills[note_row] == (
        f"/inventory/currency?item={send_note.item_code}"
    )


def test_the_report_follows_status_and_disposition(db: Session) -> None:
    sold = build_bare_item(
        db, grading_flag="sent", disposition_id=code_id(db, Disposition, "sold")
    )

    held = CB_GRADING.run(db, LiveParams())
    assert held.rows == []
    assert held.notes == [NOTHING_MATCHES]

    everything = CB_GRADING.run(db, LiveParams(disposition="all"))
    assert [row["item"] for row in everything.rows] == [sold.item_code]
