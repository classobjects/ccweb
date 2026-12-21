# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""NGC certs import: fill the collection's NGC certificates from saved pages.

Manager only. The owner's own browser saves NGC's cert-lookup page for each
NGC-graded coin into a file (docs/ngc-cert-pages.md); the console uploads
one or more of them here. Nothing is fetched from NGC: the server reads the
uploaded files and nothing else (docs/reference-data.md).

Two steps, so nothing is written unseen:

* **Preview** reads the files (`app.ngc_cert.read_files`; of several
  records of one certificate, the one read latest) and matches each page to
  the certificates NGC-graded items hold, by number with or without its
  hyphen. Each match shows NGC's description and grade beside the item's,
  with whether the grades agree; the population, the price guide value and
  the full-size photographs' addresses, now and on the page; or that NGC did
  not find the certificate. The certificates the files name that no item
  holds, the collection's that the files do not name, and every record no
  certificate was read from are listed.
* **Apply** locks the items named, checks each change against the database
  again, and writes them in one transaction. A malformed change is a 422,
  and a population, price guide or image addresses changed since the
  preview a 409; either writes nothing.

What is written goes onto the certificate, as typed readings are: the
population (`inventory.record_population`), the price guide with the day it
was read (`inventory.record_price_guide`) and the image addresses. None is
an item field, so the item's version and history do not move, and nothing
here changes a grade: a grade NGC gives otherwise is only reported. The
image addresses are only stored, for the item editor to link.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import grades
from ..deps import AdminUser, DbSession
from ..models import GradingService, InventoryItem, ItemCertification
from ..ngc_cert import (
    CoinSide,
    NgcPage,
    Reading,
    as_ngc_prints,
    cert_key,
    image_cert,
    ngc_grade,
    read_files,
)
from ..schemas import (
    CertPopulationIn,
    CertPriceGuideIn,
    NgcCertApplyIn,
    NgcCertApplyOut,
    NgcCertChangeIn,
    NgcCertMissOut,
    NgcCertPreviewOut,
    NgcCertRowOut,
    NgcSkippedOut,
)
from ..upload_json import storable
from ._tx import committing
from .inventory import record_population, record_price_guide

router = APIRouter(prefix="/ngc-certs", tags=["inventory"])

#: The largest file the preview reads. A page saves as under 2 KB, or some
#: 6 KB in the earlier capture; 8 MiB is past any collection's file.
MAX_FILE_BYTES = 8 * 1024 * 1024

#: The most files read together.
MAX_FILES = 20

#: The grading service whose cert pages these are.
_NGC = "NGC"

_SAVED_FILE = "choose the file of NGC cert pages your browser saved."


