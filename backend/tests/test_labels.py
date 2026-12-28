# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Sheet layouts and the text each item's label carries (holder-labels spec, 4)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from app.labels import (
    BAR_PREFIX,
    DESIGN_PREFIX,
    SHEET_FOR_KIND,
    SHEETS,
    bar_line,
    cost_per_piece,
    is_labelable,
    label_lines,
    label_text,
    labelable_clause,
    printed_coolness,
    printed_number,
    refresh_stale,
    sheet_for,
)
from app.models import (
    BullionForm,
    CoinDetail,
    CurrencyDetail,
    Denomination,
    ErrorType,
    FriedbergNumber,
    GradingService,
    InventoryItem,
    ItemAttribute,
    ItemAttributeLink,
    ItemError,
    LabelCostBand,
    Metal,
    Mint,
    NoteType,
    Series,
    SetForm,
    StorageForm,
    utcnow,
)
from app.models.reference import Disposition, ItemStatus
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from tests.builders import ItemFactory, code_id, patch_current


def test_each_layout_fills_letter_exactly() -> None:
    for s in SHEETS.values():
        across = s.left * 2 + s.columns * s.width + (s.columns - 1) * s.gap_x
        down = s.top * 2 + s.rows * s.height + (s.rows - 1) * s.gap_y
        assert float(across) == pytest.approx(8.5, abs=0.0035)
        assert float(down) == pytest.approx(11, abs=0.0035)
    assert SHEETS["SL597"].cells == 160
    assert SHEETS["SL564"].cells == 102
    assert not SHEETS["SL597"].rounded
    assert not SHEETS["SL564"].rounded
    assert SHEETS["SL597"].gap_y == Decimal("0.1556")
    assert SHEET_FOR_KIND == {"coin": "SL597", "currency": "SL564", "set": "SL564"}


@pytest.mark.parametrize(
    ("value", "printed"),
    [("96.9", "96.9"), ("96.90", "96.9"), ("96.95", "96.95"), ("100", "100.0")],
)
def test_coolness_prints_a_second_decimal_only_when_it_has_one(
    value: str, printed: str
) -> None:
    # One place unless there is a second, as labels already printed read:
    # none of them is marked stale for it.
    assert printed_coolness(Decimal(value)) == printed


def test_printed_number() -> None:
    assert printed_number("CC-004521") == "004521"
    assert printed_number("CC-000412_02") == "000412_02"


def _printed(db: Session, item: InventoryItem) -> list[str]:
    """The item's label lines as text prints them: all but the closing bar line."""
    lines = label_lines(db, item)
    assert lines[-1].startswith(BAR_PREFIX)
    return lines[:-1]


def _coin(db: Session, make_item: ItemFactory, **kw: object) -> InventoryItem:
    item = make_item(year_start=1921, metal_id=code_id(db, Metal, "silver"), **kw)
    db.refresh(item)
    return item


def test_coin_lines(db: Session, make_item: ItemFactory) -> None:
    item = _coin(db, make_item)
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()
    db.refresh(item)
    assert item.metal is not None
    assert _printed(db, item) == [
        printed_number(item.item_code),
        "1921-S",
        item.metal.label,
    ]


def test_a_coin_label_prints_the_metals_label_name_where_it_has_one(
    db: Session, make_item: ItemFactory
) -> None:
    clad = make_item(year_start=1965, metal_id=code_id(db, Metal, "clad"))
    brass = make_item(year_start=2000, metal_id=code_id(db, Metal, "manganese_brass"))
    silver = _coin(db, make_item)
    assert _printed(db, clad)[-1] == "Clad"
    assert _printed(db, brass)[-1] == "Clad"
    # No label name: the label prints whole.
    assert _printed(db, silver)[-1] == "Silver"
    # A label name of spaces is no label name.
    metal = db.scalars(select(Metal).where(Metal.code == "silver")).one()
    metal.label_name = "  "
    db.flush()
    assert _printed(db, silver)[-1] == "Silver"


