# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The NGC certs import: population, price guide and photographs from saved pages.

The owner's browser saves NGC's cert-lookup pages (docs/ngc-cert-pages.md);
the console uploads the files, previews what they would change, and applies
the changes chosen. Every page here is synthetic: submissions 99xxxxx are
past any NGC has issued.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from app.models import (
    Grade,
    GradingService,
    InventoryItem,
    ItemCertification,
    ItemFieldChange,
    StrikeType,
)
from app.ngc_cert import IMAGE_HOST
from app.routers import ngc_certs
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.builders import build_bare_item, code_id

PREVIEW = "/api/ngc-certs/preview"
APPLY = "/api/ngc-certs/apply"
FOLDER = "0123456789abcdef0123456789abcdef01234567"


def _image(cert: str, side: str) -> str:
    """A full-size photograph's address as NGC names it."""
    return f"{IMAGE_HOST}{FOLDER}/NGC{cert}_{side}.JPG"


def _page(
    cert: str,
    *,
    grade: str = "MS 69",
    read: str | None = "2026-12-21",
    price: str = "$40.00",
    population: str = "In MS 69: 1,634 In Higher Grades: 517",
    images: bool = True,
) -> dict[str, object]:
    """One saved cert page as the console script writes it."""
    record: dict[str, object] = {
        "path": f"/certlookup/{cert}/69/",
        "found": True,
        "imgs": [_image(cert, "OBV"), _image(cert, "REV")] if images else [],
        "text": (
            f"Cert # {cert} Description 1992 D Columbus S$1 Grade {grade} Grade "
            f"Date (YYYY-MM-DD) 2013-12-16 NGC Price Guide Value {price} Total "
            f"Graded by NGC {population} Research this coin"
        ),
    }
    if read is not None:
        record["read"] = read
    return record


def _coin(
    db: Session,
    cert: str | None,
    *,
    grader: str = "NGC",
    grade: str | None = "69",
    strike: str | None = "business",
) -> InventoryItem:
    """A graded coin holding one certificate."""
    item = build_bare_item(
        db,
        grading_service_id=code_id(db, GradingService, grader),
        grade_id=code_id(db, Grade, grade) if grade else None,
        strike_type_id=code_id(db, StrikeType, strike) if strike else None,
        description="1992-D Columbus dollar",
    )
    if cert is not None:
        db.add(
            ItemCertification(
                inventory_item_id=item.id,
                grading_service_id=item.grading_service_id,
                cert_number=cert,
            )
        )
    db.commit()
    db.refresh(item)
    return item


def _upload(client: TestClient, headers: dict[str, str], *files: object) -> Response:
    """Upload these files, each a list of records, for a preview."""
    return client.post(
        PREVIEW,
        files=[
            ("files", (f"ngc-{at}.json", json.dumps(pages), "application/json"))
            for at, pages in enumerate(files)
        ],
        headers=headers,
    )


def _preview(
    client: TestClient, headers: dict[str, str], *files: object
) -> dict[str, Any]:
    """The preview's body."""
    response = _upload(client, headers, *files)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _row(body: dict[str, Any], item: InventoryItem) -> dict[str, Any]:
    """The preview's row for one item."""
    rows = [row for row in body["rows"] if row["item_id"] == item.id]
    assert len(rows) == 1, body
    return rows[0]


def _cert(db: Session, item: InventoryItem) -> ItemCertification:
    """The item's one certificate, as stored now."""
    db.expire_all()
    return db.scalars(
        select(ItemCertification).where(ItemCertification.inventory_item_id == item.id)
    ).one()


