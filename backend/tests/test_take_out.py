# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Taking rounds out of a roll one at a time, the roll staying an item.

`app.splitting.take_out` and `POST /api/inventory/{id}/take-out`.
"""

from __future__ import annotations

from decimal import Decimal

from app.models import (
    InventoryItem,
    ItemFieldChange,
    ItemStatusHistory,
    Listing,
    StorageForm,
)
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.builders import TUBE, build_split_lot, do_split
from tests.conftest import item_id_of


def take(
    client: TestClient, headers: dict[str, str], item_id: int, **body: object
) -> Response:
    """Ask the API to take pieces out of this item."""
    return client.post(f"/api/inventory/{item_id}/take-out", json=body, headers=headers)


def test_one_round_taken_out_carries_one_round_s_share(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)  # 4 pieces, $100.00 and $8.00 shipping

    response = take(client, admin_headers, roll.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["item_code"] == roll.item_code
    assert body["piece_count"] == 3
    assert body["item_cost"] == "75.00"
    assert body["shipping_cost"] == "6.00"
    piece = body["piece"]
    assert piece["piece_count"] == 1
    assert piece["item_cost"] == "25.00"
    assert piece["shipping_cost"] == "2.00"
    assert piece["item_code"] != roll.item_code


def test_the_roll_stays_an_item_and_the_round_points_back_at_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    piece_id = take(client, admin_headers, roll.id).json()["piece"]["id"]

    db.expire_all()
    piece = db.get(InventoryItem, piece_id)
    assert piece is not None
    assert piece.parent_item_id == roll.id
    assert piece.attributes["split_from"] == roll.item_code
    assert piece.attributes["split_mode"] == "taken_out"
    kept = db.get(InventoryItem, roll.id)
    assert kept is not None
    assert kept.split_at is None


def test_several_taken_at_once_carry_their_share_and_reconcile(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(
        db, piece_count=3, item_cost=Decimal("10.00"), shipping_cost=Decimal("1.00")
    )

    body = take(client, admin_headers, roll.id, count=2).json()

    assert body["piece"]["piece_count"] == 2
    assert Decimal(body["piece"]["item_cost"]) + Decimal(body["item_cost"]) == Decimal(
        "10.00"
    )
    assert Decimal(body["piece"]["shipping_cost"]) + Decimal(
        body["shipping_cost"]
    ) == Decimal("1.00")
    assert body["piece_count"] == 1


def test_taking_out_does_not_change_what_the_collection_cost(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(
        db, piece_count=7, item_cost=Decimal("33.33"), shipping_cost=Decimal("4.01")
    )
    ids = [roll.id]
    for _ in range(3):
        ids.append(take(client, admin_headers, roll.id).json()["piece"]["id"])

    db.expire_all()
    items = [db.get(InventoryItem, i) for i in ids]
    assert sum(i.item_cost for i in items if i) == Decimal("33.33")
    assert sum(i.shipping_cost for i in items if i) == Decimal("4.01")
    assert sum(i.piece_count for i in items if i) == 7


def test_the_round_comes_out_as_a_single_piece_where_the_roll_was(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    body = take(client, admin_headers, roll.id).json()

    db.expire_all()
    piece = db.get(InventoryItem, body["piece"]["id"])
    assert piece is not None
    single = db.scalars(
        select(StorageForm.id).where(StorageForm.code == "single")
    ).one()
    assert piece.storage_form_id == single
    assert piece.storage_location_id == roll.storage_location_id
    assert piece.status_id == roll.status_id
    opening = db.scalars(
        select(ItemStatusHistory.note).where(
            ItemStatusHistory.inventory_item_id == piece.id
        )
    ).one()
    assert opening == f"taken out of {roll.item_code}"


def test_the_roll_s_history_records_what_it_holds_and_carries_now(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    take(client, admin_headers, roll.id)

    logged = {
        row.field_name: (row.old_value, row.new_value)
        for row in db.scalars(
            select(ItemFieldChange).where(ItemFieldChange.inventory_item_id == roll.id)
        )
    }
    assert [str(v) for v in logged["piece_count"]] == ["4", "3"]
    assert Decimal(str(logged["item_cost"][1])) == Decimal("75.00")
    assert Decimal(str(logged["shipping_cost"][1])) == Decimal("6.00")


def test_a_round_taken_from_a_piece_of_a_lot_points_at_the_lot(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """Every piece is one step from its lot, as the reports expect."""
    box = build_split_lot(db)
    rolls = do_split(
        client,
        admin_headers,
        box.id,
        {
            "mode": "equal",
            "pieces": [
                {"source_title": "Roll A", "piece_count": 2},
                {"source_title": "Roll B", "piece_count": 2},
            ],
        },
    ).json()["pieces"]

    body = take(client, admin_headers, rolls[0]["id"])

    assert body.status_code == 200, body.text
    db.expire_all()
    piece = db.get(InventoryItem, body.json()["piece"]["id"])
    assert piece is not None
    assert piece.parent_item_id == box.id


def test_the_last_piece_cannot_be_taken_out(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """What is left would be nothing: the roll itself is the last round."""
    roll = build_split_lot(db, piece_count=2)

    response = take(client, admin_headers, roll.id, count=2)

    assert response.status_code == 409
    assert "fewer than 2" in response.json()["detail"]
    single = build_split_lot(db, piece_count=1)
    assert take(client, admin_headers, single.id).status_code == 409


def test_nothing_or_less_cannot_be_taken_out(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    assert take(client, admin_headers, roll.id, count=0).status_code == 422
    assert take(client, admin_headers, roll.id, count=-1).status_code == 422


def test_a_split_lot_cannot_be_taken_from(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    do_split(client, admin_headers, roll.id, TUBE)

    response = take(client, admin_headers, roll.id)

    assert response.status_code == 409
    assert "split" in response.json()["detail"]


def test_a_deleted_roll_cannot_be_taken_from(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    assert client.delete(f"/api/inventory/{roll.id}", headers=admin_headers).is_success

    assert take(client, admin_headers, roll.id).status_code in (404, 409)


def test_a_listed_roll_asks_first(
    client: TestClient, admin_headers: dict[str, str], listing: Listing, db: Session
) -> None:
    """What is offered changes, so the owner is told before it does."""
    roll = db.get(InventoryItem, item_id_of(listing))
    assert roll is not None
    roll.piece_count = 5
    db.commit()

    refused = take(client, admin_headers, roll.id)
    assert refused.status_code == 409
    taken = take(client, admin_headers, roll.id, acknowledge_for_sale=True)
    assert taken.status_code == 200, taken.text


def test_an_ordered_roll_cannot_be_taken_from(
    client: TestClient,
    admin_headers: dict[str, str],
    customer_headers: dict[str, str],
    listing: Listing,
    db: Session,
) -> None:
    roll = db.get(InventoryItem, item_id_of(listing))
    assert roll is not None
    roll.piece_count = 5
    db.commit()
    placed = client.post(
        "/api/orders",
        json={"items": [{"listing_id": listing.id, "quantity": 1}]},
        headers=customer_headers,
    )
    assert placed.status_code == 201

    response = take(client, admin_headers, roll.id, acknowledge_for_sale=True)
    assert response.status_code == 409
    assert "order" in response.json()["detail"]


def test_taking_out_requires_an_administrator(
    client: TestClient, customer_headers: dict[str, str], db: Session
) -> None:
    roll = build_split_lot(db)
    assert take(client, customer_headers, roll.id).status_code == 403
    assert (
        db.scalar(
            select(func.count())
            .select_from(InventoryItem)
            .where(InventoryItem.parent_item_id == roll.id)
        )
        == 0
    )
