# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An item's catalog numbers: Criswell NC-125, Pick 123a, KM 112.

Edited as a set on `PATCH /inventory/{id}` (`app.catalog_numbers`), logged
and shown in the item's history by catalog name, searched from either
inventory view, and shown in the Currency list's Fr# column for a note with
no Friedberg number.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.field_changes import same_value
from app.models import (
    Catalog,
    CurrencyDetail,
    FriedbergNumber,
    InventoryItem,
    ItemCatalogNumber,
    ItemFieldChange,
    ItemKind,
)
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id, patch_current

NC_125 = {"catalog": "criswell", "number": "NC-125"}
KM_112 = {"catalog": "km", "number": "112"}


def _patch(
    client: TestClient, headers: dict[str, str], item_id: int, body: dict[str, Any]
) -> Response:
    """The response to saving these fields on an item."""
    return patch_current(
        client, f"/api/inventory/{item_id}", json=body, headers=headers
    )


def _held(db: Session, item_id: int) -> list[tuple[str, str]]:
    """The item's catalog numbers as stored, oldest first: (catalog code, number)."""
    db.expire_all()
    return list(
        db.execute(
            select(Catalog.code, ItemCatalogNumber.number)
            .join(Catalog, Catalog.id == ItemCatalogNumber.catalog_id)
            .where(ItemCatalogNumber.inventory_item_id == item_id)
            .order_by(ItemCatalogNumber.id)
        ).tuples()
    )


def _note(db: Session, fr_number: str | None = None) -> InventoryItem:
    """A banknote with a currency detail, and this Friedberg number if given."""
    item = build_bare_item(db, item_kind_id=code_id(db, ItemKind, "currency"))
    friedberg = FriedbergNumber(fr_number=fr_number) if fr_number else None
    if friedberg is not None:
        db.add(friedberg)
        db.flush()
    db.add(
        CurrencyDetail(
            inventory_item_id=item.id,
            friedberg_id=friedberg.id if friedberg else None,
        )
    )
    db.commit()
    return item


