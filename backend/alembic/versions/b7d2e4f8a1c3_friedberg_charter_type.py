# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Friedberg charter type: a 1929 National's Type 1 beside its Type 2.

PMG numbers the two types of one 1929 National Bank Note `1801-1` and
`1801-2`; they share every other catalog fact. A generated `charter_type`
-- the 1 or 2 after the hyphen -- joins the identity index, so both can be
recorded.

Revision ID: b7d2e4f8a1c3
Revises: a4c8e2f6b1d3
Create Date: 2026-12-12 10:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2e4f8a1c3"
down_revision: str | None = "a4c8e2f6b1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_friedberg_number_identity"
_COLUMNS = [
    "denomination_id",
    "series_year",
    "series_letter",
    "note_type_id",
    "district_letter",
    "web_press",
    "signature_combination_id",
    "seal_color_id",
    "printing_facility",
    "is_star",
    "is_mule",
    "variety",
]
_WHERE = sa.text(
    "denomination_id IS NOT NULL AND series_year IS NOT NULL "
    "AND note_type_id IS NOT NULL"
)
#: `app.fr_format.CHARTER_TYPE_SQL` as it was when this revision was written.
_CHARTER_TYPE = (
    "CAST(substring(fr_number from '-([12])[*]?( (LGS|DGS))?$') AS integer)"
)


def _create_index(columns: list[str]) -> None:
    """The identity index over `columns`, as the model declares it."""
    op.create_index(
        _INDEX,
        "friedberg_number",
        columns,
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=_WHERE,
    )


def upgrade() -> None:
    """Add the generated charter type and widen the identity index with it."""
    op.add_column(
        "friedberg_number",
        sa.Column(
            "charter_type",
            sa.Integer(),
            sa.Computed(_CHARTER_TYPE, persisted=True),
            nullable=True,
        ),
    )
    op.drop_index(_INDEX, table_name="friedberg_number")
    _create_index([*_COLUMNS, "charter_type"])


def downgrade() -> None:
    """The identity without the charter type, then the column goes."""
    op.drop_index(_INDEX, table_name="friedberg_number")
    _create_index(_COLUMNS)
    op.drop_column("friedberg_number", "charter_type")