def test_the_preview_matches_a_cert_with_or_without_its_hyphen(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    hyphen = _coin(db, "9900001-001")
    bare = _coin(db, "9900001002")
    pcgs = _coin(db, "9900001-003", grader="PCGS")
    body = _preview(
        client,
        admin_headers,
        [_page("9900001-001"), _page("9900001-002"), _page("9900001-003")],
    )
    assert {row["item_id"] for row in body["rows"]} == {hyphen.id, bare.id}
    row = _row(body, bare)
    assert row["cert_number"] == "9900001002"
    assert row["cert"] == "9900001-002"
    assert row["ngc_description"] == "1992 D Columbus S$1"
    assert row["description"] == "1992-D Columbus dollar"
    assert (row["grade"], row["recorded_grade"], row["grade_agrees"]) == (
        "MS 69",
        "MS69",
        True,
    )
    assert (row["new_pop_at_grade"], row["new_pop_higher"]) == (1634, 517)
    assert Decimal(row["new_price_guide"]) == Decimal("40.00")
    assert row["new_image_front_url"] == _image("9900001-002", "OBV")
    assert row["read"] == "2026-12-21"
    assert row["file"] == "ngc-0.json"
    # A certificate another service's coin holds is not NGC's.
    assert body["not_in_collection"] == [{"cert": "9900001-003", "item_code": None}]
    assert pcgs.id not in {row["item_id"] for row in body["rows"]}


def test_the_preview_lists_both_sides_of_a_mismatch(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    missing = _coin(db, "9900002-001")
    _coin(db, "9900002-002")
    body = _preview(
        client,
        admin_headers,
        [_page("9900002-002"), _page("9900002-003"), {"status": 200, "text": "limit"}],
    )
    assert body["records"] == 3
    assert body["pages"] == 2
    assert [miss["cert"] for miss in body["not_in_collection"]] == ["9900002-003"]
    assert {"cert": "9900002-001", "item_code": missing.item_code} in body[
        "not_in_files"
    ]
    assert body["skipped"] == [
        {
            "file": "ngc-0.json",
            "record": 3,
            "reason": "the page holds no certificate (a refused or empty page)",
        }
    ]


@pytest.mark.parametrize(
    ("grade", "strike", "page", "agrees"),
    [
        ("68", "business", "MS 69", False),
        ("69", "proof", "MS 69", False),
        ("70", "proof", "PF 70 ULTRA CAMEO", True),
        (None, None, "MS 69", None),
        # A word grade is NGC's description of the grade: nothing to compare.
        ("65", "business", "GEM UNCIRCULATED", None),
    ],
)
def test_the_preview_flags_a_grade_that_differs(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    grade: str | None,
    strike: str | None,
    page: str,
    agrees: bool | None,
) -> None:
    item = _coin(db, "9900003-001", grade=grade, strike=strike)
    row = _row(
        _preview(client, admin_headers, [_page("9900003-001", grade=page)]), item
    )
    assert row["grade"] == page
    assert row["grade_agrees"] is agrees


def test_a_cert_ngc_did_not_find_offers_nothing(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900004-001")
    record = {
        "path": "/certlookup/9900004-001/69/",
        "read": "2026-12-18",
        "found": False,
    }
    row = _row(_preview(client, admin_headers, [record]), item)
    assert row["found"] is False
    assert (row["new_pop_at_grade"], row["new_price_guide"]) == (None, None)
    assert row["new_image_front_url"] is None
    assert row["grade_agrees"] is None


def test_the_latest_record_of_several_files_wins(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900005-001")
    newer = [_page("9900005-001", price="$50.00")]
    undated = [_page("9900005-001", read=None, price="$10.00")]
    row = _row(_preview(client, admin_headers, newer, undated), item)
    assert Decimal(row["new_price_guide"]) == Decimal("50.00")
    assert row["file"] == "ngc-0.json"


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (b"not json", "is not JSON"),
        (b'{"a": 1}', "list of pages"),
        (b'[{"status": 200, "text": "limit"}]', "no NGC certificate"),
        (b'[{"text": "a\\u0000b"}]', "a NUL"),
    ],
)
def test_the_preview_refuses_anything_but_the_saved_files(
    client: TestClient, admin_headers: dict[str, str], content: bytes, says: str
) -> None:
    response = client.post(
        PREVIEW, files=[("files", ("x.json", content))], headers=admin_headers
    )
    assert response.status_code == 422
    assert says in response.json()["detail"]


def test_the_preview_refuses_a_file_over_the_cap(
    client: TestClient, admin_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ngc_certs, "MAX_FILE_BYTES", 100)
    response = _upload(client, admin_headers, [_page("9900001-001")])
    assert response.status_code == 422
    assert "larger than" in response.json()["detail"]


def test_both_routes_are_the_manager_s(
    client: TestClient, customer_headers: dict[str, str]
) -> None:
    files = [("files", ("x.json", b"[]"))]
    assert client.post(PREVIEW, files=files).status_code == 401
    assert (
        client.post(PREVIEW, files=files, headers=customer_headers).status_code == 403
    )
    body: dict[str, object] = {"changes": []}
    assert client.post(APPLY, json=body).status_code == 401
    assert client.post(APPLY, json=body, headers=customer_headers).status_code == 403


def _change(item: InventoryItem, cert: str, **parts: object) -> dict[str, object]:
    """A change as the console sends it from the preview, read on 2026-12-21."""
    return {"item_id": item.id, "cert_number": cert, "read": "2026-12-21", **parts}


def _everything(cert: str) -> dict[str, object]:
    """Every reading of a page, sent for a certificate that holds none."""
    return {
        "population": {"pop_at_grade": 1634, "pop_higher": 517},
        "price_guide": {"price_guide": "40.00"},
        "images": {"front_url": _image(cert, "OBV"), "back_url": _image(cert, "REV")},
    }


def _apply(
    client: TestClient, headers: dict[str, str], changes: list[dict[str, object]]
) -> Response:
    """Apply these changes."""
    return client.post(APPLY, json={"changes": changes}, headers=headers)


def test_apply_writes_the_readings_onto_the_certificate_and_not_the_item(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900006001")
    version = item.version
    changes = [_change(item, "9900006001", **_everything("9900006-001"))]
    response = _apply(client, admin_headers, changes)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "populations": 1,
        "price_guides": 1,
        "images": 1,
        "items": [item.item_code],
    }
    cert = _cert(db, item)
    assert (cert.pop_at_grade, cert.pop_higher, str(cert.pop_as_of)) == (
        1634,
        517,
        "2026-12-21",
    )
    assert (cert.price_guide, str(cert.price_guide_as_of)) == (
        Decimal("40.00"),
        "2026-12-21",
    )
    assert cert.image_front_url == _image("9900006-001", "OBV")
    assert cert.image_back_url == _image("9900006-001", "REV")
    # Readings of the certificate: neither the version nor the history moves,
    # and no grade is touched.
    stored = db.get_one(InventoryItem, item.id)
    assert stored.version == version
    assert stored.grade_id == code_id(db, Grade, "69")
    assert not db.scalars(
        select(ItemFieldChange).where(ItemFieldChange.inventory_item_id == item.id)
    ).all()

    # The same changes again write nothing.
    again = _apply(client, admin_headers, changes)
    assert again.status_code == 200, again.text
    assert again.json() == {
        "populations": 0,
        "price_guides": 0,
        "images": 0,
        "items": [],
    }


def test_applying_a_preview_twice_changes_nothing_the_second_time(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """Preview, apply, preview again: the readings are all recorded as read."""
    item = _coin(db, "9900007-001")
    page = _page("9900007-001")
    row = _row(_preview(client, admin_headers, [page]), item)
    change = _change(item, "9900007-001", **_everything("9900007-001"))
    assert _apply(client, admin_headers, [change]).status_code == 200
    row = _row(_preview(client, admin_headers, [page]), item)
    assert (row["pop_at_grade"], row["pop_higher"], row["pop_as_of"]) == (
        row["new_pop_at_grade"],
        row["new_pop_higher"],
        row["read"],
    )
    assert Decimal(row["price_guide"]) == Decimal(row["new_price_guide"])
    assert row["price_guide_as_of"] == row["read"]
    assert row["image_front_url"] == row["new_image_front_url"]


def test_apply_refuses_a_price_guide_changed_since_the_preview(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900008-001")
    cert = _cert(db, item)
    cert.price_guide = Decimal("30.00")
    db.commit()
    stale = _change(item, "9900008-001", price_guide={"price_guide": "40.00"})
    response = _apply(client, admin_headers, [stale])
    assert response.status_code == 409
    assert item.item_code in response.json()["detail"]
    assert _cert(db, item).price_guide == Decimal("30.00")

    seen = _change(
        item,
        "9900008-001",
        price_guide={"price_guide": "40.00", "was_price_guide": "30.00"},
    )
    assert _apply(client, admin_headers, [seen]).status_code == 200
    assert _cert(db, item).price_guide == Decimal("40.00")


def test_apply_refuses_image_addresses_changed_since_the_preview(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900009-001")
    cert = _cert(db, item)
    cert.image_front_url = "https://old.example/front.jpg"
    db.commit()
    images = {
        "front_url": _image("9900009-001", "OBV"),
        "back_url": _image("9900009-001", "REV"),
    }
    stale = _change(item, "9900009-001", images=images)
    assert _apply(client, admin_headers, [stale]).status_code == 409
    seen = _change(
        item,
        "9900009-001",
        images={**images, "was_front_url": "https://old.example/front.jpg"},
    )
    assert _apply(client, admin_headers, [seen]).status_code == 200
    assert _cert(db, item).image_front_url == _image("9900009-001", "OBV")


@pytest.mark.parametrize(
    ("front", "back"),
    [
        # The sides swapped.
        ("REV", "OBV"),
        # A thumbnail is not stored.
        ("OBV@200X300", "REV"),
    ],
)
def test_apply_refuses_an_address_that_is_not_this_cert_s_side(
    client: TestClient,
    admin_headers: dict[str, str],
    db: Session,
    front: str,
    back: str,
) -> None:
    item = _coin(db, "9900010-001")
    change = _change(
        item,
        "9900010-001",
        population={"pop_at_grade": 1, "pop_higher": 2},
        images={
            "front_url": _image("9900010-001", front),
            "back_url": _image("9900010-001", back),
        },
    )
    assert _apply(client, admin_headers, [change]).status_code == 422
    assert _cert(db, item).pop_at_grade is None


def test_apply_writes_nothing_when_one_change_is_refused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    good = _coin(db, "9900011-001")
    other = _coin(db, "9900011-002", grader="PCGS")
    response = _apply(
        client,
        admin_headers,
        [
            _change(good, "9900011-001", population={"pop_at_grade": 5}),
            _change(other, "9900011-002", population={"pop_at_grade": 5}),
        ],
    )
    assert response.status_code == 422
    assert "holds no NGC certificate" in response.json()["detail"]
    assert _cert(db, good).pop_at_grade is None


def test_apply_refuses_an_empty_change(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900012-001")
    response = _apply(client, admin_headers, [_change(item, "9900012-001")])
    assert response.status_code == 422
    assert "must carry" in response.json()["detail"]


def test_a_population_without_a_higher_count_is_kept_as_read(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900013-001", grade="58")
    row = _row(
        _preview(
            client,
            admin_headers,
            [_page("9900013-001", grade="AU 58", population="In AU 58: 2,089")],
        ),
        item,
    )
    assert (row["new_pop_at_grade"], row["new_pop_higher"]) == (2089, None)
    change = _change(item, "9900013-001", population={"pop_at_grade": 2089})
    assert _apply(client, admin_headers, [change]).status_code == 200
    cert = _cert(db, item)
    assert (cert.pop_at_grade, cert.pop_higher) == (2089, None)


def test_apply_refuses_a_population_changed_since_the_preview(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    """The preview showed none; the owner then typed a later reading."""
    item = _coin(db, "9900014-001")
    cert = _cert(db, item)
    cert.pop_at_grade, cert.pop_higher = 1700, 520
    cert.pop_as_of = date(2026, 12, 22)
    db.commit()
    stale = _change(
        item, "9900014-001", population={"pop_at_grade": 1634, "pop_higher": 517}
    )
    response = _apply(client, admin_headers, [stale])
    assert response.status_code == 409
    assert "population" in response.json()["detail"]
    assert _cert(db, item).pop_at_grade == 1700

    seen = _change(
        item,
        "9900014-001",
        population={
            "pop_at_grade": 1634,
            "pop_higher": 517,
            "was_pop_at_grade": 1700,
            "was_pop_higher": 520,
            "was_pop_as_of": "2026-12-22",
        },
    )
    assert _apply(client, admin_headers, [seen]).status_code == 200
    assert (_cert(db, item).pop_at_grade, str(_cert(db, item).pop_as_of)) == (
        1634,
        "2026-12-21",
    )


def test_a_cert_stored_with_a_stray_space_is_applied(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900015-001 ")
    row = _row(_preview(client, admin_headers, [_page("9900015-001")]), item)
    assert row["cert_number"] == "9900015-001 "
    change = _change(item, row["cert_number"], population={"pop_at_grade": 7})
    response = _apply(client, admin_headers, [change])
    assert response.status_code == 200, response.text
    assert _cert(db, item).pop_at_grade == 7


def test_two_items_holding_one_cert_are_each_flagged(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    first = _coin(db, "9900016-001")
    second = _coin(db, "9900016001")
    alone = _coin(db, "9900016-002")
    body = _preview(client, admin_headers, [_page("9900016-001"), _page("9900016-002")])
    assert _row(body, first)["holders"] == 2
    assert _row(body, second)["holders"] == 2
    assert _row(body, alone)["holders"] == 1


@pytest.mark.parametrize("gone", ["deleted_at", "split_at"])
def test_a_deleted_item_or_split_lot_holds_no_cert(
    client: TestClient, admin_headers: dict[str, str], db: Session, gone: str
) -> None:
    item = _coin(db, "9900017-001")
    setattr(item, gone, datetime.now(UTC))
    db.commit()
    body = _preview(client, admin_headers, [_page("9900017-001")])
    assert body["rows"] == []
    assert body["not_in_collection"] == [{"cert": "9900017-001", "item_code": None}]
    assert item.item_code not in {miss["item_code"] for miss in body["not_in_files"]}
    change = _change(item, "9900017-001", population={"pop_at_grade": 7})
    response = _apply(client, admin_headers, [change])
    assert response.status_code == 422
    assert _cert(db, item).pop_at_grade is None


def test_apply_refuses_an_image_on_another_host(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    item = _coin(db, "9900018-001")
    elsewhere = "https://images.example.com/f/NGC9900018-001_OBV.JPG"
    change = _change(
        item,
        "9900018-001",
        population={"pop_at_grade": 7},
        images={"front_url": elsewhere, "back_url": _image("9900018-001", "REV")},
    )
    response = _apply(client, admin_headers, [change])
    assert response.status_code == 422
    assert "not NGC's full-size" in response.json()["detail"]
    cert = _cert(db, item)
    assert (cert.image_front_url, cert.pop_at_grade) == (None, None)