def _unprocessable(detail: str) -> HTTPException:
    """A 422 with this message."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
    )


def _parse_file(file: UploadFile) -> object:
    """One uploaded file's JSON; a 422 for anything else.

    One byte past the cap is enough to know the file is over it: the rest
    is never read into memory.
    """
    name = file.filename or "The file"
    raw = file.file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise _unprocessable(
            f"{name} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB: {_SAVED_FILE}"
        )
    try:
        records = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise _unprocessable(f"{name} is not JSON: {_SAVED_FILE}") from exc
    if not storable(records):
        raise _unprocessable(
            f"{name} holds a character no cert page has (a NUL, or half of a "
            f"pair of UTF-16 code units): {_SAVED_FILE}"
        )
    return records


def _read(files: list[UploadFile]) -> Reading:
    """The uploaded files read together; a 422 when they hold no certificate."""
    if len(files) > MAX_FILES:
        raise _unprocessable(f"Choose at most {MAX_FILES} files at once.")
    parsed = [_parse_file(file) for file in files]
    try:
        reading = read_files(parsed)
    except ValueError as exc:
        raise _unprocessable(
            f"A file is not the console script's list of pages: {_SAVED_FILE}"
        ) from exc
    if not reading.pages:
        raise _unprocessable(
            "The files hold no NGC certificate: every page in them was refused "
            "or empty. Save the pages again (docs/ngc-cert-pages.md)."
        )
    return reading


def _ngc_id(db: Session) -> int | None:
    """The id of NGC among the grading services; None where it is not seeded."""
    return db.scalar(select(GradingService.id).where(GradingService.code == _NGC))


def _held(
    db: Session, keys: Iterable[str] | None
) -> list[tuple[ItemCertification, InventoryItem]]:
    """The certificates NGC-graded items hold among `keys` (`cert_key` form).

    Every one when `keys` is None. A certificate is NGC's when its own
    grading service is, or, recorded with none, its item's is. A deleted
    item, or a lot broken into its pieces, holds nothing.
    """
    ngc = _ngc_id(db)
    if ngc is None:
        return []
    query = (
        select(ItemCertification, InventoryItem)
        .join(InventoryItem, InventoryItem.id == ItemCertification.inventory_item_id)
        .where(
            InventoryItem.deleted_at.is_(None),
            InventoryItem.split_at.is_(None),
            func.coalesce(
                ItemCertification.grading_service_id, InventoryItem.grading_service_id
            )
            == ngc,
        )
        .order_by(InventoryItem.item_code, ItemCertification.id)
    )
    if keys is not None:
        wanted = list(keys)
        if not wanted:
            return []
        stored_key = func.replace(
            func.replace(ItemCertification.cert_number, "-", ""), " ", ""
        )
        query = query.where(stored_key.in_(wanted))
    return [(cert, item) for cert, item in db.execute(query).tuples()]


def _grade_agrees(item: InventoryItem, page: NgcPage) -> bool | None:
    """Whether NGC's grade is the item's: number, plus, and strike when both say.

    None when the item has no grade or NGC's has no Sheldon number at its
    head (`app.ngc_cert.ngc_grade`): nothing to compare.
    """
    parsed = ngc_grade(page.grade)
    if parsed is None or item.grade is None:
        return None
    if parsed.grade != item.grade.code:
        return False
    strike = item.strike_type.code if item.strike_type is not None else None
    return parsed.strike_type is None or strike is None or parsed.strike_type == strike


def _row(
    item: InventoryItem,
    cert: ItemCertification,
    page: NgcPage,
    file: str,
    holders: int,
) -> NgcCertRowOut:
    """One certificate the pages name, as the preview shows it."""
    return NgcCertRowOut(
        item_id=item.id,
        item_code=item.item_code,
        description=item.description or "",
        cert_number=cert.cert_number,
        cert=page.cert,
        found=page.found,
        read=page.read,
        file=file,
        ngc_description=page.description,
        grade=page.grade,
        recorded_grade=grades.display_designated(item),
        grade_agrees=_grade_agrees(item, page) if page.found else None,
        holders=holders,
        pop_at_grade=cert.pop_at_grade,
        pop_higher=cert.pop_higher,
        pop_as_of=cert.pop_as_of,
        new_pop_at_grade=page.population,
        new_pop_higher=page.higher,
        price_guide=cert.price_guide,
        price_guide_as_of=cert.price_guide_as_of,
        new_price_guide=page.price_guide,
        new_price_guide_text=page.price_guide_text,
        image_front_url=cert.image_front_url,
        image_back_url=cert.image_back_url,
        new_image_front_url=page.image_front_url or None,
        new_image_back_url=page.image_back_url or None,
    )


def _file_name(files: list[UploadFile], at: int) -> str:
    """The name a file was uploaded under, or its place in the list."""
    return files[at].filename or f"file {at + 1}"


@router.post("/preview")
def preview(
    db: DbSession, _admin: AdminUser, files: list[UploadFile] = File(...)
) -> NgcCertPreviewOut:
    """What the saved cert pages would change; nothing is written.

    `files` are the saved files of NGC cert pages, read together: of
    several records of one certificate, the one read latest. One row per
    certificate of an NGC-graded item that a page names. 422 for a file
    that is not the script's, or files that hold no certificate.
    """
    reading = _read(files)
    held = _held(db, reading.pages)
    holders = Counter(cert_key(cert.cert_number) for cert, _item in held)
    matched = set(holders)
    rows = [
        _row(
            item,
            cert,
            reading.pages[cert_key(cert.cert_number)],
            _file_name(files, reading.source[cert_key(cert.cert_number)]),
            holders[cert_key(cert.cert_number)],
        )
        for cert, item in held
    ]
    not_in_collection = [
        NgcCertMissOut(cert=page.cert)
        for key, page in reading.pages.items()
        if key not in matched
    ]
    not_in_files = [
        NgcCertMissOut(cert=as_ngc_prints(cert.cert_number), item_code=item.item_code)
        for cert, item in _held(db, None)
        if cert_key(cert.cert_number) not in reading.pages
    ]
    return NgcCertPreviewOut(
        records=reading.records,
        pages=len(reading.pages),
        rows=rows,
        not_in_collection=not_in_collection,
        not_in_files=not_in_files,
        skipped=[
            NgcSkippedOut(
                file=_file_name(files, one.file),
                record=one.record + 1,
                reason=one.reason,
            )
            for one in reading.skipped
        ],
    )


def _refuse_foreign_images(change: NgcCertChangeIn) -> None:
    """422 for an address that is not NGC's full-size photograph of this certificate.

    Each must be the full-size file of its side on NGC's image host, of the
    certificate the change names (`app.ngc_cert.image_cert`): an address
    anywhere else is never stored.
    """
    images = change.images
    if images is None:
        return
    wanted = cert_key(change.cert_number)
    sides: tuple[tuple[str, CoinSide], ...] = (
        (images.front_url, "obverse"),
        (images.back_url, "reverse"),
    )
    for url, side in sides:
        named = image_cert(url, side)
        if named is None or cert_key(named) != wanted:
            raise _unprocessable(
                f"Item {change.item_id}: {url} is not NGC's full-size {side} of "
                f"certificate {change.cert_number}. Nothing was changed."
            )


def _check_change(
    db: Session, change: NgcCertChangeIn
) -> tuple[ItemCertification, InventoryItem]:
    """The certificate and item a change names, checked again; a 422 if refused.

    The change must carry something, and the item must hold the
    certificate, be NGC's and not be deleted.
    """
    if (
        change.population is None
        and change.price_guide is None
        and change.images is None
    ):
        raise _unprocessable(
            f"Item {change.item_id}: a change must carry a population, a price "
            "guide or image addresses."
        )
    # Compared as the preview matched them, spaces and hyphens aside: a
    # number stored with a stray space arrives stripped.
    found = [
        (cert, item)
        for cert, item in _held(db, [cert_key(change.cert_number)])
        if item.id == change.item_id
    ]
    if not found:
        raise _unprocessable(
            f"Item {change.item_id} holds no NGC certificate {change.cert_number}. "
            "Nothing was changed."
        )
    return found[0]


def _stale(item: InventoryItem, cert: ItemCertification, what: str) -> HTTPException:
    """The 409 for a certificate's reading changed since the preview."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"{item.item_code}'s {what} for certificate {cert.cert_number} "
        "changed since the preview was read. Preview the files again. Nothing "
        "was changed.",
    )


