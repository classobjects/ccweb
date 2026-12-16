# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A certificate's price guide: the grading service's guide value, and when.

`item_certification.price_guide` holds the value the grading service's own
cert page gives for the owner's piece, and `price_guide_as_of` the day it
was read: typed in the item editor, or filled by an import from pages the
owner's browser saved (docs/reference-data.md). Both start empty; a value is
never negative. A downgrade drops both columns and every value in them.

Revision ID: e4b9c2d7f1a3
Revises: d8b2e6f4a1c9
Create Date: 2026-12-16 14:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b9c2d7f1a3"
down_revision: str | None = "d8b2e6f4a1c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the value and its date, empty, and refuse a negative value."""
    op.add_column(
        "item_certification",
        sa.Column("price_guide", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "item_certification",
        sa.Column("price_guide_as_of", sa.Date(), nullable=True),
    )
    op.create_check_constraint(
        "ck_item_certification_price_guide_non_negative",
        "item_certification",
        "price_guide IS NULL OR price_guide >= 0",
    )


def downgrade() -> None:
    """Drop the constraint and both columns."""
    op.drop_constraint(
        "ck_item_certification_price_guide_non_negative",
        "item_certification",
        type_="check",
    )
    op.drop_column("item_certification", "price_guide_as_of")
    op.drop_column("item_certification", "price_guide")
