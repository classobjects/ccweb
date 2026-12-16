# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A certificate's price guide: the grading service's value, and when it was read.

`PUT /api/inventory/{id}/certifications/{cert}/price-guide` records both
together; the item detail returns them with each certificate. Apart from
the population, which is a different reading.
"""

from __future__ import annotations

from app.models import InventoryItem, ItemCertification
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from tests.builders import build_bare_item

NUMBER = "8123456-001"


def _certified(db: Session) -> InventoryItem:
    """An item holding one certificate."""
    item = build_bare_item(db)
    db.add(ItemCertification(inventory_item_id=item.id, cert_number=NUMBER))
    db.flush()
    return item


def _guide(
    client: TestClient,
    headers: dict[str, str],
    item: InventoryItem,
    body: dict[str, object],
    number: str = NUMBER,
) -> Response:
    """PUT a price guide and hand back the response."""
    return client.put(
        f"/api/inventory/{item.id}/certifications/{number}/price-guide",
        headers=headers,
        json=body,
    )


def test_a_price_guide_is_recorded_and_read_back(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)
    version = item.version

    response = _guide(
        client,
        admin_headers,
        item,
        {"price_guide": "142.50", "price_guide_as_of": "2026-12-16"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["price_guide"] == "142.50"
    assert body["price_guide_as_of"] == "2026-12-16"
    detail = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert detail["certifications"] == [body]
    # Not a field the editor saves: an editor open on the item stays current.
    db.expire_all()
    assert db.get_one(InventoryItem, item.id).version == version


def test_a_price_guide_leaves_the_population_alone(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)
    client.put(
        f"/api/inventory/{item.id}/certifications/{NUMBER}/population",
        headers=admin_headers,
        json={"pop_at_grade": 7, "pop_higher": 12, "pop_as_of": "2026-12-01"},
    )

    body = _guide(
        client, admin_headers, item, {"price_guide": "80", "price_guide_as_of": None}
    ).json()

    assert (body["pop_at_grade"], body["pop_higher"], body["pop_as_of"]) == (
        7,
        12,
        "2026-12-01",
    )


def test_nulls_clear_a_price_guide(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)
    _guide(
        client,
        admin_headers,
        item,
        {"price_guide": "80.00", "price_guide_as_of": "2026-12-16"},
    )

    body = _guide(client, admin_headers, item, {}).json()

    assert (body["price_guide"], body["price_guide_as_of"]) == (None, None)


def test_a_negative_or_fractional_cent_price_guide_is_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)

    assert _guide(client, admin_headers, item, {"price_guide": "-1"}).status_code == 422
    assert (
        _guide(client, admin_headers, item, {"price_guide": "1.005"}).status_code == 422
    )


def test_a_price_guide_for_another_certificate_is_404(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)

    response = _guide(
        client, admin_headers, item, {"price_guide": "1"}, number="9999999-999"
    )

    assert response.status_code == 404
