# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A country's currencies, and a denomination's issue years.

`country_currency` names the currencies a country issued or used, with the
years where known: what the item editor offers as an item's denomination
once its country is chosen. `denomination.year_from` and `year_to` are the
years a face value was issued, where known. The rows themselves are seed
data (`backend/data/reference/world_currency.json`), loaded by
`python -m app.seeding load`. A downgrade drops the table and both columns,
and every link and year recorded in them.

Revision ID: d8b2e6f4a1c9
Revises: c3f7a9e2d5b1
Create Date: 2026-12-16 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d8b2e6f4a1c9"
down_revision: str | None = "c3f7a9e2d5b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the issue years and the empty link table."""
    op.add_column("denomination", sa.Column("year_from", sa.Integer(), nullable=True))
    op.add_column("denomination", sa.Column("year_to", sa.Integer(), nullable=True))
    op.create_table(
        "country_currency",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "source",
            postgresql.ENUM(
                "seeded",
                "derived",
                "manual",
                name="provenance_source",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "country_id",
            sa.Integer(),
            sa.ForeignKey("country.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "currency_id",
            sa.Integer(),
            sa.ForeignKey("currency.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("year_from", sa.Integer(), nullable=True),
        sa.Column("year_to", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_country_currency_code"),
        sa.UniqueConstraint(
            "country_id", "currency_id", name="uq_country_currency_pair"
        ),
    )
    op.create_index(
        "ix_country_currency_country_id", "country_currency", ["country_id"]
    )
    op.create_index(
        "ix_country_currency_currency_id", "country_currency", ["currency_id"]
    )


def downgrade() -> None:
    """Drop the link table and the issue years."""
    op.drop_index("ix_country_currency_currency_id", table_name="country_currency")
    op.drop_index("ix_country_currency_country_id", table_name="country_currency")
    op.drop_table("country_currency")
    op.drop_column("denomination", "year_to")
    op.drop_column("denomination", "year_from")
