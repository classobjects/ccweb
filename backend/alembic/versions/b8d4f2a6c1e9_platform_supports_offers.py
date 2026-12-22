# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Platform flag: supports Make an offer.

`sales_venue.supports_buy_now`'s companion: `sales_venue.supports_offers`,
boolean, not null, false on every platform. A recorded term of the platform
only; ccweb's own Make an offer stays store-only. A downgrade drops the column.

Revision ID: b8d4f2a6c1e9
Revises: a7c3e9d1f5b2
Create Date: 2026-12-21 10:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f2a6c1e9"
down_revision: str | None = "a7c3e9d1f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `sales_venue.supports_offers`, false everywhere."""
    op.add_column(
        "sales_venue",
        sa.Column(
            "supports_offers",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    """Drop `sales_venue.supports_offers`."""
    op.drop_column("sales_venue", "supports_offers")