@dataclass(frozen=True)
class _Checked:
    """A change that passed its checks, and what of it moves a value."""

    change: NgcCertChangeIn
    item: InventoryItem
    cert: ItemCertification
    population: bool
    price_guide: bool
    images: bool


def _check_moved(
    change: NgcCertChangeIn, item: InventoryItem, cert: ItemCertification
) -> _Checked:
    """What of a change still moves a value; a 409 for one changed since.

    A population, price guide or image addresses already as sent are left
    as they are, so applying a preview twice writes nothing the second
    time. Otherwise the certificate must still hold what the preview
    showed (`was_*`).
    """
    guide = change.price_guide
    guide_moves = guide is not None and (cert.price_guide, cert.price_guide_as_of) != (
        guide.price_guide,
        change.read,
    )
    if (
        guide is not None
        and guide_moves
        and (cert.price_guide, cert.price_guide_as_of)
        != (guide.was_price_guide, guide.was_price_guide_as_of)
    ):
        raise _stale(item, cert, "price guide")
    images = change.images
    images_move = images is not None and (
        cert.image_front_url,
        cert.image_back_url,
    ) != (
        images.front_url,
        images.back_url,
    )
    if (
        images is not None
        and images_move
        and (cert.image_front_url, cert.image_back_url)
        != (images.was_front_url, images.was_back_url)
    ):
        raise _stale(item, cert, "image addresses")
    population = change.population
    held = (cert.pop_at_grade, cert.pop_higher, cert.pop_as_of)
    population_moves = population is not None and held != (
        population.pop_at_grade,
        population.pop_higher,
        change.read,
    )
    if (
        population is not None
        and population_moves
        and held
        != (
            population.was_pop_at_grade,
            population.was_pop_higher,
            population.was_pop_as_of,
        )
    ):
        raise _stale(item, cert, "population")
    return _Checked(change, item, cert, population_moves, guide_moves, images_move)


