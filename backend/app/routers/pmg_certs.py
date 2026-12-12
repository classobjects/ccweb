# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PMG certs import: fill notes from the cert pages the owner saved.

Manager only. The owner's own browser saves every cert page of a PMG
submission into one file (docs/pmg-submission-results.md, step 3); the
console uploads it here. Nothing is fetched from PMG: the server reads the
uploaded file and nothing else (docs/reference-data.md).

Two steps, so nothing is written unseen:

* **Preview** reads the file (`app.pmg_cert`) and matches each page's cert
  to a certificate a PMG-graded item holds -- `2609646-019` or `2609646019`,
  as it was typed. Each match is shown with its population now and the
  page's, and, for a National Bank Note whose description splits
  (`app.pmg_cert.national_bank`), its bank and town now and the page's.
* **Apply** takes the changes the owner chose, checks each against the
  database again, and writes them all in one transaction, or none. The
  population goes through the population PUT's writer
  (`inventory.record_population`); the bank and town through the item
  edit's own steps (`inventory.edit_note_bank`), so they are in the item's
  history and its blank description is written, as an edit leaves them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import sale_state
from ..deps import AdminUser, DbSession
from ..models import (
    CurrencyDetail,
    GradingService,
    InventoryItem,
    ItemCertification,
    NoteType,
)
from ..pmg_cert import CertPage, cert_key, national_bank, parse_records
from ..schemas import (
    CertPopulationIn,
    PmgCertApplyIn,
    PmgCertApplyOut,
    PmgCertChangeIn,
    PmgCertPreviewOut,
    PmgCertRowOut,
)
from ._tx import committing
from .inventory import edit_note_bank, record_population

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
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _unprocessable(
            "The file is not JSON: choose the pmg-INVOICE-certs.json the console "
            "script saved."
        ) from exc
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
    with none, its item's is. A deleted item holds nothing.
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
            func.coalesce(
                ItemCertification.grading_service_id, InventoryItem.grading_service_id
            )
            == pmg,
        )
        .order_by(InventoryItem.item_code, ItemCertification.id)
    )
    return [(cert, item) for cert, item in rows.tuples()]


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
    cert: ItemCertification,
    item: InventoryItem,
    page: CertPage,
    for_sale: bool,
) -> PmgCertRowOut:
    """One match, as the preview shows it."""
    detail = item.currency_detail
    bank = national_bank(page.title) if _is_national(db, detail) else None
    return PmgCertRowOut(
        item_id=item.id,
        item_code=item.item_code,
        description=item.description or "",
        cert_number=cert.cert_number,
        cert=page.cert,
        grade=page.grade,
        for_sale=for_sale,
        pop_at_grade=cert.pop_at_grade,
        pop_higher=cert.pop_higher,
        pop_as_of=cert.pop_as_of,
        new_pop_at_grade=page.population,
        new_pop_higher=page.higher,
        bank_name=detail.bank_name if detail else None,
        bank_town=detail.bank_town if detail else None,
        new_bank_name=bank[0] if bank else None,
        new_bank_town=bank[1] if bank else None,
    )


@router.post("/preview")
def preview(
    db: DbSession, _admin: AdminUser, file: UploadFile = File(...)
) -> PmgCertPreviewOut:
    """What the saved cert pages would change; nothing is written.

    `file` is the `pmg-INVOICE-certs.json` the console script saved. One
    row per certificate of a PMG-graded item that a page names; the pages
    no such item holds are listed by cert. 422 for a file that is not the
    script's, or holds no cert page.
    """
    pages = _read_pages(file)
    by_key = {cert_key(cert): page for cert, page in pages.items()}
    held = _held(db, by_key)
    selling = sale_state.for_sale(db, [item.id for _cert, item in held])
    rows = [
        _row(db, cert, item, by_key[cert_key(cert.cert_number)], item.id in selling)
        for cert, item in held
    ]
    matched = {cert_key(cert.cert_number) for cert, _item in held}
    unmatched = [cert for cert in pages if cert_key(cert) not in matched]
    return PmgCertPreviewOut(pages=len(pages), rows=rows, unmatched=unmatched)


def _check_change(
    db: Session, change: PmgCertChangeIn
) -> tuple[ItemCertification, InventoryItem]:
    """The certificate and item a change names, checked again; a 422 if refused.

    The item must hold the certificate, be PMG's and not be deleted; a
    bank goes only on a National Bank Note.
    """
    if change.population is None and change.bank is None:
        raise _unprocessable(
            f"Item {change.item_id}: a change must carry a population, a bank, or both."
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
    if change.bank is not None and not _is_national(db, item.currency_detail):
        raise _unprocessable(
            f"{item.item_code} is not a National Bank Note: it has no bank to fill. "
            "Nothing was changed."
        )
    return cert, item


def _refuse_bank_moved(item: InventoryItem, change: PmgCertChangeIn) -> None:
    """409 when the note's bank or town is no longer what the preview showed."""
    bank = change.bank
    detail = item.currency_detail
    if bank is None or detail is None:
        return
    if (detail.bank_name, detail.bank_town) != (bank.was_bank_name, bank.was_bank_town):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{item.item_code}'s bank or town was changed since the preview "
            "was read. Preview the file again. Nothing was changed.",
        )


@router.post("/apply")
def apply(payload: PmgCertApplyIn, db: DbSession, admin: AdminUser) -> PmgCertApplyOut:
    """Write the changes chosen from the preview: all of them, or none.

    Each is checked again: the item holds that PMG certificate, a bank goes
    on a National, and the bank and town are still what the preview showed
    (409). A note for sale has its bank changed only with
    `acknowledge_for_sale` (409, "For sale ..."). The population is written
    with `pop_as_of`, the day the pages were saved.
    """
    checked = [(change, *_check_change(db, change)) for change in payload.changes]
    banked = [item for change, _cert, item in checked if change.bank is not None]
    for change, _cert, item in checked:
        _refuse_bank_moved(item, change)
    sale_state.guard(db, banked, acknowledged=payload.acknowledge_for_sale)

    codes: list[str] = []
    with committing(db, "A note was changed while saving. Preview the file again."):
        for change, cert, item in checked:
            if change.population is not None:
                record_population(
                    cert,
                    CertPopulationIn(
                        pop_at_grade=change.population.pop_at_grade,
                        pop_higher=change.population.pop_higher,
                        pop_as_of=payload.pop_as_of,
                    ),
                )
            if change.bank is not None:
                edit_note_bank(
                    db, item, change.bank.bank_name, change.bank.bank_town, admin.id
                )
            if item.item_code not in codes:
                codes.append(item.item_code)
    return PmgCertApplyOut(
        populations=sum(change.population is not None for change in payload.changes),
        banks=len(banked),
        items=codes,
    )
