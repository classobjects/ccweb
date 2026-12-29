# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Making a split lot one item again.

`app.splitting.undo_split` and `/api/inventory/{id}/undo-split`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from app import lot_writes, offering_writes
from app.models import (
    Image,
    InventoryItem,
    ItemFieldChange,
    ItemImage,
    ItemStatus,
    Listing,
    StorageLocation,
    StorageLocationKind,
)
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.builders import (
    TUBE,
    ListingFactory,
    build_split_lot,
    code_id,
    do_split,
    patch_current,
    set_disposition,
)


def undo(
    client: TestClient, headers: dict[str, str], item_id: int, **body: object
) -> Response:
    """Ask the API to undo this lot's split."""
    return client.post(
        f"/api/inventory/{item_id}/undo-split", json=body, headers=headers
    )


def split_lot(
    client: TestClient, headers: dict[str, str], db: Session, **fields: object
) -> tuple[InventoryItem, list[InventoryItem]]:
    """A lot split into four, and its pieces."""
    lot = build_split_lot(db, **fields)
    assert do_split(client, headers, lot.id, TUBE).status_code == 200
    db.expire_all()
    return lot, pieces_of(db, lot)


def pieces_of(db: Session, lot: InventoryItem) -> list[InventoryItem]:
    """The items whose lot this is, oldest first."""
    return list(
        db.scalars(
            select(InventoryItem)
            .where(InventoryItem.parent_item_id == lot.id)
            .order_by(InventoryItem.id)
        )
    )


def live_cost(db: Session) -> Decimal | None:
    """What everything counted cost."""
    return db.scalar(
        select(func.sum(InventoryItem.item_cost)).where(
            InventoryItem.deleted_at.is_(None), InventoryItem.split_at.is_(None)
        )
    )


