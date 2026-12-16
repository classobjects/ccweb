# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A certificate's population, as the owner reads it off the cert page.

`PUT /api/inventory/{id}/certifications/{cert}/population` records how many
the grading service has graded at this grade and higher, and when that was
read; the item detail returns them with each certificate.
"""

from __future__ import annotations

from app.models import InventoryItem, ItemCertification
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, patch_current


def _certified(db: Session, number: str = "8123456-001") -> InventoryItem:
    """An item holding one certificate."""
    item = build_bare_item(db)
    db.add(ItemCertification(inventory_item_id=item.id, cert_number=number))
    db.flush()
    return item


def _population(
    client: TestClient,
    headers: dict[str, str],
    item: InventoryItem,
    number: str,
    body: dict[str, object],
) -> Response:
    """PUT a population and hand back the response."""
    return client.put(
        f"/api/inventory/{item.id}/certifications/{number}/population",
        headers=headers,
        json=body,
    )


def test_a_population_is_recorded_and_read_back(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)
    version = item.version

    response = _population(
        client,
        admin_headers,
        item,
        "8123456-001",
        {"pop_at_grade": 7, "pop_higher": 1206, "pop_as_of": "2026-12-10"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "cert_number": "8123456-001",
        "grading_service": None,
        "pop_at_grade": 7,
        "pop_higher": 1206,
        "pop_as_of": "2026-12-10",
        "image_front_url": None,
        "image_back_url": None,
        "price_guide": None,
        "price_guide_as_of": None,
    }
    detail = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert detail["certifications"] == [response.json()]
    # Not a field the editor saves: an editor open on the item stays current.
    db.expire_all()
    assert db.get_one(InventoryItem, item.id).version == version


def test_nulls_clear_a_population(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)
    _population(
        client,
        admin_headers,
        item,
        "8123456-001",
        {"pop_at_grade": 7, "pop_higher": 1206, "pop_as_of": "2026-12-10"},
    )

    response = _population(client, admin_headers, item, "8123456-001", {})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["pop_at_grade"], body["pop_higher"], body["pop_as_of"]) == (
        None,
        None,
        None,
    )


def test_a_certificate_the_item_does_not_hold_is_not_found(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)

    response = _population(client, admin_headers, item, "9999", {"pop_at_grade": 1})

    assert response.status_code == 404
    assert response.json()["detail"] == "No such certificate on this item"


def test_a_negative_count_is_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _certified(db)

    response = _population(
        client, admin_headers, item, "8123456-001", {"pop_higher": -1}
    )

    assert response.status_code == 422


def test_saving_the_same_certificate_numbers_keeps_the_population(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """The editor saves the whole list of numbers; a number kept keeps its row."""
    item = _certified(db)
    _population(
        client,
        admin_headers,
        item,
        "8123456-001",
        {"pop_at_grade": 7, "pop_higher": 1206, "pop_as_of": "2026-12-10"},
    )

    saved = patch_current(
        client,
        f"/api/inventory/{item.id}",
        json={"cert_numbers": ["8123456-001", "8123456-002"]},
        headers=admin_headers,
    )

    assert saved.status_code == 200, saved.text
    detail = client.get(f"/api/inventory/{item.id}", headers=admin_headers).json()
    assert [
        (c["cert_number"], c["pop_at_grade"]) for c in detail["certifications"]
    ] == [
        ("8123456-001", 7),
        ("8123456-002", None),
    ]
