# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Notes: a National Bank Note's charter number, bank name and bank town.

Three nullable columns on `currency_detail`: `charter_number` (an integer,
1 to 99999), `bank_name` (up to 200 characters) and `bank_town` (up to 100).
Every existing note holds none of them.

Revision ID: c6a9e3f1d5b7
Revises: b7d2e4f8a1c3
Create Date: 2026-12-12 14:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c6a9e3f1d5b7"
down_revision: str | None = "b7d2e4f8a1c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_currency_detail_charter_number"


def upgrade() -> None:
    """Add the three columns and the charter number's range."""
    op.add_column(
        "currency_detail", sa.Column("charter_number", sa.Integer(), nullable=True)
    )
    op.add_column(
        "currency_detail", sa.Column("bank_name", sa.String(200), nullable=True)
    )
    op.add_column(
        "currency_detail", sa.Column("bank_town", sa.String(100), nullable=True)
    )
    op.create_check_constraint(
        _CHECK,
        "currency_detail",
        "charter_number IS NULL OR charter_number BETWEEN 1 AND 99999",
    )


def downgrade() -> None:
    """Drop the range, then the three columns and what they held."""
    op.drop_constraint(_CHECK, "currency_detail", type_="check")
    op.drop_column("currency_detail", "bank_town")
    op.drop_column("currency_detail", "bank_name")
    op.drop_column("currency_detail", "charter_number")
