# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PMG certs import: fill notes from the cert pages the owner saved.

Manager only. The owner's own browser saves every cert page of a PMG
submission into one file (docs/pmg-submission-results.md, step 3); the
console uploads it here. Nothing is fetched from PMG: the server reads the
uploaded file and nothing else (docs/reference-data.md).

Two steps, so nothing is written unseen:

* **Preview** reads the file (`app.pmg_cert`) and matches each page to a
  note, by one of two rules, in order:

  1. **Cert:** a certificate a PMG-graded item holds -- `2609646-019` or
     `2609646019`, as it was typed.
  2. **Serial:** when no item holds the certificate, the one note whose
     serial is the page's, spaces and case ignored (`app.pmg_cert.
     serial_key`; the Treasury serial of a National's two). Exact only:
     never a near serial, and two notes with it is no match. A note graded
     by another service, or already holding a certificate, is not matched
     either, nor is a note that two pages' serials name. Such a note is
     offered PMG's certificate, PMG as its grading service when it has
     none, and, when it has no grade, the note grade PMG's maps to.

  Each match shows its population now and the page's; the addresses of the
  certificate's full-size front and back images now and the page's (on
  PMG's image host only, `app.pmg_cert.IMAGE_HOST`); and, for a National
  Bank Note whose description splits (`app.pmg_cert.national_bank`), its
  bank and town now and the page's. Every page matched by neither is listed
  with the reason.
* **Apply** locks the items named, checks each change against the database
  again, and writes them in one transaction. A malformed change is a 422
  and a bank or image address changed since the preview a 409, and either
  writes nothing (`apply` lists them). A note matched by serial that has
  moved since -- deleted, its serial, its grading service, its grade -- is
  left alone and listed with the reason, and the rest are written. The
  population goes through the population PUT's writer
  (`inventory.record_population`) and the image addresses straight onto the
  certificate, neither an item field; everything else through the item
  edit's own steps (`inventory.edit_for_import`), so it is in the item's
  history and its blank description is written, as an edit leaves them.

The image addresses are only stored, for the item editor to link: nothing
here or anywhere in the server fetches them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import sale_state
from ..deps import AdminUser, DbSession
from ..models import (
    AppliesTo,
    CurrencyDetail,
    Grade,
    GradeDesignation,
    GradingService,
    InventoryItem,
    ItemCertification,
    NoteType,
)
from ..pmg_cert import (
    CertPage,
    NoteSide,
    cert_key,
    image_cert,
    national_bank,
    parse_records,
    pmg_grade,
    serial_key,
    wanted_serial,
)
from ..schemas import (
    CertPopulationIn,
    PmgCertApplyIn,
    PmgCertApplyOut,
    PmgCertChangeIn,
    PmgCertMissOut,
    PmgCertPreviewOut,
    PmgCertRefusedOut,
    PmgCertRowOut,
    PmgRecordCertIn,
)
from ._tx import committing
from .inventory import edit_for_import, record_population

router = APIRouter(prefix="/pmg-certs", tags=["inventory"])

#: The largest file the preview reads. A page saves as about 3.5 KB (50
#: notes made 172 KB), so 8 MiB is some two thousand notes: past any one
#: submission, and short of a file that is not the console script's.
MAX_FILE_BYTES = 8 * 1024 * 1024

#: The grading service whose cert pages these are.
_PMG = "PMG"

#: The note type whose bank a description can name.
_NATIONAL = "national_bank_note"


def _unprocessable(detail: str) -> HTTPException:
    """A 422 with this message."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
    )


def _storable(records: object) -> bool:
    """Whether every string in the parsed file can be stored and sent back.

    JSON can spell a NUL (the escape u0000), which PostgreSQL text refuses,
    and a lone surrogate (u+D800 on its own), which no UTF-8 response can
    carry. Walked
    with a list, not by recursion: the parser already bounded the depth,
    and this adds no frames of its own.
    """
    pending = [records]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str):
            if "\x00" in value:
                return False
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return False
    return True


def _read_pages(file: UploadFile) -> dict[str, CertPage]:
    """The uploaded file's cert pages, by cert; a 422 for anything else.

    One byte past the cap is enough to know the file is over it: the rest
    is never read into memory.
    """
    raw = file.file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise _unprocessable(
            f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB: "
            "it is not a saved pmg-INVOICE-certs.json."
        )
    try:
        records = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise _unprocessable(
            "The file is not JSON: choose the pmg-INVOICE-certs.json the console "
            "script saved."
        ) from exc
    if not _storable(records):
        raise _unprocessable(
            "The file holds a character no cert page has (a NUL, or half of a "
            "pair of UTF-16 code units): choose the pmg-INVOICE-certs.json the "
            "console script saved."
        )
    try:
        pages = parse_records(records)
    except ValueError as exc:
        raise _unprocessable(
            "The file is not the console script's list of pages: choose the "
            "pmg-INVOICE-certs.json it saved."
        ) from exc
    if not pages:
        raise _unprocessable(
            "The file holds no PMG cert page: every page in it was refused or "
            "empty. Save the pages again (docs/pmg-submission-results.md, step 3)."
        )
    return pages


def _pmg_id(db: Session) -> int | None:
    """The id of PMG among the grading services; None where it is not seeded."""
    return db.scalar(select(GradingService.id).where(GradingService.code == _PMG))


def _held(
    db: Session, keys: Iterable[str]
) -> list[tuple[ItemCertification, InventoryItem]]:
    """The certificates PMG-graded items hold among `keys` (`cert_key` form).

    A certificate is PMG's when its own grading service is, or, recorded
    with none, its item's is. A deleted item, or a lot broken into its
    pieces, holds nothing.
    """
    wanted = list(keys)
    pmg = _pmg_id(db)
    if not wanted or pmg is None:
        return []
    stored_key = func.replace(
        func.replace(ItemCertification.cert_number, "-", ""), " ", ""
    )
    rows = db.execute(
        select(ItemCertification, InventoryItem)
        .join(InventoryItem, InventoryItem.id == ItemCertification.inventory_item_id)
        .where(
            stored_key.in_(wanted),
            InventoryItem.deleted_at.is_(None),
            InventoryItem.split_at.is_(None),
            func.coalesce(
                ItemCertification.grading_service_id, InventoryItem.grading_service_id
            )
            == pmg,
        )
        .order_by(InventoryItem.item_code, ItemCertification.id)
    )
    return [(cert, item) for cert, item in rows.tuples()]


def _with_serial(db: Session, serial: str) -> list[InventoryItem]:
    """The notes whose serial is `serial`, spaces and case ignored.

    Not a deleted one, nor a lot broken into its pieces.
    """
    stored = func.upper(
        func.regexp_replace(CurrencyDetail.serial_number, r"\s+", "", "g")
    )
    return list(
        db.scalars(
            select(InventoryItem)
            .join(CurrencyDetail, CurrencyDetail.inventory_item_id == InventoryItem.id)
            .where(
                stored == serial_key(serial),
                InventoryItem.deleted_at.is_(None),
                InventoryItem.split_at.is_(None),
            )
            .order_by(InventoryItem.item_code)
        )
    )


def _cert_numbers(db: Session, item_id: int) -> list[str]:
    """The item's certificates, any service's, in the order recorded."""
    return list(
        db.scalars(
            select(ItemCertification.cert_number)
            .where(ItemCertification.inventory_item_id == item_id)
            .order_by(ItemCertification.id)
        )
    )


def _service_code(db: Session, service_id: int | None) -> str | None:
    """A grading service's code, from its id."""
    if service_id is None:
        return None
    return db.scalar(select(GradingService.code).where(GradingService.id == service_id))


def _serial_match(
    db: Session, page: CertPage, pmg: int | None
) -> tuple[InventoryItem | None, str]:
    """The one note a page's serial names, or None and why not.

    `pmg` is PMG's id: a note graded by another service is not taken for
    the one PMG graded, and a note already holding a certificate is not
    given a second.
    """
    wanted = wanted_serial(page.serial)
    if not wanted:
        return None, (
            "No note holds this certificate, and the page gives no serial "
            f"({page.serial or 'none'}) to match one by."
        )
    found = _with_serial(db, wanted)
    if not found:
        return None, (f"No note has serial {wanted}, and none holds this certificate.")
    if len(found) > 1:
        codes = ", ".join(item.item_code for item in found)
        return None, (
            f"{len(found)} notes have serial {wanted}: {codes}. Record the "
            "certificate on the right one."
        )
    item = found[0]
    if item.grading_service_id not in (None, pmg):
        service = _service_code(db, item.grading_service_id)
        return None, f"{item.item_code} has serial {wanted} but is graded by {service}."
    held = _cert_numbers(db, item.id)
    if held:
        return None, (
            f"{item.item_code} has serial {wanted} but already holds certificate "
            f"{', '.join(held)}."
        )
    return item, ""


@dataclass(frozen=True)
class _GradeOffer:
    """A note grade PMG's maps to: its code, label and paper quality."""

    code: str
    label: str
    designation: str | None


def _note_grade(db: Session, code: str) -> Grade | None:
    """The note grade with this code (`N30`), or None for any other code."""
    if not code.startswith("N"):
        return None
    return db.scalar(select(Grade).where(Grade.code == code))


def _paper_quality(db: Session, code: str) -> bool:
    """Whether `code` is a note's grade designation (EPQ, PPQ)."""
    return (
        db.scalar(
            select(GradeDesignation.id).where(
                GradeDesignation.code == code,
                GradeDesignation.applies_to == AppliesTo.currency,
            )
        )
        is not None
    )


def _grade_offer(
    db: Session, item: InventoryItem, page: CertPage
) -> _GradeOffer | None:
    """The grade to offer a note that has none: PMG's, mapped to one note grade.

    None when the note has a grade, when PMG's is not a plain number with
    an optional paper quality (`app.pmg_cert.pmg_grade`), or when the number
    is no note grade or the quality no note designation.
    """
    if item.grade_id is not None:
        return None
    parsed = pmg_grade(page.grade)
    if parsed is None:
        return None
    number, quality = parsed
    grade = _note_grade(db, f"N{number}")
    if grade is None or (quality is not None and not _paper_quality(db, quality)):
        return None
    return _GradeOffer(code=grade.code, label=grade.label, designation=quality)


def _is_national(db: Session, detail: CurrencyDetail | None) -> bool:
    """Whether the note's type is a National Bank Note."""
    if detail is None or detail.note_type_id is None:
        return False
    return (
        db.scalar(select(NoteType.code).where(NoteType.id == detail.note_type_id))
        == _NATIONAL
    )


def _row(
    db: Session,
    item: InventoryItem,
    page: CertPage,
    cert: ItemCertification | None,
    for_sale: bool,
) -> PmgCertRowOut:
    """One match, as the preview shows it; `cert` None for a serial match."""
    detail = item.currency_detail
    bank = national_bank(page.title) if _is_national(db, detail) else None
    grade = _grade_offer(db, item, page) if cert is None else None
    return PmgCertRowOut(
        item_id=item.id,
        item_code=item.item_code,
        description=item.description or "",
        matched_by="cert" if cert is not None else "serial",
        serial=wanted_serial(page.serial),
        grading_service=_service_code(db, item.grading_service_id),
        cert_number=cert.cert_number if cert is not None else page.cert,
        cert=page.cert,
        grade=page.grade,
        for_sale=for_sale,
        pop_at_grade=cert.pop_at_grade if cert is not None else None,
        pop_higher=cert.pop_higher if cert is not None else None,
        pop_as_of=cert.pop_as_of if cert is not None else None,
        new_pop_at_grade=page.population,
        new_pop_higher=page.higher,
        bank_name=detail.bank_name if detail else None,
        bank_town=detail.bank_town if detail else None,
        new_bank_name=bank[0] if bank else None,
        new_bank_town=bank[1] if bank else None,
        new_grade=grade.code if grade else None,
        new_grade_label=grade.label if grade else None,
        new_grade_designation=grade.designation if grade else None,
        image_front_url=cert.image_front_url if cert is not None else None,
        image_back_url=cert.image_back_url if cert is not None else None,
        new_image_front_url=page.image_url("obverse") or None,
        new_image_back_url=page.image_url("reverse") or None,
    )


def _twice(item: InventoryItem, certs_of: dict[int, list[str]]) -> str:
    """Why pages whose serial names one note match it with none of them."""
    certs = certs_of[item.id]
    return (
        f"{len(certs)} pages have {item.item_code}'s serial: certificates "
        f"{', '.join(certs)}. A note holds one; record the right one in its editor."
    )


@router.post("/preview")
def preview(
    db: DbSession, _admin: AdminUser, file: UploadFile = File(...)
) -> PmgCertPreviewOut:
    """What the saved cert pages would change; nothing is written.

    `file` is the `pmg-INVOICE-certs.json` the console script saved. One
    row per certificate of a PMG-graded item that a page names, then per
    note a page's serial names when no item holds its certificate; every
    page matched by neither is listed with the reason. 422 for a file that
    is not the script's, or holds no cert page.
    """
    pages = _read_pages(file)
    by_key = {cert_key(cert): page for cert, page in pages.items()}
    held = _held(db, by_key)
    matched = {cert_key(cert.cert_number) for cert, _item in held}
    pmg = _pmg_id(db)
    tried = {
        cert: _serial_match(db, page, pmg)
        for cert, page in pages.items()
        if cert_key(cert) not in matched
    }
    certs_of: dict[int, list[str]] = {}
    for cert, (item, _reason) in tried.items():
        if item is not None:
            certs_of.setdefault(item.id, []).append(cert)
    by_serial: list[tuple[InventoryItem, CertPage]] = []
    unmatched: list[PmgCertMissOut] = []
    for cert, (item, reason) in tried.items():
        if item is not None and len(certs_of[item.id]) > 1:
            unmatched.append(PmgCertMissOut(cert=cert, reason=_twice(item, certs_of)))
        elif item is None:
            unmatched.append(PmgCertMissOut(cert=cert, reason=reason))
        else:
            by_serial.append((item, pages[cert]))
    items = [item for _cert, item in held] + [item for item, _page in by_serial]
    selling = sale_state.for_sale(db, [item.id for item in items])
    rows = [
        _row(db, item, by_key[cert_key(cert.cert_number)], cert, item.id in selling)
        for cert, item in held
    ] + [_row(db, item, page, None, item.id in selling) for item, page in by_serial]
    return PmgCertPreviewOut(pages=len(pages), rows=rows, unmatched=unmatched)


def _refuse_bank_on_other_notes(
    db: Session, item: InventoryItem, change: PmgCertChangeIn
) -> None:
    """422 for a bank sent for a note that is not a National Bank Note."""
    if change.bank is not None and not _is_national(db, item.currency_detail):
        raise _unprocessable(
            f"{item.item_code} is not a National Bank Note: it has no bank to fill. "
            "Nothing was changed."
        )


def _check_change(
    db: Session, change: PmgCertChangeIn
) -> tuple[ItemCertification, InventoryItem]:
    """The certificate and item a change names, checked again; a 422 if refused.

    The item must hold the certificate, be PMG's and not be deleted; a
    bank goes only on a National Bank Note.
    """
    if change.population is None and change.bank is None and change.images is None:
        raise _unprocessable(
            f"Item {change.item_id}: a change must carry a population, a bank or "
            "image addresses."
        )
    found = [
        (cert, item)
        for cert, item in _held(db, [cert_key(change.cert_number)])
        if item.id == change.item_id and cert.cert_number == change.cert_number
    ]
    if not found:
        raise _unprocessable(
            f"Item {change.item_id} holds no PMG certificate {change.cert_number}. "
            "Nothing was changed."
        )
    cert, item = found[0]
    _refuse_bank_on_other_notes(db, item, change)
    return cert, item


def _recorded_elsewhere(db: Session, cert: str) -> str | None:
    """The item that holds this PMG certificate now, by code, if any does."""
    for _held_cert, item in _held(db, [cert_key(cert)]):
        return item.item_code
    return None


def _record_refusal(
    db: Session, item: InventoryItem, change: PmgCertChangeIn, record: PmgRecordCertIn
) -> str | None:
    """Why a note matched by serial is no longer to be changed; None if it is.

    The preview's match is made again: the note must still be the only one
    with the serial, graded by PMG or by no one, and hold no certificate,
    and no other note may hold this one now. A grade chosen needs the note
    still ungraded, and must be a note grade and paper quality.
    """
    again, reason = _serial_match(db, _page_for(change, record), _pmg_id(db))
    if again is None or again.id != item.id:
        return reason or f"Serial {record.serial} is no longer {item.item_code}'s."
    elsewhere = _recorded_elsewhere(db, change.cert_number)
    if elsewhere is not None:
        return f"{elsewhere} holds certificate {change.cert_number} now."
    if record.grade is not None:
        if item.grade_id is not None:
            return f"{item.item_code} was given a grade since the preview."
        if _note_grade(db, record.grade) is None:
            return f"{record.grade} is not a note grade."
    if record.grade_designation is not None and not _paper_quality(
        db, record.grade_designation
    ):
        return f"{record.grade_designation} is not a note's paper quality."
    return None


def _page_for(change: PmgCertChangeIn, record: PmgRecordCertIn) -> CertPage:
    """The little of a cert page the serial match reads, from a change."""
    return CertPage(
        cert=change.cert_number,
        status=None,
        title="",
        grade="",
        pedigree="",
        population=None,
        higher=None,
        image_folder="",
        serial=record.serial,
    )


def _check_record(
    db: Session, change: PmgCertChangeIn, record: PmgRecordCertIn
) -> tuple[InventoryItem, str | None]:
    """A serial match's note, and why it is refused now (None if it is not).

    An id that is no item, an item that is not a note, a paper quality sent
    without its grade, or a bank for a note that cannot hold one is a 422,
    as any malformed change is. A note deleted since the preview is refused
    as one that moved.
    """
    item = db.get(InventoryItem, change.item_id)
    if item is None or item.currency_detail is None:
        raise _unprocessable(
            f"Item {change.item_id} is not a note in the collection. "
            "Nothing was changed."
        )
    if record.grade_designation is not None and record.grade is None:
        raise _unprocessable(
            f"{item.item_code}: paper quality {record.grade_designation} was sent "
            "without the grade it qualifies. Nothing was changed."
        )
    _refuse_bank_on_other_notes(db, item, change)
    if item.deleted_at is not None:
        return item, f"{item.item_code} was deleted since the preview."
    return item, _record_refusal(db, item, change, record)


def _refuse_bank_moved(item: InventoryItem, change: PmgCertChangeIn) -> None:
    """409 when the note's bank or town is no longer what the preview showed."""
    bank = change.bank
    detail = item.currency_detail
    if bank is None or detail is None:
        return
    if (detail.bank_name, detail.bank_town) != (
        bank.was_bank_name,
        bank.was_bank_town,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{item.item_code}'s bank or town was changed since the preview "
            "was read. Preview the file again. Nothing was changed.",
        )


def _refuse_foreign_images(change: PmgCertChangeIn) -> None:
    """422 for an image address that is not PMG's own image of this certificate.

    Each must be the full-size image of its side on PMG's image host, of
    the certificate the change names (`app.pmg_cert.image_cert`): an
    address anywhere else is never stored.
    """
    images = change.images
    if images is None:
        return
    wanted = cert_key(change.cert_number)
    sides: tuple[tuple[str, NoteSide], ...] = (
        (images.front_url, "obverse"),
        (images.back_url, "reverse"),
    )
    for url, side in sides:
        named = image_cert(url, side)
        if named is None or cert_key(named) != wanted:
            raise _unprocessable(
                f"Item {change.item_id}: {url} is not PMG's full-size image of "
                f"certificate {change.cert_number}. Nothing was changed."
            )


@dataclass(frozen=True)
class _Checked:
    """A change that passed its checks: the note, and its certificate if held."""

    change: PmgCertChangeIn
    item: InventoryItem
    cert: ItemCertification | None


def _refuse_images_moved(checked: _Checked) -> None:
    """409 when the certificate's image addresses are not what the preview showed.

    A certificate a note matched by serial is to be given holds none yet,
    so there is nothing to compare.
    """
    images, cert = checked.change.images, checked.cert
    if images is None or cert is None:
        return
    if (cert.image_front_url, cert.image_back_url) != (
        images.was_front_url,
        images.was_back_url,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{checked.item.item_code}'s image addresses for certificate "
            f"{cert.cert_number} were changed since the preview was read. Preview "
            "the file again. Nothing was changed.",
        )


def _edit_data(item: InventoryItem, change: PmgCertChangeIn) -> dict[str, object]:
    """The fields a change sets through the item edit's steps."""
    data: dict[str, object] = {}
    record = change.record_cert
    if record is not None:
        if item.grading_service_id is None:
            data["grading_service"] = _PMG
        if record.grade is not None:
            data["grade"] = record.grade
        if record.grade_designation is not None:
            data["grade_designation"] = record.grade_designation
    if change.bank is not None:
        data["bank_name"] = change.bank.bank_name
        data["bank_town"] = change.bank.bank_town
    return data


def _write(db: Session, checked: _Checked, pop_as_of: date, user_id: int) -> None:
    """Write one change: its certificate and edit first, then its population and images.

    The image addresses go straight onto the certificate: like the
    population, they are not a field the item editor saves, so the item's
    version and history do not move for them.
    """
    change, item = checked.change, checked.item
    data = _edit_data(item, change)
    certs = None
    if change.record_cert is not None:
        certs = [*_cert_numbers(db, item.id), change.cert_number]
    if data or certs is not None:
        edit_for_import(db, item, data, user_id, certs=certs)
    if change.population is None and change.images is None:
        return
    cert = (
        checked.cert
        or db.scalars(
            select(ItemCertification).where(
                ItemCertification.inventory_item_id == item.id,
                ItemCertification.cert_number == change.cert_number,
            )
        ).one()
    )
    if change.population is not None:
        record_population(
            cert,
            CertPopulationIn(
                pop_at_grade=change.population.pop_at_grade,
                pop_higher=change.population.pop_higher,
                pop_as_of=pop_as_of,
            ),
        )
    if change.images is not None:
        cert.image_front_url = change.images.front_url
        cert.image_back_url = change.images.back_url


def _refuse_two_certs_for_one_note(db: Session, changes: list[PmgCertChangeIn]) -> None:
    """422 when two changes would each record a certificate on one note."""
    seen: dict[int, str] = {}
    for change in changes:
        if change.record_cert is None:
            continue
        if change.item_id in seen:
            item = db.get(InventoryItem, change.item_id)
            name = item.item_code if item is not None else f"Item {change.item_id}"
            raise _unprocessable(
                f"{name} was sent two certificates to record, "
                f"{seen[change.item_id]} and {change.cert_number}; a note holds "
                "one. Nothing was changed."
            )
        seen[change.item_id] = change.cert_number


def _lock(db: Session, changes: list[PmgCertChangeIn]) -> None:
    """Take the rows of the items the changes name FOR UPDATE, in id order.

    Before any is checked, so nothing an edit could move -- a serial, a
    grade, a bank -- changes between the checks and the writes; in id order,
    so two writers taking the same items cannot each hold what the other
    waits for. Only the ids are selected: the items are read after, under
    the lock.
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
def apply(payload: PmgCertApplyIn, db: DbSession, admin: AdminUser) -> PmgCertApplyOut:
    """Write the changes chosen from the preview.

    The items named are locked first (`_lock`), then each change is checked
    again: the item holds that PMG certificate, or, for a note matched by
    serial (`record_cert`), the serial still names it alone; a bank goes on
    a National, and the bank and town are still what the preview showed.

    These stop the whole Apply, and nothing is written:

    * 422: two certificates to record on one note; an item that does not
      hold the certificate named, is not PMG's, or is deleted (a change with
      no `record_cert`); an id that is no note; a change with nothing in it;
      a bank for a note that is not a National; a paper quality without its
      grade; an image address that is not PMG's full-size image of the
      certificate named, on its image host.
    * 409: a bank or town, or a certificate's image addresses, changed since
      the preview; a note for sale changed without `acknowledge_for_sale`
      ("For sale ...").

    Image addresses a certificate already holds are replaced only by a
    change that says what it held (`was_*`), as the preview offers when the
    page's differ; the console sends that only when the owner ticks it.

    A note matched by serial that moved since the preview -- deleted, its
    serial no longer its alone, graded elsewhere, given a certificate or a
    grade, or its certificate now on another note -- is left alone and
    listed in `refused`; the rest are written, together. The population is
    written with `pop_as_of`, the day the pages were saved; for a note
    matched by serial, to the certificate recorded.
    """
    _refuse_two_certs_for_one_note(db, payload.changes)
    for change in payload.changes:
        _refuse_foreign_images(change)
    _lock(db, payload.changes)
    checked: list[_Checked] = []
    refused: list[PmgCertRefusedOut] = []
    for change in payload.changes:
        if change.record_cert is None:
            cert, item = _check_change(db, change)
            checked.append(_Checked(change, item, cert))
            continue
        item, reason = _check_record(db, change, change.record_cert)
        if reason is None:
            checked.append(_Checked(change, item, None))
        else:
            refused.append(
                PmgCertRefusedOut(
                    item_code=item.item_code, cert=change.cert_number, reason=reason
                )
            )
    for one in checked:
        _refuse_bank_moved(one.item, one.change)
        _refuse_images_moved(one)
    edited = [
        one.item
        for one in checked
        if one.change.bank is not None or one.change.record_cert is not None
    ]
    sale_state.guard(db, edited, acknowledged=payload.acknowledge_for_sale)

    codes: list[str] = []
    for one in checked:
        if one.item.item_code not in codes:
            codes.append(one.item.item_code)
    with committing(db, "A note was changed while saving. Preview the file again."):
        for one in checked:
            _write(db, one, payload.pop_as_of, admin.id)
    changes = [one.change for one in checked]
    return PmgCertApplyOut(
        populations=sum(change.population is not None for change in changes),
        banks=sum(change.bank is not None for change in changes),
        images=sum(change.images is not None for change in changes),
        certs=sum(change.record_cert is not None for change in changes),
        grades=sum(
            change.record_cert is not None and change.record_cert.grade is not None
            for change in changes
        ),
        items=codes,
        refused=refused,
    )
