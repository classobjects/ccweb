# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Currency sets: notes grouped as a matched serial set, a consecutive run...

Admin only. A set only groups (docs/specs/currency-set-design.md): every note
in it stays a held `currency` item with its own cost, label and note facts, so
nothing here touches what anything counts. The one write that touches money is
sharing a price, and it moves cost between notes of one purchase without
changing their combined cost or shipping, to the cent.

Joining and leaving are logged in each note's change log as `item_set`, and a
shared price as ordinary `item_cost` and `shipping_cost` edits.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import field_changes, item_kinds
from ..allocation import allocate
from ..deps import AdminUser, DbSession
from ..models import CurrencyDetail, FedDistrict, InventoryItem, ItemSet, SetForm
from ..references import code_of
from ..schemas import (
    ItemSetIn,
    ItemSetJoinIn,
    ItemSetMemberOut,
    ItemSetMembersIn,
    ItemSetOut,
    ItemSetPricesIn,
    ItemSetUpdate,
)
from ._resolve import found_or_404
from ._tx import committing

router = APIRouter(tags=["inventory"])

_STALE = "A note in this set was changed by someone else. Reload and try again."
_CURRENCY = "currency"
#: The change-log field a note's set is recorded under.
_LOG_FIELD = "item_set"


def _refuse(
    detail: str, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT
) -> HTTPException:
    """A refusal in the caller's words."""
    return HTTPException(status_code=code, detail=detail)


def _form(db: Session, code: str) -> SetForm:
    """The currency set form `code` names; a coin form or unknown code is a 422."""
    form = db.scalar(select(SetForm).where(SetForm.code == code))
    if form is None or form.for_kind != _CURRENCY:
        allowed = db.scalars(
            select(SetForm.code)
            .where(SetForm.for_kind == _CURRENCY, SetForm.is_active)
            .order_by(SetForm.sort_order)
        ).all()
        raise _refuse(
            f"Not a currency set form: {code!r}. Use one of: {', '.join(allowed)}."
        )
    return form


def _get_set(db: Session, set_id: int) -> ItemSet:
    return found_or_404(db.get(ItemSet, set_id), "No such set")


def _ids(db: Session, item_ids: list[int], item_codes: list[str]) -> list[int]:
    """`item_ids`, then those `item_codes` name (any case); unknown is a 422."""
    ids = list(item_ids)
    for typed in item_codes:
        code = typed.strip()
        item_id = db.scalar(
            select(InventoryItem.id).where(
                func.upper(InventoryItem.item_code) == code.upper()
            )
        )
        if item_id is None:
            raise _refuse(f"No item has the code {code!r}.")
        ids.append(item_id)
    return ids


def _notes(
    db: Session, item_ids: list[int], joining: ItemSet | None
) -> list[InventoryItem]:
    """The live notes `item_ids` name, each free to join `joining` (or a new set).

    Refused, naming the item: an id no item wears, a deleted or split item,
    anything not a note, and a note already in another set.
    """
    if len(set(item_ids)) != len(item_ids):
        raise _refuse("A note is named more than once.")
    currency = item_kinds.currency_kind_id(db)
    found = {
        i.id: i
        for i in db.scalars(select(InventoryItem).where(InventoryItem.id.in_(item_ids)))
    }
    notes = []
    for item_id in item_ids:
        item = found.get(item_id)
        if item is None:
            raise _refuse(f"Unknown item_id: {item_id}")
        if item.deleted_at is not None or item.split_at is not None:
            raise _refuse(
                f"{item.item_code} is no longer held, so it cannot be in a set."
            )
        if item.item_kind_id != currency:
            raise _refuse(
                f"{item.item_code} is not a note: a currency set holds only notes."
            )
        if item.item_set_id is not None and (
            joining is None or item.item_set_id != joining.id
        ):
            raise _refuse(
                f"{item.item_code} is already in another set. "
                "Take it out of that set first.",
                status.HTTP_409_CONFLICT,
            )
        notes.append(item)
    return notes


def _log_set(db: Session, item: InventoryItem, new: int | None, user_id: int) -> None:
    """Record a note joining or leaving a set in its change log."""
    old = item.item_set_id
    field_changes.record(
        db,
        item.id,
        {_LOG_FIELD: None if old is None else str(old)},
        {_LOG_FIELD: None if new is None else str(new)},
        [_LOG_FIELD],
        user_id=user_id,
        text_fields=(_LOG_FIELD,),
    )
    item.item_set_id = new