def test_coin_without_mint_or_date(db: Session, make_item: ItemFactory) -> None:
    item = _coin(db, make_item)
    assert _printed(db, item)[1] == "1921"
    undated = make_item(year_start=None, no_date=True)
    assert _printed(db, undated) == [printed_number(undated.item_code)] + (
        [undated.metal.label] if undated.metal is not None else []
    )
    span = make_item(year_start=1878, year_end=1904)
    assert _printed(db, span)[1] == "1878-1904"


def _note(db: Session, make_item: ItemFactory, **detail: object) -> InventoryItem:
    item = make_item(
        kind="currency",
        year_start=None,
        denomination_id=code_id(db, Denomination, "usd_note_1"),
    )
    db.add(
        CurrencyDetail(
            inventory_item_id=item.id,
            note_type_id=code_id(db, NoteType, "frn"),
            series_year=1999,
            serial_number="F12344321R",
            **detail,
        )
    )
    db.flush()
    db.refresh(item)
    return item


def _link(db: Session, item: InventoryItem, code: str) -> None:
    attribute = db.scalars(
        select(ItemAttribute).where(ItemAttribute.code == code)
    ).one()
    db.add(ItemAttributeLink(inventory_item_id=item.id, item_attribute_id=attribute.id))
    db.flush()


def _friedberg(db: Session, number: str) -> int:
    row = FriedbergNumber(fr_number=number)
    db.add(row)
    db.flush()
    return row.id


def test_note_lines(db: Session, make_item: ItemFactory) -> None:
    item = _note(
        db,
        make_item,
        friedberg_id=_friedberg(db, "9901*"),
        friedberg_status="proposed",
        coolness_index=Decimal("96.9"),
    )
    for code in ("star", "wide", "partial_ladder", "fancy_serial", "gift", "cac"):
        _link(db, item, code)
    errors = db.scalars(
        select(ErrorType)
        .where(ErrorType.applies_to.in_(["currency", "any"]))
        .order_by(ErrorType.sort_order, ErrorType.label)
        .limit(2)
    ).all()
    assert len(errors) == 2
    for error in errors:
        db.add(
            ItemError(inventory_item_id=item.id, error_type_id=error.id, details="x")
        )
    db.flush()
    from app.offer_titles import name_of

    labels = {
        a.code: a.label
        for a in db.scalars(
            select(ItemAttribute).where(
                ItemAttribute.code.in_(["star", "wide", "partial_ladder"])
            )
        )
    }
    name = name_of(db, item)
    assert name
    assert _printed(db, item) == [
        f"{printed_number(item.item_code)}  Fr 9901*  Cool 96.9%",
        name,
        # vocabulary order; CAC (verification group), Fancy Serial and Gift
        # (customers read labels; how it was bought is not theirs) are left out
        " · ".join(labels[c] for c in ("partial_ladder", "star", "wide")),
        " · ".join(e.label for e in errors),
    ]
    assert label_text(_printed(db, item)).count("\n") == 3


def test_a_conflicting_friedberg_is_not_printed(
    db: Session, make_item: ItemFactory
) -> None:
    for status in ("unknown", "conflicting"):
        item = _note(
            db,
            make_item,
            friedberg_id=_friedberg(db, f"99{status[:2]}"),
            friedberg_status=status,
        )
        assert _printed(db, item)[0] == printed_number(item.item_code)
    confirmed = _note(
        db, make_item, friedberg_id=_friedberg(db, "9902"), friedberg_status="confirmed"
    )
    assert _printed(db, confirmed)[0].endswith("  Fr 9902")


def test_a_note_with_nothing_to_add_drops_empty_lines(
    db: Session, make_item: ItemFactory
) -> None:
    item = _note(db, make_item)
    _link(db, item, "fancy_serial")
    lines = _printed(db, item)
    assert "" not in lines
    assert len(lines) == 3  # number, name, Fancy Serial alone is still said
    assert (
        lines[2]
        == db.scalars(
            select(ItemAttribute.label).where(ItemAttribute.code == "fancy_serial")
        ).one()
    )