def test_the_catalogs_are_a_vocabulary(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    body = client.get("/api/reference/catalog", headers=admin_headers).json()
    labels = {v["code"]: v["label"] for v in body["values"]}
    assert labels["criswell"] == "Criswell"
    assert {"haxby", "pick", "km"} <= set(labels)
    # A note's Friedberg number is its own field, not a catalog number.
    assert "friedberg" not in labels


def test_catalog_numbers_are_edited_as_a_set(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = build_bare_item(db)
    first = _patch(
        client, admin_headers, item.id, {"catalog_numbers": [NC_125, KM_112]}
    )
    assert first.status_code == 200, first.text
    kept_id = db.scalar(
        select(ItemCatalogNumber.id).where(ItemCatalogNumber.number == "NC-125")
    )

    again = _patch(
        client,
        admin_headers,
        item.id,
        {"catalog_numbers": [{"catalog": "criswell", "number": " NC-125 "}]},
    )
    assert again.status_code == 200, again.text

    assert _held(db, item.id) == [("criswell", "NC-125")]
    # Kept, not re-created.
    assert db.scalar(select(ItemCatalogNumber.id)) == kept_id
    detail = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert detail["catalog_numbers"] == [NC_125]

    cleared = _patch(client, admin_headers, item.id, {"catalog_numbers": []})
    assert cleared.status_code == 200
    assert _held(db, item.id) == []


def test_a_catalog_number_change_is_logged_and_shown_by_catalog_name(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = build_bare_item(db)
    before = item.version
    _patch(client, admin_headers, item.id, {"catalog_numbers": [NC_125]})

    logged = db.scalars(
        select(ItemFieldChange).where(
            ItemFieldChange.inventory_item_id == item.id,
            ItemFieldChange.field_name == "catalog_numbers",
        )
    ).one()
    assert (logged.old_value, logged.new_value) == ([], [NC_125])

    history = client.get(
        f"/api/inventory/{item.id}/history", headers=admin_headers
    ).json()
    (event,) = [e for e in history if e.get("field") == "catalog_numbers"]
    assert event["new_value"] == ["Criswell NC-125"]
    after = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert after["version"] > before


def test_the_same_numbers_in_another_order_are_no_conflict(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """The field-by-field merge compares them as a set, each by its content."""
    item = build_bare_item(db)
    _patch(client, admin_headers, item.id, {"catalog_numbers": [NC_125, KM_112]})
    shuffled = [{"number": "112", "catalog": "km"}, NC_125]

    response = client.patch(
        f"/api/inventory/{item.id}",
        json={
            "catalog_numbers": [NC_125],
            "base": {"catalog_numbers": shuffled},
        },
        headers=admin_headers,
    )

    assert response.status_code == 200, response.text
    assert _held(db, item.id) == [("criswell", "NC-125")]


def test_a_catalog_number_changed_elsewhere_is_a_conflict(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = build_bare_item(db)
    _patch(client, admin_headers, item.id, {"catalog_numbers": [KM_112]})

    response = client.patch(
        f"/api/inventory/{item.id}",
        json={"catalog_numbers": [NC_125], "base": {"catalog_numbers": []}},
        headers=admin_headers,
    )

    assert response.status_code == 409, response.text
    assert _held(db, item.id) == [("km", "112")]


def test_lists_compare_their_objects_by_content() -> None:
    assert same_value(
        [NC_125, KM_112], [KM_112, {"number": "NC-125", "catalog": "criswell"}]
    )
    assert not same_value([NC_125], [{"catalog": "criswell", "number": "NC-126"}])


@pytest.mark.parametrize(
    ("numbers", "reason"),
    [
        (None, "may not be null"),
        ([NC_125, NC_125], "at most once"),
        ([{"catalog": "criswell", "number": "  "}], "at least 1"),
        ([{"catalog": "no_such", "number": "1"}], "Unknown catalog_numbers"),
        ([{"catalog": "criswell"}], "number"),
    ],
)
def test_bad_catalog_number_lists_are_refused(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    numbers: list[dict[str, str]] | None,
    reason: str,
) -> None:
    item = build_bare_item(db)
    response = _patch(client, admin_headers, item.id, {"catalog_numbers": numbers})
    assert response.status_code == 422
    assert reason in response.text
    assert _held(db, item.id) == []


def test_a_retired_catalog_is_kept_where_held_and_refused_anew(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    holder = build_bare_item(db)
    _patch(client, admin_headers, holder.id, {"catalog_numbers": [NC_125]})
    db.scalars(
        select(Catalog).where(Catalog.code == "criswell")
    ).one().is_active = False
    db.commit()

    kept = _patch(
        client,
        admin_headers,
        holder.id,
        {"catalog_numbers": [NC_125, KM_112]},
    )
    assert kept.status_code == 200, kept.text
    assert _held(db, holder.id) == [("criswell", "NC-125"), ("km", "112")]

    other = build_bare_item(db)
    refused = _patch(client, admin_headers, other.id, {"catalog_numbers": [NC_125]})
    assert refused.status_code == 422
    assert "Retired" in refused.text


def _found(
    client: TestClient, headers: dict[str, str], view: str, typed: str
) -> set[int]:
    """The ids an inventory view finds for this text in its Catalog number box."""
    response = client.get(
        f"/api/inventory/{view}/search",
        params={"catalog_number": typed},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["rows"]}


def test_the_catalog_number_box_finds_an_item_on_either_view(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    bond = _note(db)
    coin = build_bare_item(db, item_kind_id=code_id(db, ItemKind, "coin"))
    _note(db)
    _patch(client, admin_headers, bond.id, {"catalog_numbers": [NC_125]})
    _patch(client, admin_headers, coin.id, {"catalog_numbers": [KM_112]})

    for typed in ("NC-125", "nc125", "Criswell NC-125", "criswell", "125"):
        assert _found(client, admin_headers, "currency", typed) == {bond.id}, typed
    for typed in ("KM 112", "Krause 112", "km112"):
        assert _found(client, admin_headers, "coins", typed) == {coin.id}, typed
    assert _found(client, admin_headers, "currency", "Pick 125") == set()


def test_the_fr_column_shows_another_catalog_for_a_note_with_no_fr(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    bond = _note(db)
    frn = _note(db, fr_number="1801-1")
    _patch(client, admin_headers, bond.id, {"catalog_numbers": [NC_125]})
    _patch(client, admin_headers, frn.id, {"catalog_numbers": [KM_112]})

    rows = client.get("/api/inventory/currency/search", headers=admin_headers).json()[
        "rows"
    ]
    shown = {row["id"]: row["catalog_ref"] for row in rows}

    assert shown[bond.id] == "Criswell NC-125"
    # A Friedberg number comes first; another catalog's does not replace it.
    assert shown[frn.id] == "1801-1"
