# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Orders: number them from 10001.

An order's number is its id, and the buyer sees it: counted from 1 it would
tell them how many orders the shop has had. Orders already placed keep their
numbers, and a counter already past 10001 stays where it is.

Revision ID: f7d2a4c6e8b3
Revises: e6c9f3b5d8a1
Create Date: 2026-12-26 10:15:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "f7d2a4c6e8b3"
down_revision: str | None = "e6c9f3b5d8a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Start the counter at 10001, never moving it back."""
    op.execute("ALTER SEQUENCE sales_order_id_seq START WITH 10001")
    op.execute(
        "SELECT setval('sales_order_id_seq', 10001, false) "
        "FROM sales_order_id_seq WHERE last_value < 10001"
    )


def downgrade() -> None:
    """Restore the start; the counter stays put, so no number is used twice."""
    op.execute("ALTER SEQUENCE sales_order_id_seq START WITH 1")