def _set(db: Session, make_item: ItemFactory, **kw: object) -> InventoryItem:
    fields: dict[str, object] = {
        "kind": "set",
        "year_start": 1999,
        "piece_count": 9,
        "set_form_id": code_id(db, SetForm, "silver_proof_set"),
    }
    item = make_item(**{**fields, **kw})
    db.refresh(item)
    return item


def test_set_lines(db: Session, make_item: ItemFactory) -> None:
    item = _set(db, make_item)
    assert _printed(db, item) == [
        printed_number(item.item_code),
        "1999 Silver Proof Set",
        "9 pieces",
    ]
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()
    db.refresh(item)
    assert _printed(db, item) == [
        printed_number(item.item_code),
        "1999 Silver Proof Set",
        "San Francisco · 9 pieces",
    ]


def test_a_sets_year_is_not_printed_twice(db: Session, make_item: ItemFactory) -> None:
    item = _set(db, make_item)
    # name_of already leads with the year; the line must not repeat it.
    assert _printed(db, item)[1].count("1999") == 1
    one = _set(db, make_item, piece_count=1)
    assert _printed(db, one)[2] == "1 piece"


def test_a_set_with_nothing_to_name_it_drops_the_line(
    db: Session, make_item: ItemFactory
) -> None:
    item = make_item(kind="set", year_start=None, piece_count=2)
    assert _printed(db, item) == [printed_number(item.item_code), "2 pieces"]


def _tube(db: Session, make_item: ItemFactory, **kw: object) -> InventoryItem:
    fields: dict[str, object] = {
        "kind": "bullion",
        "year_start": None,
        "piece_count": 20,
        "metal_id": code_id(db, Metal, "copper"),
        "bullion_form_id": code_id(db, BullionForm, "copper_round"),
        "storage_form_id": code_id(db, StorageForm, "tube"),
        "gross_weight_ozt": Decimal(1),
    }
    item = make_item(**{**fields, **kw})
    db.refresh(item)
    return item


def test_a_tube_leads_with_its_design(db: Session, make_item: ItemFactory) -> None:
    item = _tube(db, make_item)
    last = f"{printed_number(item.item_code)}  20 x 1 oz Copper"
    # Nothing names the design: its line is empty, a space to write it in.
    assert _printed(db, item) == [DESIGN_PREFIX, last]
    series = db.scalars(select(Series).order_by(Series.id)).first()
    assert series is not None
    item.series_id = series.id
    db.flush()
    assert _printed(db, item) == [f"{DESIGN_PREFIX}{series.label}", last]
    db.add(CoinDetail(inventory_item_id=item.id, variety="F-15 Eagle Air Force"))
    db.flush()
    db.refresh(item)
    assert _printed(db, item) == [f"{DESIGN_PREFIX}F-15 Eagle Air Force", last]
    assert sheet_for(item) == "SL564"


def test_a_tube_named_by_more_than_its_form_says_so(
    db: Session, make_item: ItemFactory
) -> None:
    dated = _tube(db, make_item, year_start=2021)
    assert _printed(db, dated)[0] == f"{DESIGN_PREFIX}2021 Copper Round"


def test_a_roll_of_coins_names_the_coin(db: Session, make_item: ItemFactory) -> None:
    roll = _tube(
        db,
        make_item,
        kind="coin",
        year_start=1957,
        piece_count=50,
        bullion_form_id=None,
        gross_weight_ozt=None,
        storage_form_id=code_id(db, StorageForm, "roll"),
    )
    assert _printed(db, roll) == [
        f"{DESIGN_PREFIX}1957",
        f"{printed_number(roll.item_code)}  50 Copper",
    ]


