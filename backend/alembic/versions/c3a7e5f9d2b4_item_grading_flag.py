# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Items: a grading flag -- to send, sent, or not being considered.

`grading_flag` holds `send` or `sent`; null, the piece is not being
considered for grading. Every existing item starts null, so nothing changes
until the owner flags a piece. A check constraint keeps it to the two words,
and an index serves the Grading report, which lists only flagged pieces.

Revision ID: c3a7e5f9d2b4
Revises: b8d4f2a6c1e9
Create Date: 2026-12-22 14:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3a7e5f9d2b4"
down_revision: str | None = "b8d4f2a6c1e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `grading_flag`, null for every item, with its check and index."""
    op.add_column(
        "inventory_item", sa.Column("grading_flag", sa.String(4), nullable=True)
    )
    op.create_check_constraint(
        "ck_inventory_item_grading_flag",
        "inventory_item",
        "grading_flag IS NULL OR grading_flag IN ('send', 'sent')",
    )
    op.create_index(
        "ix_inventory_item_grading_flag", "inventory_item", ["grading_flag"]
    )


def downgrade() -> None:
    """Drop the index, the constraint and the column."""
    op.drop_index("ix_inventory_item_grading_flag", table_name="inventory_item")
    op.drop_constraint(
        "ck_inventory_item_grading_flag", "inventory_item", type_="check"
    )
    op.drop_column("inventory_item", "grading_flag")