def _member(db: Session, item: InventoryItem) -> ItemSetMemberOut:
    detail = db.get(CurrencyDetail, item.id)
    order = item.purchase_order
    return ItemSetMemberOut(
        id=item.id,
        item_code=item.item_code,
        serial_number=detail.serial_number if detail else None,
        fed_district=code_of(db, FedDistrict, detail.fed_district_id)
        if detail
        else None,
        printing_facility=detail.printing_facility if detail else None,
        purchase_order_id=item.purchase_order_id,
        order_number=order.order_number if order else None,
        item_cost=item.item_cost,
        shipping_cost=item.shipping_cost,
    )


def _out(db: Session, item_set: ItemSet) -> ItemSetOut:
    members = db.scalars(
        select(InventoryItem)
        .where(
            InventoryItem.item_set_id == item_set.id, InventoryItem.deleted_at.is_(None)
        )
        .order_by(InventoryItem.item_code)
    ).all()
    return ItemSetOut(
        id=item_set.id,
        set_form=item_set.set_form.code,
        set_form_label=item_set.set_form.label,
        name=item_set.name,
        notes=item_set.notes,
        members=[_member(db, m) for m in members],
    )


@router.get("/inventory/{item_id}/item-set")
def get_item_set_of(
    item_id: int, db: DbSession, _admin: AdminUser
) -> ItemSetOut | None:
    """The set a note is in, with every note in it; null when it is in none."""
    item = found_or_404(db.get(InventoryItem, item_id), "No such item")
    if item.item_set_id is None:
        return None
    return _out(db, _get_set(db, item.item_set_id))


@router.post("/inventory/{item_id}/item-set/join")
def join_item_set(
    item_id: int, payload: ItemSetJoinIn, db: DbSession, admin: AdminUser
) -> ItemSetOut:
    """Put a note in the set that the note with `item_code` is in."""
    (other_id,) = _ids(db, [], [payload.item_code])
    other = found_or_404(db.get(InventoryItem, other_id), "No such item")
    if other.item_set_id is None:
        raise _refuse(f"{other.item_code} is in no set. Start a set with it instead.")
    item_set = _get_set(db, other.item_set_id)
    (note,) = _notes(db, [item_id], item_set)
    with committing(db, _STALE):
        if note.item_set_id != item_set.id:
            _log_set(db, note, item_set.id, admin.id)
    db.refresh(item_set)
    return _out(db, item_set)


@router.get("/item-sets/{set_id}")
def get_item_set(set_id: int, db: DbSession, _admin: AdminUser) -> ItemSetOut:
    """One set, with every note in it."""
    return _out(db, _get_set(db, set_id))


@router.post("/item-sets", status_code=status.HTTP_201_CREATED)
def create_item_set(payload: ItemSetIn, db: DbSession, admin: AdminUser) -> ItemSetOut:
    """Group two or more notes as a currency set."""
    form = _form(db, payload.set_form)
    notes = _notes(db, _ids(db, payload.item_ids, payload.item_codes), None)
    with committing(db, _STALE):
        item_set = ItemSet(
            set_form_id=form.id, name=payload.name or None, notes=payload.notes or None
        )
        db.add(item_set)
        db.flush()
        for note in notes:
            _log_set(db, note, item_set.id, admin.id)
    db.refresh(item_set)
    return _out(db, item_set)


@router.patch("/item-sets/{set_id}")
def update_item_set(
    set_id: int, payload: ItemSetUpdate, db: DbSession, _admin: AdminUser
) -> ItemSetOut:
    """Change a set's form, name or notes."""
    item_set = _get_set(db, set_id)
    with committing(db, _STALE):
        if payload.set_form is not None:
            item_set.set_form_id = _form(db, payload.set_form).id
        fields = payload.model_fields_set
        if "name" in fields:
            item_set.name = payload.name or None
        if "notes" in fields:
            item_set.notes = payload.notes or None
    db.refresh(item_set)
    return _out(db, item_set)