def test_a_tubes_weight_prints_short(db: Session, make_item: ItemFactory) -> None:
    half = _tube(db, make_item, gross_weight_ozt=Decimal("0.5"))
    assert _printed(db, half)[-1].endswith("  20 x 0.5 oz Copper")
    ten = _tube(db, make_item, gross_weight_ozt=Decimal(10))
    assert _printed(db, ten)[-1].endswith("  20 x 10 oz Copper")
    unweighed = _tube(db, make_item, gross_weight_ozt=None)
    assert _printed(db, unweighed)[-1].endswith("  20 Copper")


def test_only_tubes_and_rolls_of_pieces_take_the_wide_label(
    db: Session, make_item: ItemFactory
) -> None:
    single = _tube(
        db, make_item, storage_form_id=code_id(db, StorageForm, "single"), piece_count=1
    )
    assert sheet_for(single) == "SL597"
    assert not _printed(db, single)[0].startswith(DESIGN_PREFIX)
    # A set in a tube is still labeled as the set it is.
    boxed = _set(db, make_item, storage_form_id=code_id(db, StorageForm, "tube"))
    assert _printed(db, boxed)[0] == printed_number(boxed.item_code)


def _make(db: Session, make_item: ItemFactory, **kw: object) -> InventoryItem:
    return make_item(**kw)


def test_labelable(db: Session, make_item: ItemFactory) -> None:
    sold = ("sold", None)
    cases: list[tuple[InventoryItem, bool]] = [
        (make_item(), True),
        (make_item(kind="currency"), True),
        (_set(db, make_item), True),
        (make_item(disposition_id=code_id(db, Disposition, "listed")), True),
        (make_item(disposition_id=code_id(db, Disposition, sold[0])), False),
        # A label finds the item's record; it prints no grade, so neither
        # a holder, the kind, a roll nor an item still on its way rules
        # one out.
        (make_item(status_id=code_id(db, ItemStatus, "ordered")), True),
        (make_item(grading_service_id=code_id(db, GradingService, "PMG")), True),
        (
            make_item(piece_count=50, storage_form_id=code_id(db, StorageForm, "roll")),
            True,
        ),
        (make_item(kind="bullion"), True),
        (make_item(kind="unknown"), True),
        (make_item(deleted_at=utcnow()), False),
        (make_item(split_at=utcnow()), False),
    ]
    in_force = set(db.scalars(select(InventoryItem.id).where(labelable_clause())).all())
    for item, expected in cases:
        assert is_labelable(db, item) is expected
        assert (item.id in in_force) is expected


def _labeled_coin(db: Session, make_item: ItemFactory) -> InventoryItem:
    """A coin whose label was printed with the text it carries now."""
    item = _coin(db, make_item)
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.flush()
    db.refresh(item)
    item.label_applied_at = utcnow()
    item.label_text = label_text(label_lines(db, item))
    db.commit()
    return item


def _stale_after(db: Session, item_id: int) -> bool:
    """The item's stale flag as the database now holds it."""
    db.expire_all()
    found = db.get(InventoryItem, item_id)
    assert found is not None
    return found.label_stale


