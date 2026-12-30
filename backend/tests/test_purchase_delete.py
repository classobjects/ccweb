# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Deleting a purchase: a canceled order, or one with nothing left on it."""

from __future__ import annotations

from app.models import InventoryItem, ItemFieldChange, PurchaseOrder, Vendor
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import TUBE, build_bare_item, build_split_lot, do_split
from tests.conftest import build_listing


def _purchase(db: Session, number: str = "26-14-1") -> PurchaseOrder:
    vendor = db.scalar(select(Vendor).where(Vendor.name == "Delete Test"))
    if vendor is None:
        vendor = Vendor(name="Delete Test")
    order = PurchaseOrder(vendor=vendor, order_number=number)
    db.add(order)
    db.commit()
    return order


def _url(order_id: int, items: int) -> str:
    return f"/api/purchase-orders/{order_id}?items={items}"


def test_an_empty_purchase_is_deleted(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order_id = _purchase(db).id
    gone = client.delete(_url(order_id, 0), headers=admin_headers)
    assert gone.status_code == 204, gone.text
    again = client.get(f"/api/purchase-orders/{order_id}", headers=admin_headers)
    assert again.status_code == 404
    assert client.delete(_url(order_id, 0), headers=admin_headers).status_code == 404


def test_its_items_go_with_it_and_keep_their_history(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order_id = _purchase(db).id
    other_id = _purchase(db, "26-14-2").id
    first = build_bare_item(db, purchase_order_id=order_id).id
    earlier = build_bare_item(db, purchase_order_id=order_id).id
    elsewhere = build_bare_item(db, purchase_order_id=other_id).id
    # Deleted before the purchase was: it still points at it, and is not one
    # of the items the page counts.
    client.delete(f"/api/inventory/{earlier}", headers=admin_headers)

    gone = client.delete(_url(order_id, 1), headers=admin_headers)
    assert gone.status_code == 204, gone.text

    db.expire_all()
    for item_id in (first, earlier):
        item = db.get_one(InventoryItem, item_id)
        assert item.deleted_at is not None
        assert item.purchase_order_id is None
        logged = db.scalars(
            select(ItemFieldChange).where(
                ItemFieldChange.inventory_item_id == item_id,
                ItemFieldChange.field_name == "purchase",
            )
        ).one()
        assert (logged.old_value, logged.new_value) == ("Delete Test 26-14-1", None)
    kept = db.get_one(InventoryItem, elsewhere)
    assert (kept.deleted_at, kept.purchase_order_id) == (None, other_id)


def test_items_the_page_did_not_show_are_not_deleted(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order_id = _purchase(db).id
    item_id = build_bare_item(db, purchase_order_id=order_id).id
    refused = client.delete(_url(order_id, 0), headers=admin_headers)
    assert refused.status_code == 409
    assert "Reload" in refused.json()["detail"]
    db.expire_all()
    item = db.get_one(InventoryItem, item_id)
    assert (item.deleted_at, item.purchase_order_id) == (None, order_id)


def test_one_item_that_must_stay_keeps_them_all(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order_id = _purchase(db).id
    plain = build_bare_item(db, purchase_order_id=order_id).id
    offered = build_listing(db).inventory_item_id
    assert offered is not None
    db.get_one(InventoryItem, offered).purchase_order_id = order_id
    db.commit()

    refused = client.delete(_url(order_id, 2), headers=admin_headers)
    assert refused.status_code == 409
    assert "has been offered" in refused.json()["detail"]
    db.expire_all()
    assert db.get_one(InventoryItem, plain).deleted_at is None
    assert db.get(PurchaseOrder, order_id) is not None


def test_a_split_lot_keeps_its_purchase(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order_id = _purchase(db).id
    parent = build_split_lot(db, purchase_order_id=order_id)
    pieces = do_split(client, admin_headers, parent.id, TUBE).json()["pieces"]
    refused = client.delete(_url(order_id, len(pieces)), headers=admin_headers)
    assert refused.status_code == 409
    assert "split from it" in refused.json()["detail"]


def test_only_an_administrator_deletes_a_purchase(
    client: TestClient, db: Session
) -> None:
    order_id = _purchase(db).id
    assert client.delete(_url(order_id, 0)).status_code == 401
