# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Friedberg variety: a lettered or sub-number beside its plain type.

`1613N` or `1613sub18` can share every catalog fact with `1613` and still be
a type of its own. A generated `variety` -- what follows the digits -- joins
the identity index, so the two can both be recorded.

Revision ID: a6e3c9f2d7b4
Revises: c3f7a2d9e5b1
Create Date: 2026-12-10 21:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a6e3c9f2d7b4"
down_revision: str | None = "c3f7a2d9e5b1"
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
]
_WHERE = sa.text(
    "denomination_id IS NOT NULL AND series_year IS NOT NULL "
    "AND note_type_id IS NOT NULL"
)
#: `app.fr_format.VARIETY_SQL` as it was when this revision was written.
_VARIETY = (
    "coalesce(substring(fr_number from "
    "'^M?[0-9]+([A-Za-z]?(sub[0-9]{1,3})?)'), '')"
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
    """Add the generated variety and widen the identity index with it."""
    op.add_column(
        "friedberg_number",
        sa.Column(
            "variety",
            sa.String(8),
            sa.Computed(_VARIETY, persisted=True),
            nullable=False,
        ),
    )
    op.drop_index(_INDEX, table_name="friedberg_number")
    _create_index([*_COLUMNS, "variety"])


def downgrade() -> None:
    """The identity without the variety, then the column goes."""
    op.drop_index(_INDEX, table_name="friedberg_number")
    _create_index(_COLUMNS)
    op.drop_column("friedberg_number", "variety")
