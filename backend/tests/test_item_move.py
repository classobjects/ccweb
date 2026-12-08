# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`POST /api/inventory/{id}/move`: an item entered on the wrong purchase.

The item moves with its cost to the purchase named; a split lot moves whole,
the lot and every piece, since each piece's cost basis is traced to the
purchase it came on. docs/specs/entry-panels-design.md, *Moving an item to
another purchase*.
"""

from __future__ import annotations

from app.models import InventoryItem, PurchaseOrder
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.builders import TUBE, build_purchase_order, build_split_lot, do_split


def _orders(db: Session) -> tuple[PurchaseOrder, PurchaseOrder]:
    """Two purchases from different vendors: the wrong one and the right one."""
    wrong = build_purchase_order(db, vendor_name="Wrong Seller", order_number="W-1")
    right = build_purchase_order(db, vendor_name="Right Seller", order_number="R-1")
    return wrong, right


def _coin(client: TestClient, headers: dict[str, str], order_id: int) -> dict:
    """A coin entered on `order_id` through the console's own path."""
    res = client.post(
        "/api/inventory",
        json={
            "purchase_order_id": order_id,
            "item_kind": "coin",
            "source_title": "2024 Silver Eagle",
            "item_cost": "38.50",
            "shipping_cost": "4.00",
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


def _move(
    client: TestClient,
    headers: dict[str, str],
    item_id: int,
    order_id: int,
    version: int,
) -> dict:
    res = client.post(
        f"/api/inventory/{item_id}/move",
        json={"purchase_order_id": order_id, "version": version},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_an_item_moves_to_the_purchase_named_with_its_cost(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, right = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)

    body = _move(client, admin_headers, coin["id"], right.id, coin["version"])

    assert body["purchase_order_id"] == right.id
    assert body["order_number"] == "R-1"
    assert body["vendor"] == "Right Seller"
    db.expire_all()
    moved = db.get(InventoryItem, coin["id"])
    assert moved is not None
    assert moved.purchase_order_id == right.id
    assert str(moved.item_cost) == "38.50"


def test_a_move_is_in_the_item_s_history(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, right = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)
    _move(client, admin_headers, coin["id"], right.id, coin["version"])

    history = client.get(
        f"/api/inventory/{coin['id']}/history", headers=admin_headers
    ).json()

    moves = [e for e in history if e.get("field") == "purchase"]
    assert len(moves) == 1
    assert moves[0]["old_value"] == "Wrong Seller W-1"
    assert moves[0]["new_value"] == "Right Seller R-1"


def test_an_unnumbered_purchase_is_named_by_its_id_in_the_history(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, _ = _orders(db)
    bare = build_purchase_order(db, vendor_name="Show Table")
    coin = _coin(client, admin_headers, wrong.id)
    _move(client, admin_headers, coin["id"], bare.id, coin["version"])

    history = client.get(
        f"/api/inventory/{coin['id']}/history", headers=admin_headers
    ).json()

    (move,) = [e for e in history if e.get("field") == "purchase"]
    assert move["new_value"] == f"Show Table #{bare.id}"


def test_a_split_lot_moves_whole_from_any_of_its_rows(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, right = _orders(db)
    lot = build_split_lot(db, purchase_order_id=wrong.id)
    res = do_split(client, admin_headers, lot.id, TUBE)
    assert res.status_code == 200, res.text
    pieces = [p["id"] for p in res.json()["pieces"]]
    piece = client.get(f"/api/inventory/{pieces[0]}", headers=admin_headers).json()

    _move(client, admin_headers, piece["id"], right.id, piece["version"])

    db.expire_all()
    for item_id in [lot.id, *pieces]:
        row = db.get(InventoryItem, item_id)
        assert row is not None
        assert row.purchase_order_id == right.id, item_id


def test_a_move_made_against_an_old_version_is_a_409_and_moves_nothing(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, right = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)
    edited = client.patch(
        f"/api/inventory/{coin['id']}",
        json={"version": coin["version"], "source_title": "2024 Silver Eagle MS70"},
        headers=admin_headers,
    )
    assert edited.status_code == 200, edited.text

    res = client.post(
        f"/api/inventory/{coin['id']}/move",
        json={"purchase_order_id": right.id, "version": coin["version"]},
        headers=admin_headers,
    )

    assert res.status_code == 409
    db.expire_all()
    row = db.get(InventoryItem, coin["id"])
    assert row is not None
    assert row.purchase_order_id == wrong.id


def test_a_move_to_the_purchase_it_is_on_is_a_422(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, _ = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)
    res = client.post(
        f"/api/inventory/{coin['id']}/move",
        json={"purchase_order_id": wrong.id, "version": coin["version"]},
        headers=admin_headers,
    )
    assert res.status_code == 422
    assert "already" in res.json()["detail"]


def test_a_move_to_an_unknown_purchase_is_a_422(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    wrong, _ = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)
    res = client.post(
        f"/api/inventory/{coin['id']}/move",
        json={"purchase_order_id": 10000000, "version": coin["version"]},
        headers=admin_headers,
    )
    assert res.status_code == 422


def test_moving_an_unknown_item_is_a_404(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    _, right = _orders(db)
    res = client.post(
        "/api/inventory/10000000/move",
        json={"purchase_order_id": right.id, "version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 404


def test_a_customer_cannot_move_an_item(
    client: TestClient,
    admin_headers: dict[str, str],
    customer_headers: dict[str, str],
    db: Session,
) -> None:
    wrong, right = _orders(db)
    coin = _coin(client, admin_headers, wrong.id)
    res = client.post(
        f"/api/inventory/{coin['id']}/move",
        json={"purchase_order_id": right.id, "version": coin["version"]},
        headers=customer_headers,
    )
    assert res.status_code == 403
