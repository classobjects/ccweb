# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Sales lots: a price, formatted text, a year and photographs of their own.

What a marketplace listing of a lot is made from. Existing lots get an empty
sales description and no price, year or photographs.

Revision ID: a8e3b5d7f9c2
Revises: f7d2a4c6e8b3
Create Date: 2026-12-27 15:10:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8e3b5d7f9c2"
down_revision: str | None = "f7d2a4c6e8b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the columns and the lot's photographs."""
    op.add_column(
        "sales_lot",
        sa.Column(
            "sales_description", sa.Text(), server_default=sa.text("''"), nullable=False
        ),
    )
    op.add_column(
        "sales_lot", sa.Column("asking_price", sa.Numeric(12, 2), nullable=True)
    )
    op.add_column("sales_lot", sa.Column("year_made", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_sales_lot_asking_price"), "sales_lot", "asking_price >= 0"
    )
    op.create_table(
        "sales_lot_image",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sales_lot_id", sa.Integer(), nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=False),
        sa.Column(
            "sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["image_id"],
            ["image.id"],
            name=op.f("fk_sales_lot_image_image_id_image"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sales_lot_id"],
            ["sales_lot.id"],
            name=op.f("fk_sales_lot_image_sales_lot_id_sales_lot"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_lot_image")),
        sa.UniqueConstraint("sales_lot_id", "image_id", name="uq_sales_lot_image_pair"),
    )
    op.create_index(
        op.f("ix_sales_lot_image_image_id"), "sales_lot_image", ["image_id"]
    )


def downgrade() -> None:
    """Drop them; the photographs themselves stay."""
    op.drop_table("sales_lot_image")
    op.drop_constraint(op.f("ck_sales_lot_asking_price"), "sales_lot", type_="check")
    op.drop_column("sales_lot", "year_made")
    op.drop_column("sales_lot", "asking_price")
    op.drop_column("sales_lot", "sales_description")
