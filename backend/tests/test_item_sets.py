# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Currency sets: notes grouped, each still an item of its own.

The design is docs/specs/currency-set-design.md.
"""

from __future__ import annotations

from decimal import Decimal

from app.models import (
    CurrencyDetail,
    InventoryItem,
    ItemFieldChange,
    ItemKind,
    ItemSet,
    SetForm,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, build_purchase_order, code_id


def _note(
    db: Session,
    order_id: int | None,
    cost: str,
    *,
    serial: str | None = None,
    shipping: str = "0.00",
) -> InventoryItem:
    """A held note on purchase `order_id`, costing `cost`."""
    note = build_bare_item(
        db,
        item_kind_id=code_id(db, ItemKind, "currency"),
        purchase_order_id=order_id,
        item_cost=Decimal(cost),
        shipping_cost=Decimal(shipping),
    )
    if serial is not None:
        db.add(CurrencyDetail(inventory_item_id=note.id, serial_number=serial))
        db.commit()
    return note


def _item(db: Session, item_id: int) -> InventoryItem:
    """The item `item_id` as stored now."""
    item = db.get(InventoryItem, item_id)
    assert item is not None
    return item


def _make(
    client: TestClient,
    headers: dict[str, str],
    ids: list[int],
    form: str = "matched_serial_set",
) -> dict:
    response = client.post(
        "/api/item-sets",
        headers=headers,
        json={"set_form": form, "name": "Twins", "item_ids": ids},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_two_notes_make_a_set_and_each_note_finds_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="Note dealer")
    a = _note(db, order.id, "60.00", serial="B12345678A")
    b = _note(db, order.id, "40.00", serial="L12345678A")
    made = _make(client, admin_headers, [a.id, b.id])
    assert made["set_form"] == "matched_serial_set"
    assert made["set_form_label"] == "Matched Serial Set"
    assert {m["serial_number"] for m in made["members"]} == {"B12345678A", "L12345678A"}
    found = client.get(f"/api/inventory/{b.id}/item-set", headers=admin_headers).json()
    assert found["id"] == made["id"]
    # Joining is logged on each note.
    logged = db.scalar(
        select(func.count())
        .select_from(ItemFieldChange)
        .where(ItemFieldChange.field_name == "item_set")
    )
    assert logged == 2


def test_a_note_in_no_set_has_none(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    note = _note(db, None, "10.00")
    response = client.get(f"/api/inventory/{note.id}/item-set", headers=admin_headers)
    assert response.status_code == 200
    assert response.json() is None


def test_grouping_changes_no_cost(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="Note dealer")
    a = _note(db, order.id, "60.00")
    b = _note(db, order.id, "40.00")
    _make(client, admin_headers, [a.id, b.id])
    db.expire_all()
    assert (
        _item(db, a.id).item_cost,
        _item(db, b.id).item_cost,
    ) == (
        Decimal("60.00"),
        Decimal("40.00"),
    )


def test_a_coin_a_coin_form_and_a_note_in_another_set_are_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b, c = (_note(db, None, "1.00") for _ in range(3))
    coin = build_bare_item(db)
    refused = client.post(
        "/api/item-sets",
        headers=admin_headers,
        json={"set_form": "matched_serial_set", "item_ids": [a.id, coin.id]},
    )
    assert refused.status_code == 422
    assert "not a note" in refused.json()["detail"]
    refused = client.post(
        "/api/item-sets",
        headers=admin_headers,
        json={"set_form": "proof_set", "item_ids": [a.id, b.id]},
    )
    assert refused.status_code == 422
    assert "Not a currency set form" in refused.json()["detail"]
    _make(client, admin_headers, [a.id, b.id])
    refused = client.post(
        "/api/item-sets",
        headers=admin_headers,
        json={"set_form": "currency_set", "item_ids": [b.id, c.id]},
    )
    assert refused.status_code == 409
    assert "already in another set" in refused.json()["detail"]


def test_notes_join_and_leave_and_an_empty_set_goes(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b, c = (_note(db, None, "1.00") for _ in range(3))
    made = _make(client, admin_headers, [a.id, b.id], form="consecutive_run")
    grown = client.post(
        f"/api/item-sets/{made['id']}/members",
        headers=admin_headers,
        json={"item_ids": [c.id]},
    ).json()
    assert len(grown["members"]) == 3
    for note in (a, b):
        left = client.delete(
            f"/api/item-sets/{made['id']}/members/{note.id}", headers=admin_headers
        )
        assert left.status_code == 200
    last = client.delete(
        f"/api/item-sets/{made['id']}/members/{c.id}", headers=admin_headers
    )
    assert last.json() is None
    assert db.get(ItemSet, made["id"]) is None
    assert db.get(InventoryItem, c.id) is not None


def test_deleting_a_set_frees_its_notes(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b = (_note(db, None, "1.00") for _ in range(2))
    made = _make(client, admin_headers, [a.id, b.id])
    gone = client.delete(f"/api/item-sets/{made['id']}", headers=admin_headers)
    assert gone.status_code == 204
    db.expire_all()
    assert _item(db, a.id).item_set_id is None
    assert _item(db, b.id).item_set_id is None


def test_a_set_can_be_renamed_and_reformed(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b = (_note(db, None, "1.00") for _ in range(2))
    made = _make(client, admin_headers, [a.id, b.id])
    changed = client.patch(
        f"/api/item-sets/{made['id']}",
        headers=admin_headers,
        json={"set_form": "currency_set", "name": "Pair"},
    ).json()
    assert (changed["set_form"], changed["name"]) == ("currency_set", "Pair")


def test_sharing_equally_keeps_cost_and_shipping_to_the_cent(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="Note dealer")
    a = _note(db, order.id, "100.00", shipping="10.00")
    b = _note(db, order.id, "0.01", shipping="0.00")
    c = _note(db, order.id, "0.00", shipping="0.00")
    made = _make(client, admin_headers, [a.id, b.id, c.id], form="currency_set")
    shared = client.post(
        f"/api/item-sets/{made['id']}/prices",
        headers=admin_headers,
        json={"item_ids": [a.id, b.id, c.id], "equal": True},
    )
    assert shared.status_code == 200, shared.text
    members = shared.json()["members"]
    costs = sorted(Decimal(m["item_cost"]) for m in members)
    assert sum(costs) == Decimal("100.01")
    assert max(costs) - min(costs) <= Decimal("0.01")
    assert sum(Decimal(m["shipping_cost"]) for m in members) == Decimal("10.00")


def test_sharing_by_hand_must_add_up_and_stay_on_one_purchase(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = build_purchase_order(db, vendor_name="Note dealer")
    other = build_purchase_order(db, vendor_name="Other dealer")
    a = _note(db, order.id, "50.00", shipping="6.00")
    b = _note(db, order.id, "50.00")
    c = _note(db, other.id, "20.00")
    made = _make(client, admin_headers, [a.id, b.id, c.id], form="currency_set")
    url = f"/api/item-sets/{made['id']}/prices"
    wrong = client.post(
        url,
        headers=admin_headers,
        json={
            "item_ids": [a.id, b.id],
            "prices": [
                {"item_id": a.id, "item_cost": "70.00"},
                {"item_id": b.id, "item_cost": "20.00"},
            ],
        },
    )
    assert wrong.status_code == 422
    assert "must add up to 100.00" in wrong.json()["detail"]
    mixed = client.post(
        url, headers=admin_headers, json={"item_ids": [a.id, c.id], "equal": True}
    )
    assert mixed.status_code == 422
    assert "one purchase" in mixed.json()["detail"]
    right = client.post(
        url,
        headers=admin_headers,
        json={
            "item_ids": [a.id, b.id],
            "prices": [
                {"item_id": a.id, "item_cost": "75.00"},
                {"item_id": b.id, "item_cost": "25.00"},
            ],
        },
    )
    assert right.status_code == 200, right.text
    db.expire_all()
    assert _item(db, a.id).item_cost == Decimal("75.00")
    assert _item(db, a.id).shipping_cost == Decimal("4.50")
    assert _item(db, b.id).shipping_cost == Decimal("1.50")
    assert _item(db, c.id).item_cost == Decimal("20.00")


def test_set_forms_say_which_kind_they_describe(db: Session) -> None:
    kinds = dict(db.execute(select(SetForm.code, SetForm.for_kind)).tuples().all())
    assert kinds["mint_set"] == "coin"
    assert kinds["matched_serial_set"] == "currency"
    assert kinds["consecutive_run"] == "currency"
    assert kinds["currency_set"] == "currency"


def test_notes_are_named_by_item_code_in_any_case(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b, c = (_note(db, None, "1.00") for _ in range(3))
    made = client.post(
        "/api/item-sets",
        headers=admin_headers,
        json={
            "set_form": "currency_set",
            "item_codes": [a.item_code.lower(), b.item_code],
        },
    )
    assert made.status_code == 201, made.text
    grown = client.post(
        f"/api/item-sets/{made.json()['id']}/members",
        headers=admin_headers,
        json={"item_codes": [f" {c.item_code} "]},
    ).json()
    assert {m["item_code"] for m in grown["members"]} == {
        a.item_code,
        b.item_code,
        c.item_code,
    }
    unknown = client.post(
        f"/api/item-sets/{made.json()['id']}/members",
        headers=admin_headers,
        json={"item_codes": ["NO-SUCH-CODE"]},
    )
    assert unknown.status_code == 422
    assert "No item has the code" in unknown.json()["detail"]


def test_a_note_joins_the_set_of_another_by_its_code(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    a, b, c, d = (_note(db, None, "1.00") for _ in range(4))
    made = _make(client, admin_headers, [a.id, b.id])
    joined = client.post(
        f"/api/inventory/{c.id}/item-set/join",
        headers=admin_headers,
        json={"item_code": b.item_code.lower()},
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["id"] == made["id"]
    assert len(joined.json()["members"]) == 3
    alone = client.post(
        f"/api/inventory/{c.id}/item-set/join",
        headers=admin_headers,
        json={"item_code": d.item_code},
    )
    assert alone.status_code == 422
    assert "is in no set" in alone.json()["detail"]
