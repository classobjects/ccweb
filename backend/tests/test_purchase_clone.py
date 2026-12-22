# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`POST /api/purchase-orders/{id}/clone`: a repeat order from the same seller.

A copy of the purchase and of each live item on it, under a new order number,
with everything but the serials and the grading certificates.
docs/specs/entry-panels-design.md, *Cloning a purchase*.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import (
    CurrencyDetail,
    ErrorType,
    Image,
    InventoryItem,
    ItemAttribute,
    ItemAttributeLink,
    ItemCertification,
    ItemError,
    ItemImage,
    ItemStatus,
    PurchaseOrder,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.builders import build_purchase_order, code_id


def _order(db: Session) -> PurchaseOrder:
    """A purchase with a seller's details on it, for items to be entered on."""
    order = build_purchase_order(db, vendor_name="Repeat Seller")
    order.order_number = "R-1"
    order.source_url = "https://example.com/orders/1"
    order.notes = "Monthly standing order"
    db.commit()
    return order


def _enter(client: TestClient, headers: dict[str, str], **body: object) -> int:
    """Enter one item through the console's own path; its id."""
    res = client.post("/api/inventory", json=body, headers=headers)
    assert res.status_code == 201, res.text
    return int(res.json()["id"])


def _coin(client: TestClient, headers: dict[str, str], order_id: int) -> int:
    return _enter(
        client,
        headers,
        purchase_order_id=order_id,
        item_kind="coin",
        source_title="2024 Silver Eagle",
        year_start=2024,
        item_cost="38.50",
        shipping_cost="4.00",
        country="US",
        grade="MS70",
        grading_service="PCGS",
        cert_number="12345678",
    )


def _note(client: TestClient, headers: dict[str, str], order_id: int) -> int:
    return _enter(
        client,
        headers,
        purchase_order_id=order_id,
        item_kind="currency",
        source_title="1957 $1 Silver Certificate",
        item_cost="20.00",
        note_type="silver_certificate",
        series_year=1957,
        series_letter="B",
        seal_color="blue",
        serial_number="A12345678B",
        coolness_index="12.50",
        star_run_size=3200,
    )


def _clone(
    client: TestClient, headers: dict[str, str], order_id: int, number: str = "R-2"
) -> dict:
    res = client.post(
        f"/api/purchase-orders/{order_id}/clone",
        json={"order_number": number, "ordered_on": "2026-11-30"},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


def _items_of(db: Session, order_id: int) -> list[InventoryItem]:
    db.expire_all()
    return list(
        db.scalars(
            select(InventoryItem)
            .where(InventoryItem.purchase_order_id == order_id)
            .order_by(InventoryItem.id)
        )
    )


def test_a_clone_copies_the_purchase_and_its_items(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    _coin(client, admin_headers, order.id)
    _note(client, admin_headers, order.id)

    body = _clone(client, admin_headers, order.id)

    assert body["id"] != order.id
    assert body["order_number"] == "R-2"
    assert body["ordered_on"] == "2026-11-30"
    assert body["vendor"] == "Repeat Seller"
    assert body["source_url"] == "https://example.com/orders/1"
    assert body["notes"] == "Monthly standing order"
    assert len(body["lines"]) == 2

    old, new = _items_of(db, order.id), _items_of(db, body["id"])
    ordered = code_id(db, ItemStatus, "ordered")
    for a, b in zip(old, new, strict=True):
        assert b.item_code != a.item_code
        assert b.status_id == ordered
        for column in (
            "item_kind_id",
            "source_title",
            "item_cost",
            "shipping_cost",
            "total_cost",
            "grade_id",
            "grading_service_id",
            "country_id",
            "tax_rate",
            "year_start",
        ):
            assert getattr(b, column) == getattr(a, column), column
        assert b.description.strip()


def test_a_clone_leaves_serials_and_certs_behind(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    coin_id = _coin(client, admin_headers, order.id)
    _note(client, admin_headers, order.id)
    assert (
        db.scalar(
            select(func.count()).where(ItemCertification.inventory_item_id == coin_id)
        )
        == 1
    )

    body = _clone(client, admin_headers, order.id)

    new_coin, new_note = _items_of(db, body["id"])
    assert (
        db.scalar(
            select(func.count()).where(
                ItemCertification.inventory_item_id == new_coin.id
            )
        )
        == 0
    )
    detail = db.get(CurrencyDetail, new_note.id)
    assert detail is not None
    assert detail.serial_number is None
    assert detail.coolness_index is None
    assert detail.star_run_size is None
    # The note's other facts come across.
    assert detail.series_year == 1957
    assert detail.series_letter == "B"


def test_a_clone_does_not_carry_the_grading_flag(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """Whether a piece goes for grading is decided on the piece in hand."""
    order = _order(db)
    coin_id = _coin(client, admin_headers, order.id)
    coin = db.get(InventoryItem, coin_id)
    assert coin is not None
    coin.grading_flag = "send"
    db.commit()

    body = _clone(client, admin_headers, order.id)

    (copy,) = _items_of(db, body["id"])
    assert copy.grading_flag is None


def test_a_clone_skips_deleted_and_split_items(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    keep = _coin(client, admin_headers, order.id)
    gone = db.get(InventoryItem, _coin(client, admin_headers, order.id))
    split = db.get(InventoryItem, _coin(client, admin_headers, order.id))
    assert gone is not None and split is not None
    gone.deleted_at = datetime.now(UTC)
    split.split_at = datetime.now(UTC)
    db.commit()

    body = _clone(client, admin_headers, order.id)

    copies = _items_of(db, body["id"])
    assert len(copies) == 1
    original = db.get(InventoryItem, keep)
    assert original is not None
    assert copies[0].source_title == original.source_title


def test_a_clone_copies_errors_hand_set_attributes_and_photos(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    item_id = _coin(client, admin_headers, order.id)
    db.add(
        ItemError(
            inventory_item_id=item_id,
            error_type_id=code_id(db, ErrorType, "off_center"),
        )
    )
    db.add(
        ItemAttributeLink(
            inventory_item_id=item_id,
            item_attribute_id=code_id(db, ItemAttribute, "star"),
        )
    )
    image = Image(
        sha256="ab" * 32,
        storage_key="k/clone.jpg",
        media_type="image/jpeg",
        byte_size=10,
    )
    db.add(image)
    db.flush()
    db.add(ItemImage(inventory_item_id=item_id, image_id=image.id, is_primary=True))
    db.commit()

    body = _clone(client, admin_headers, order.id)

    (copy,) = _items_of(db, body["id"])
    assert db.scalars(
        select(ItemError.error_type_id).where(ItemError.inventory_item_id == copy.id)
    ).all() == [code_id(db, ErrorType, "off_center")]
    assert (
        code_id(db, ItemAttribute, "star")
        in db.scalars(
            select(ItemAttributeLink.item_attribute_id).where(
                ItemAttributeLink.inventory_item_id == copy.id,
                ItemAttributeLink.removed_at.is_(None),
            )
        ).all()
    )
    links = db.scalars(
        select(ItemImage).where(ItemImage.inventory_item_id == copy.id)
    ).all()
    assert [(link.image_id, link.is_primary) for link in links] == [(image.id, True)]


def test_a_clone_keeps_the_tax_and_drops_the_listing(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    # A repeat order is taxed as the first was, but is bought from a listing
    # of its own: the old one's address and item id would match it to the
    # wrong eBay order.
    order = _order(db)
    _enter(
        client,
        admin_headers,
        purchase_order_id=order.id,
        item_kind="coin",
        source_title="2024 Silver Eagle",
        item_cost="38.50",
        shipping_cost="4.00",
        tax_rate="0",
        tax_includes_shipping=False,
        listing_url="https://www.ebay.com/itm/123456789012",
        sellers_item_id="123456789012",
    )

    body = _clone(client, admin_headers, order.id)

    (copy,) = _items_of(db, body["id"])
    assert str(copy.tax_rate) == "0.0000"
    assert copy.tax_includes_shipping is False
    assert str(copy.sales_tax) == "0.00"
    assert copy.listing_url is None
    assert copy.sellers_item_id is None
    (line,) = body["lines"]
    assert line["sales_tax"] == "0.00"
    assert line["tax_rate"] == "0.0000"
    assert line["tax_includes_shipping"] is False


def test_a_purchase_with_no_items_clones_to_an_empty_one(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    body = _clone(client, admin_headers, order.id)
    assert body["lines"] == []


def test_a_clone_with_a_used_number_is_a_409_and_writes_nothing(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    _coin(client, admin_headers, order.id)
    before = db.scalar(select(func.count()).select_from(InventoryItem))

    res = client.post(
        f"/api/purchase-orders/{order.id}/clone",
        json={"order_number": "R-1"},
        headers=admin_headers,
    )

    assert res.status_code == 409
    assert "Repeat Seller order R-1 is already recorded" in res.text
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(InventoryItem)) == before


def test_a_blank_clone_number_is_a_422(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    res = client.post(
        f"/api/purchase-orders/{order.id}/clone",
        json={"order_number": "   "},
        headers=admin_headers,
    )
    assert res.status_code == 422


def test_a_future_clone_date_is_a_422(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    res = client.post(
        f"/api/purchase-orders/{order.id}/clone",
        json={"order_number": "R-9", "ordered_on": "2999-01-01"},
        headers=admin_headers,
    )
    assert res.status_code == 422


def test_cloning_an_unknown_purchase_is_a_404(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    res = client.post(
        "/api/purchase-orders/10000000/clone",
        json={"order_number": "R-2"},
        headers=admin_headers,
    )
    assert res.status_code == 404


def test_a_customer_cannot_clone_a_purchase(
    client: TestClient, customer_headers: dict[str, str], db: Session
) -> None:
    order = _order(db)
    res = client.post(
        f"/api/purchase-orders/{order.id}/clone",
        json={"order_number": "R-2"},
        headers=customer_headers,
    )
    assert res.status_code == 403