@router.post("/item-sets/{set_id}/members")
def add_item_set_members(
    set_id: int, payload: ItemSetMembersIn, db: DbSession, admin: AdminUser
) -> ItemSetOut:
    """Put more notes in a set. A note already in it is left as it is."""
    item_set = _get_set(db, set_id)
    notes = _notes(db, _ids(db, payload.item_ids, payload.item_codes), item_set)
    with committing(db, _STALE):
        for note in notes:
            if note.item_set_id != item_set.id:
                _log_set(db, note, item_set.id, admin.id)
    db.refresh(item_set)
    return _out(db, item_set)


@router.delete("/item-sets/{set_id}/members/{item_id}")
def remove_item_set_member(
    set_id: int, item_id: int, db: DbSession, admin: AdminUser
) -> ItemSetOut | None:
    """Take a note out of a set; a set left with no notes is deleted (null)."""
    item_set = _get_set(db, set_id)
    item = found_or_404(db.get(InventoryItem, item_id), "No such item")
    if item.item_set_id != item_set.id:
        raise _refuse(
            f"{item.item_code} is not in this set.", status.HTTP_404_NOT_FOUND
        )
    with committing(db, _STALE):
        _log_set(db, item, None, admin.id)
        db.flush()
        left = db.scalar(
            select(InventoryItem.id)
            .where(InventoryItem.item_set_id == item_set.id)
            .limit(1)
        )
        if left is None:
            db.delete(item_set)
    if left is None:
        return None
    db.refresh(item_set)
    return _out(db, item_set)


@router.delete("/item-sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item_set(set_id: int, db: DbSession, admin: AdminUser) -> Response:
    """Take every note out of a set and delete it; the notes are untouched."""
    item_set = _get_set(db, set_id)
    with committing(db, _STALE):
        for note in db.scalars(
            select(InventoryItem).where(InventoryItem.item_set_id == item_set.id)
        ):
            _log_set(db, note, None, admin.id)
        db.flush()
        db.delete(item_set)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/item-sets/{set_id}/prices")
def share_item_set_price(
    set_id: int, payload: ItemSetPricesIn, db: DbSession, admin: AdminUser
) -> ItemSetOut:
    """Share a price across notes of the set that are on one purchase.

    Their combined item cost and shipping stay exactly what they were, so no
    purchase's total moves: `equal` divides the item cost evenly, `prices`
    gives each note its own, and shipping follows in proportion
    (`app.allocation.allocate`, which reconciles to the cent).
    """
    item_set = _get_set(db, set_id)
    ids = payload.item_ids
    if len(set(ids)) != len(ids):
        raise _refuse("A note is named more than once.")
    notes = {
        i.id: i
        for i in db.scalars(select(InventoryItem).where(InventoryItem.id.in_(ids)))
    }
    ordered = []
    for item_id in ids:
        note = notes.get(item_id)
        if (
            note is None
            or note.item_set_id != item_set.id
            or note.deleted_at is not None
        ):
            raise _refuse(f"Item {item_id} is not a note in this set.")
        ordered.append(note)
    purchases = {n.purchase_order_id for n in ordered}
    if len(purchases) != 1 or None in purchases:
        raise _refuse(
            "A price is shared only among notes of one purchase, so that purchase's "
            "total stays the same. Share it within each purchase separately."
        )
    total = sum((n.item_cost for n in ordered), Decimal("0.00"))
    shipping = sum((n.shipping_cost for n in ordered), Decimal("0.00"))
    if payload.equal:
        costs = allocate(total, [Decimal(1)] * len(ordered))
    else:
        given = {p.item_id: p.item_cost for p in payload.prices}
        if set(given) != set(ids):
            raise _refuse("Give a new cost for every note named, or share it equally.")
        costs = [given[i] for i in ids]
        if sum(costs, Decimal("0.00")) != total:
            given_total = sum(costs, Decimal("0.00"))
            raise _refuse(
                f"The new costs add up to {given_total}, but must add up to "
                f"{total}, what these notes cost together."
            )
    ships = allocate(shipping, costs)
    with committing(db, _STALE):
        for note, cost, ship in zip(ordered, costs, ships, strict=True):
            # As text: the change log is JSON, and money is logged as written.
            before = {
                "item_cost": str(note.item_cost),
                "shipping_cost": str(note.shipping_cost),
            }
            note.item_cost, note.shipping_cost = cost, ship
            field_changes.record(
                db,
                note.id,
                before,
                {"item_cost": str(cost), "shipping_cost": str(ship)},
                ["item_cost", "shipping_cost"],
                user_id=admin.id,
            )
    db.refresh(item_set)
    return _out(db, item_set)