def test_an_edit_that_changes_the_label_marks_it_stale(
    db: Session,
    make_item: ItemFactory,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    item = _labeled_coin(db, make_item)
    saved = patch_current(
        client, f"/api/inventory/{item.id}", json={"mint": "D"}, headers=admin_headers
    )
    assert saved.status_code == 200, saved.text
    assert _stale_after(db, item.id) is True


def test_an_edit_that_does_not_change_the_label_leaves_it(
    db: Session,
    make_item: ItemFactory,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    item = _labeled_coin(db, make_item)
    saved = patch_current(
        client,
        f"/api/inventory/{item.id}",
        json={"description": "A note on the piece"},
        headers=admin_headers,
    )
    assert saved.status_code == 200, saved.text
    assert _stale_after(db, item.id) is False


def test_an_unlabeled_item_is_never_stale(
    db: Session,
    make_item: ItemFactory,
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    item = _coin(db, make_item)
    db.add(CoinDetail(inventory_item_id=item.id, mint_id=code_id(db, Mint, "S")))
    db.commit()
    saved = patch_current(
        client, f"/api/inventory/{item.id}", json={"mint": "D"}, headers=admin_headers
    )
    assert saved.status_code == 200, saved.text
    assert _stale_after(db, item.id) is False
    refresh_stale(db, [item.id])
    assert _stale_after(db, item.id) is False


def test_a_label_that_reads_the_same_again_is_fresh_again(
    db: Session, make_item: ItemFactory
) -> None:
    item = _labeled_coin(db, make_item)
    item.label_text = "something else"
    refresh_stale(db, [item.id])
    assert item.label_stale is True
    item.label_text = label_text(label_lines(db, item))
    refresh_stale(db, [item.id])
    assert item.label_stale is False


def test_marking_a_label_stale_is_not_an_edit_of_the_item(
    db: Session, make_item: ItemFactory
) -> None:
    """A pass over every labeled item moves no version and no last-changed time.

    A form open on one of them would otherwise refuse its save as a conflict
    over a flag its user never touched.
    """
    item = _labeled_coin(db, make_item)
    item.label_text = "something else"
    db.commit()
    db.expire_all()
    before = db.get(InventoryItem, item.id)
    assert before is not None
    version, updated_at = before.version, before.updated_at
    refresh_stale(db, [item.id])
    db.commit()
    assert before.label_stale is True
    db.expire_all()
    after = db.get(InventoryItem, item.id)
    assert after is not None
    assert after.label_stale is True
    assert after.version == version
    assert after.updated_at == updated_at


def _count_queries(db: Session, ids: list[int]) -> int:
    """How many statements `refresh_stale` sends for these items."""
    counted: list[str] = []

    def count(_conn: Connection, _cur: object, statement: str, *_rest: object) -> None:
        counted.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        refresh_stale(db, ids)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return len(counted)


def _labeled_notes(db: Session, make_item: ItemFactory, n: int) -> list[int]:
    """`n` notes, each labeled with text that no longer matches."""
    ids = []
    for _ in range(n):
        item = _note(db, make_item)
        _link(db, item, "star")
        item.label_applied_at = utcnow()
        item.label_text = "old text"
        ids.append(item.id)
    db.commit()
    db.expire_all()
    return ids


def test_refresh_stale_loads_its_items_together(
    db: Session, make_item: ItemFactory
) -> None:
    """A handful of statements, however many items.

    The items with their kind and details, then each thing their labels
    read -- attributes, errors, note types -- for all of them at once, then
    one UPDATE for the flags that flip. A pass over every labeled item is
    thousands of items, so nothing here may be a statement per item.
    """
    few = _labeled_notes(db, make_item, 5)
    many = _labeled_notes(db, make_item, 20)
    small = _count_queries(db, few)
    db.expire_all()
    large = _count_queries(db, many)
    assert large <= small + 1, (small, large)
    assert small <= 14, (small, large)


# -- the color bar -----------------------------------------------------------

_SILVER = "#8c8c8c"
_BLACK = "#000000"
_BROWN = "#8b4513"
_RED = "#e02020"
_VIOLET = "#8a3fd1"


def _bar(db: Session, item: InventoryItem) -> str:
    return label_lines(db, item)[-1]


def _costing(
    make_item: ItemFactory, db: Session, cost: str, **kw: object
) -> InventoryItem:
    """A silver coin that cost `cost`, untaxed and with no shipping."""
    return _coin(db, make_item, item_cost=Decimal(cost), tax_rate=Decimal("0"), **kw)


def test_every_label_ends_with_its_bar_metal_then_cost(
    db: Session, make_item: ItemFactory
) -> None:
    coin = _costing(make_item, db, "30.00")
    assert _bar(db, coin) == bar_line(_SILVER, _RED) == f"{BAR_PREFIX}{_SILVER} {_RED}"


def test_the_cost_bracket_is_one_pieces_cost_all_in(
    db: Session, make_item: ItemFactory
) -> None:
    # A $600 roll of 20 is $30 a coin.
    roll = _costing(make_item, db, "600.00", piece_count=20)
    assert cost_per_piece(roll) == Decimal(30)
    assert _bar(db, roll) == bar_line(_SILVER, _RED)
    # Shipping and tax count: $9 and $2 shipping is $11, brown, not black.
    shipped = _coin(
        db,
        make_item,
        item_cost=Decimal("9.00"),
        shipping_cost=Decimal("2.00"),
        tax_rate=Decimal("0"),
    )
    assert _bar(db, shipped) == bar_line(_SILVER, _BROWN)


@pytest.mark.parametrize(
    ("cost", "color"),
    [
        ("0.01", _BLACK),
        ("9.99", _BLACK),
        ("10.00", _BROWN),
        ("24.99", _BROWN),
        ("25.00", _RED),
        ("1000.00", _VIOLET),
        ("25000.00", _VIOLET),
    ],
)
def test_a_bracket_takes_its_lower_bound_and_stops_short_of_the_next(
    db: Session, make_item: ItemFactory, cost: str, color: str
) -> None:
    assert _bar(db, _costing(make_item, db, cost)) == bar_line(_SILVER, color)


def test_no_cost_and_no_metal_leave_their_blocks_blank(
    db: Session, make_item: ItemFactory
) -> None:
    gift = _costing(make_item, db, "0.00")
    assert cost_per_piece(gift) is None
    assert _bar(db, gift) == bar_line(_SILVER, "") == f"{BAR_PREFIX}{_SILVER} -"
    note = make_item(kind="currency", item_cost=Decimal("40.00"), tax_rate=Decimal("0"))
    assert _bar(db, note) == bar_line("", _RED)


def test_a_retired_bracket_is_passed_over(db: Session, make_item: ItemFactory) -> None:
    band = db.scalars(
        select(LabelCostBand).where(LabelCostBand.code == "25_to_50")
    ).one()
    band.is_active = False
    db.flush()
    # $30 falls back to the bracket below it.
    assert _bar(db, _costing(make_item, db, "30.00")) == bar_line(_SILVER, _BROWN)


def test_a_recolored_metal_marks_its_labels_stale(
    db: Session, make_item: ItemFactory
) -> None:
    item = _labeled_coin(db, make_item)
    assert not _stale_after(db, item.id)
    metal = db.scalars(select(Metal).where(Metal.code == "silver")).one()
    metal.label_color = "#999999"
    db.flush()
    refresh_stale(db, [item.id])
    db.commit()
    assert _stale_after(db, item.id)


def test_a_striped_metal_says_so_and_a_solid_one_reads_as_before(
    db: Session, make_item: ItemFactory
) -> None:
    coin = _costing(make_item, db, "30.00")
    assert _bar(db, coin) == f"{BAR_PREFIX}{_SILVER} {_RED}"
    metal = db.scalars(select(Metal).where(Metal.code == "silver")).one()
    metal.label_pattern = "striped"
    db.flush()
    assert _bar(db, coin) == f"{BAR_PREFIX}{_SILVER}/striped {_RED}"
    # A pattern on no color is still a blank block.
    assert bar_line("", _RED, "striped") == f"{BAR_PREFIX}- {_RED}"


def test_a_restriped_metal_marks_its_labels_stale(
    db: Session, make_item: ItemFactory
) -> None:
    item = _labeled_coin(db, make_item)
    metal = db.scalars(select(Metal).where(Metal.code == "silver")).one()
    metal.label_pattern = "striped"
    db.flush()
    refresh_stale(db, [item.id])
    db.commit()
    assert _stale_after(db, item.id)
