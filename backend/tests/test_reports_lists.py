# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`dq_lists`: every value of every selection list, with what uses it."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import pytest
from app import aliases
from app.models import (
    ItemAttribute,
    ItemAttributeLink,
    ProvenanceSource,
    Series,
    StorageForm,
)
from app.references import TABLES
from app.reports.base import ReportResult
from app.reports.data_quality import DQ_LISTS, DqListsParams
from app.reports.serialize import catalog
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id


def _run(db: Session, **params: object) -> ReportResult:
    """The report's result for these parameters."""
    return DQ_LISTS.run(db, DqListsParams.model_validate(params))


def _row(result: ReportResult, table: str, code: str) -> dict[str, object]:
    """The one row for `code` of list `table`."""
    found = [r for r in result.rows if r["list"] == table and r["code"] == code]
    assert len(found) == 1, found
    return found[0]


def test_every_list_and_every_value_is_listed(db: Session) -> None:
    result = _run(db)
    names = [str(r["list"]) for r in result.rows]
    assert names == sorted(names)
    assert {r["list"] for r in result.rows} == {
        name for name, model in TABLES.items() if db.scalar(select(model.id).limit(1))
    }
    total = sum(len(db.scalars(select(model.id)).all()) for model in TABLES.values())
    assert len(result.rows) == total
    assert result.drills == [None] * total


def test_items_counts_live_items_only(db: Session) -> None:
    single = code_id(db, StorageForm, "single")
    before = _row(_run(db, list_name="storage_form"), "storage_form", "single")
    build_bare_item(db, storage_form_id=single)
    deleted = build_bare_item(db, storage_form_id=single)
    deleted.deleted_at = datetime(2026, 1, 1, tzinfo=UTC)
    split = build_bare_item(db, storage_form_id=single)
    split.split_at = datetime(2026, 1, 1, tzinfo=UTC)
    db.commit()

    after = _row(_run(db, list_name="storage_form"), "storage_form", "single")
    assert after["items"] == cast(int, before["items"]) + 1


def test_a_removed_attribute_is_not_a_use(db: Session) -> None:
    attribute = db.scalars(select(ItemAttribute).order_by(ItemAttribute.code)).first()
    assert attribute is not None
    kept = build_bare_item(db)
    dropped = build_bare_item(db)
    for item, removed in ((kept, None), (dropped, datetime(2026, 1, 1, tzinfo=UTC))):
        db.add(
            ItemAttributeLink(
                inventory_item_id=item.id,
                item_attribute_id=attribute.id,
                source=ProvenanceSource.manual,
                removed_at=removed,
            )
        )
    db.commit()

    row = _row(_run(db, list_name="item_attribute"), "item_attribute", attribute.code)
    assert row["items"] == 1


def test_one_list_and_its_columns(db: Session) -> None:
    form = db.scalars(select(StorageForm).where(StorageForm.code == "single")).one()
    aliases.add_alias(db, StorageForm, form.id, "Flip")
    db.commit()

    result = _run(db, list_name="storage_form")
    assert {r["list"] for r in result.rows} == {"storage_form"}
    row = _row(result, "storage_form", "single")
    assert row["name"] == form.label
    assert row["aliases"] == "Flip"
    assert row["retired"] == ""
    assert row["source"] == "Shipped"
    assert [c.key for c in result.columns] == [
        "list",
        "name",
        "code",
        "aliases",
        "items",
        "elsewhere",
        "retired",
        "source",
    ]
    assert result.notes[0].startswith("1 list, ")


def test_used_by_names_the_other_lists_that_point_at_a_value(db: Session) -> None:
    series = db.scalars(
        select(Series).where(Series.denomination_id.is_not(None)).limit(1)
    ).one()
    model = TABLES["denomination"]
    code = db.scalars(
        select(model.code).where(model.id == series.denomination_id)
    ).one()
    result = _run(db, list_name="denomination", show="in_use")
    assert "series.denomination_id (" in str(
        _row(result, "denomination", code)["elsewhere"]
    )
    assert all(r["items"] or r["elsewhere"] for r in result.rows)


def test_show_unused_and_retired(db: Session) -> None:
    form = db.scalars(select(StorageForm).where(StorageForm.code == "single")).one()
    spare = db.scalars(
        select(StorageForm)
        .where(StorageForm.code != "single")
        .order_by(StorageForm.code)
    ).first()
    assert spare is not None
    spare.is_active = False
    build_bare_item(db, storage_form_id=form.id)
    db.commit()

    unused = _run(db, list_name="storage_form", show="unused")
    assert "single" not in {r["code"] for r in unused.rows}
    assert all(r["items"] == 0 and r["elsewhere"] == "" for r in unused.rows)

    retired = _run(db, list_name="storage_form", show="retired")
    assert spare.code in {r["code"] for r in retired.rows}
    assert {r["retired"] for r in retired.rows} == {"Retired"}


def test_an_unknown_list_is_refused() -> None:
    with pytest.raises(ValidationError, match="not one of the selection lists"):
        DqListsParams(list_name="no_such_list")


def test_the_catalog_offers_the_list_names_as_choices() -> None:
    entry = next(e for e in catalog() if e["id"] == "dq_lists")
    params = {p["name"]: p for p in cast(list[dict[str, object]], entry["params"])}
    assert params["list_name"]["type"] == "choice"
    assert params["list_name"]["choices"] == ["all", *sorted(TABLES)]
    assert params["show"]["choices"] == ["all", "in_use", "unused", "retired"]
