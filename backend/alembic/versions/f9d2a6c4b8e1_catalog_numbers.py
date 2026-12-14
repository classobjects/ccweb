# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Catalog numbers: the numbers other catalogs give an item.

`catalog` names the catalogs (Criswell, Haxby, Pick, ...), a vocabulary the
owner extends on the Lists page; the ones added here are also in
`data/reference/classification.json`. `item_catalog_number` holds an item's
numbers, several per item, typed as the catalog prints them. A note's
Friedberg number stays its own field (docs/specs/catalog-numbers-design.md).
A downgrade drops both tables and every number recorded in them.

Revision ID: f9d2a6c4b8e1
Revises: e5c1a7d3b9f2
Create Date: 2026-12-14 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f9d2a6c4b8e1"
down_revision: str | None = "e5c1a7d3b9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The catalogs a new collection starts with: code, label, sort order.
CATALOGS = (
    ("criswell", "Criswell", 10),
    ("haxby", "Haxby", 20),
    ("pick", "Pick", 30),
    ("km", "KM (Krause)", 40),
    ("red_book", "Red Book", 50),
    ("sheldon", "Sheldon", 60),
    ("overton", "Overton", 70),
    ("ball", "Ball", 80),
)


def upgrade() -> None:
    """Add the catalog vocabulary, its first values, and the item's numbers."""
    op.create_table(
        "catalog",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "source",
            postgresql.ENUM(name="provenance_source", create_type=False),
            nullable=False,
        ),
        sa.UniqueConstraint("code", name="uq_catalog_code"),
    )
    for code, label, order in CATALOGS:
        op.get_bind().execute(
            sa.text(
                "INSERT INTO catalog (code, label, sort_order, is_active, source)"
                " VALUES (:code, :label, :order, true, 'seeded')"
            ),
            {"code": code, "label": label, "order": order},
        )
    op.create_table(
        "item_catalog_number",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "inventory_item_id",
            sa.Integer(),
            sa.ForeignKey("inventory_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalog_id",
            sa.Integer(),
            sa.ForeignKey("catalog.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("number", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "inventory_item_id", "catalog_id", "number", name="uq_item_catalog_number"
        ),
        sa.CheckConstraint(
            "btrim(number) <> ''", name="ck_item_catalog_number_not_blank"
        ),
    )
    op.create_index(
        "ix_item_catalog_number_catalog_id", "item_catalog_number", ["catalog_id"]
    )
    op.create_index("ix_item_catalog_number_number", "item_catalog_number", ["number"])


def downgrade() -> None:
    """Drop the item's catalog numbers and the catalog vocabulary."""
    op.drop_table("item_catalog_number")
    op.drop_table("catalog")
