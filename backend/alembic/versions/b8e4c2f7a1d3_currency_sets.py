# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Currency sets: a group of notes, each still an item of its own.

`set_form.for_kind` says whether a form describes a coin set (an item of kind
set) or a currency set; the five existing forms are coin forms and three
currency forms are added (a form of one of their codes already made by hand
becomes a currency form). `item_set` is the group, and
`inventory_item.item_set_id` puts a note in one. A set only groups: nothing
that counts or costs reads it (docs/specs/currency-set-design.md). A
downgrade drops the set table, the link and the column, and deletes every
currency form: the three added here, one made by hand that this converted,
and any added since.

Revision ID: b8e4c2f7a1d3
Revises: a7d3e9b2c5f1
Create Date: 2026-12-06 14:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8e4c2f7a1d3"
down_revision: str | None = "a7d3e9b2c5f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The currency forms: code, label, sort order.
CURRENCY_FORMS = (
    ("matched_serial_set", "Matched Serial Set", 60),
    ("consecutive_run", "Consecutive Run", 70),
    ("currency_set", "Currency Set", 80),
)


def upgrade() -> None:
    """Add the kind of each set form, the currency forms, and the set table."""
    op.add_column(
        "set_form",
        sa.Column(
            "for_kind", sa.String(16), nullable=False, server_default=sa.text("'coin'")
        ),
    )
    op.create_check_constraint(
        "ck_set_form_for_kind", "set_form", "for_kind IN ('coin', 'currency')"
    )
    for code, label, order in CURRENCY_FORMS:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO set_form (code, label, sort_order, is_active, source,"
                " for_kind) SELECT CAST(:code AS varchar), CAST(:label AS varchar),"
                " :order, true, 'seeded', 'currency' WHERE NOT EXISTS"
                " (SELECT 1 FROM set_form WHERE code = CAST(:code AS varchar))"
            ),
            {"code": code, "label": label, "order": order},
        )
        # A form of that code made by hand before this release (the live
        # collection had a "Currency Set" no item used) is a currency form
        # too: its name says so, and seeding never touches a hand-made row.
        op.get_bind().execute(
            sa.text("UPDATE set_form SET for_kind = 'currency' WHERE code = :code"),
            {"code": code},
        )
    op.create_table(
        "item_set",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "set_form_id",
            sa.Integer(),
            sa.ForeignKey("set_form.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_item_set_set_form_id", "item_set", ["set_form_id"])
    op.add_column(
        "inventory_item", sa.Column("item_set_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        "inventory_item_item_set_id_fkey",
        "inventory_item",
        "item_set",
        ["item_set_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_inventory_item_item_set_id", "inventory_item", ["item_set_id"])


def downgrade() -> None:
    """Drop the set table and the link, the currency forms and the column."""
    op.drop_index("ix_inventory_item_item_set_id", table_name="inventory_item")
    op.drop_constraint(
        "inventory_item_item_set_id_fkey", "inventory_item", type_="foreignkey"
    )
    op.drop_column("inventory_item", "item_set_id")
    op.drop_index("ix_item_set_set_form_id", table_name="item_set")
    op.drop_table("item_set")
    op.get_bind().execute(sa.text("DELETE FROM set_form WHERE for_kind = 'currency'"))
    op.drop_constraint("ck_set_form_for_kind", "set_form", type_="check")
    op.drop_column("set_form", "for_kind")