def _write(one: _Checked) -> None:
    """Write what of one change moves a value onto its certificate."""
    change, cert = one.change, one.cert
    if one.population and change.population is not None:
        record_population(
            cert,
            CertPopulationIn(
                pop_at_grade=change.population.pop_at_grade,
                pop_higher=change.population.pop_higher,
                pop_as_of=change.read,
            ),
        )
    if one.price_guide and change.price_guide is not None:
        record_price_guide(
            cert,
            CertPriceGuideIn(
                price_guide=change.price_guide.price_guide,
                price_guide_as_of=change.read,
            ),
        )
    if one.images and change.images is not None:
        cert.image_front_url = change.images.front_url
        cert.image_back_url = change.images.back_url


def _lock(db: Session, changes: list[NgcCertChangeIn]) -> None:
    """Take the rows of the items the changes name FOR UPDATE, in id order.

    Before any is checked, so nothing moves between the checks and the
    writes; in id order, so two writers taking the same items cannot each
    hold what the other waits for.
    """
    ids = sorted({change.item_id for change in changes})
    if ids:
        db.execute(
            select(InventoryItem.id)
            .where(InventoryItem.id.in_(ids))
            .order_by(InventoryItem.id)
            .with_for_update()
        )


@router.post("/apply")
def apply(payload: NgcCertApplyIn, db: DbSession, _admin: AdminUser) -> NgcCertApplyOut:
    """Write the changes chosen from the preview.

    The items named are locked first (`_lock`), then each change is checked
    again. These stop the whole Apply, and nothing is written:

    * 422: a change with nothing in it; an item that does not hold the NGC
      certificate named, or is deleted; an image address that is not NGC's
      full-size photograph of that side of the certificate.
    * 409: a population, price guide or image addresses that are neither
      what the preview showed (`was_*`) nor already what is sent.

    The population and price guide are dated `read`, the day the page was
    read. A reading already recorded as sent is left alone, so the same
    preview applied twice writes nothing the second time.
    """
    for change in payload.changes:
        _refuse_foreign_images(change)
    _lock(db, payload.changes)
    checked = []
    for change in payload.changes:
        cert, item = _check_change(db, change)
        checked.append(_check_moved(change, item, cert))
    codes: list[str] = []
    with committing(db, "A certificate was changed while saving. Preview again."):
        for one in checked:
            _write(one)
            moved = one.population or one.price_guide or one.images
            if moved and one.item.item_code not in codes:
                codes.append(one.item.item_code)
    return NgcCertApplyOut(
        populations=sum(one.population for one in checked),
        price_guides=sum(one.price_guide for one in checked),
        images=sum(one.images for one in checked),
        items=codes,
    )