def test_the_lot_is_one_item_again_and_its_pieces_are_gone(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    cost = live_cost(db)

    response = undo(client, admin_headers, lot.id)

    assert response.status_code == 200, response.text
    assert response.json()["item_code"] == lot.item_code
    assert [p["item_code"] for p in response.json()["pieces"]] == [
        p.item_code for p in pieces
    ]
    db.expire_all()
    assert lot.split_at is None
    assert (lot.piece_count, lot.item_cost) == (4, Decimal("100.00"))
    assert all(p.deleted_at and p.parent_item_id is None for p in pieces)
    assert live_cost(db) == cost
    logged = set(
        db.execute(
            select(ItemFieldChange.inventory_item_id, ItemFieldChange.field_name).where(
                ItemFieldChange.changed_by_id.is_not(None)
            )
        ).tuples()
    )
    assert (lot.id, "split_at") in logged
    assert (pieces[0].id, "deleted_at") in logged


def test_it_can_be_split_and_undone_again(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, _ = split_lot(client, admin_headers, db)
    assert undo(client, admin_headers, lot.id).status_code == 200
    assert do_split(client, admin_headers, lot.id, TUBE).status_code == 200
    db.expire_all()
    assert len(pieces_of(db, lot)) == 4
    assert undo(client, admin_headers, lot.id).status_code == 200


def test_a_lot_not_split_has_nothing_to_undo(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot = build_split_lot(db)
    response = undo(client, admin_headers, lot.id)
    assert response.status_code == 409
    assert "is not split" in response.json()["detail"]


def test_what_was_entered_on_a_piece_is_named_and_kept_until_given_up(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    edited = patch_current(
        client,
        f"/api/inventory/{pieces[1].id}",
        json={"rating": "Prooflike"},
        headers=admin_headers,
    )
    assert edited.status_code == 200, edited.text
    image = Image(
        sha256="a" * 64, storage_key="a.jpg", media_type="image/jpeg", byte_size=1
    )
    db.add(image)
    db.flush()
    db.add(ItemImage(inventory_item_id=pieces[2].id, image_id=image.id))
    db.commit()

    plan = client.get(f"/api/inventory/{lot.id}/undo-split", headers=admin_headers)
    assert [(p["changed"], p["photographs"]) for p in plan.json()["pieces"]] == [
        ([], 0),
        (["rating"], 0),
        ([], 1),
        ([], 0),
    ]
    refused = undo(client, admin_headers, lot.id)
    assert refused.status_code == 409
    assert pieces[1].item_code in refused.json()["detail"]
    db.expire_all()
    assert lot.split_at is not None
    assert undo(client, admin_headers, lot.id, discard_changes=True).status_code == 200


def test_the_split_s_own_status_and_place_are_not_changes(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    kind = db.scalars(select(StorageLocationKind.id)).first()
    here = StorageLocation(storage_location_kind_id=kind, identifier="Box 9")
    db.add(here)
    db.flush()
    lot, pieces = split_lot(client, admin_headers, db, storage_location_id=here.id)
    plan = client.get(f"/api/inventory/{lot.id}/undo-split", headers=admin_headers)
    assert [p["changed"] for p in plan.json()["pieces"]] == [[], [], [], []]

    moved = patch_current(
        client,
        f"/api/inventory/{pieces[0].id}",
        json={"storage_location_id": None},
        headers=admin_headers,
    )
    assert moved.status_code == 200, moved.text
    plan = client.get(f"/api/inventory/{lot.id}/undo-split", headers=admin_headers)
    assert plan.json()["pieces"][0]["changed"] == ["storage_location_id"]


def test_a_piece_received_since_is_a_change(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(
        client, admin_headers, db, status_id=code_id(db, ItemStatus, "ordered")
    )
    got = patch_current(
        client,
        f"/api/inventory/{pieces[0].id}",
        json={"status": "received"},
        headers=admin_headers,
    )
    assert got.status_code == 200, got.text
    plan = client.get(f"/api/inventory/{lot.id}/undo-split", headers=admin_headers)
    assert plan.json()["pieces"][0]["changed"] == ["status"]


@pytest.mark.parametrize("ended", [False, True])
def test_a_piece_ever_offered_refuses_it(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    make_listing: ListingFactory,
    ended: bool,
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    listing: Listing = make_listing(inventory_item_id=pieces[0].id)
    if ended:
        offering_writes.end_offer(db, listing, note="ended")
    db.commit()
    refused = undo(client, admin_headers, lot.id, discard_changes=True)
    assert refused.status_code == 409
    assert "has been offered" in refused.json()["detail"]
    db.expire_all()
    assert lot.split_at is not None
    assert pieces[1].deleted_at is None


def test_a_piece_gone_from_the_collection_refuses_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    set_disposition(db, pieces[3], "returned_by_buyer")
    db.commit()
    refused = undo(client, admin_headers, lot.id, discard_changes=True)
    assert refused.status_code == 409
    assert "no longer in the collection" in refused.json()["detail"]


def test_a_piece_in_a_sales_lot_refuses_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    group = lot_writes.create_lot(db, title="Four rounds")
    db.flush()
    lot_writes.add_member(db, group, pieces[0])
    db.commit()
    refused = undo(client, admin_headers, lot.id, discard_changes=True)
    assert refused.status_code == 409
    assert "take it out of the lot first" in refused.json()["detail"]


def test_a_detached_piece_refuses_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot, pieces = split_lot(client, admin_headers, db)
    client.delete(f"/api/inventory/{pieces[0].id}/parent", headers=admin_headers)
    refused = undo(client, admin_headers, lot.id, discard_changes=True)
    assert refused.status_code == 409
    assert "was detached" in refused.json()["detail"]


def test_a_piece_taken_out_before_the_split_stays(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot = build_split_lot(db, piece_count=5, item_cost=Decimal("50.00"))
    taken = client.post(
        f"/api/inventory/{lot.id}/take-out", json={"count": 1}, headers=admin_headers
    ).json()["piece"]
    assert do_split(client, admin_headers, lot.id, TUBE).status_code == 200
    cost = live_cost(db)

    done = undo(client, admin_headers, lot.id)

    assert done.status_code == 200, done.text
    assert taken["item_code"] not in [p["item_code"] for p in done.json()["pieces"]]
    db.expire_all()
    kept = db.get_one(InventoryItem, taken["id"])
    assert kept.deleted_at is None
    assert kept.parent_item_id == lot.id
    assert live_cost(db) == cost


def test_a_piece_taken_out_of_a_piece_goes_with_it(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    lot = build_split_lot(db)
    halves = {
        "mode": "equal",
        "pieces": [{"source_title": f"Half {n}", "piece_count": 2} for n in (1, 2)],
    }
    assert do_split(client, admin_headers, lot.id, halves).status_code == 200
    db.expire_all()
    first = pieces_of(db, lot)[0]
    client.post(f"/api/inventory/{first.id}/take-out", json={}, headers=admin_headers)
    cost = live_cost(db)

    done = undo(client, admin_headers, lot.id, discard_changes=True)

    assert done.status_code == 200, done.text
    assert len(done.json()["pieces"]) == 3
    db.expire_all()
    assert live_cost(db) == cost


def test_a_piece_s_page_says_its_lot_is_split(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    _, pieces = split_lot(client, admin_headers, db)
    page = client.get(f"/api/inventory/{pieces[0].id}", headers=admin_headers).json()
    assert page["parent_split"] is True
    roll = build_split_lot(db)
    taken = client.post(
        f"/api/inventory/{roll.id}/take-out", json={}, headers=admin_headers
    ).json()["piece"]
    page = client.get(f"/api/inventory/{taken['id']}", headers=admin_headers).json()
    assert page["parent_item_code"] == roll.item_code
    assert page["parent_split"] is False
