# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Customers: when their data was deleted, and when their name went too.

`customer.erased_at` is when the person's data was deleted on request, and
`customer.contact_removed_at` when the name and addresses their orders still
needed were removed as well (`app.customer_data`). Both are null on every
existing row.

`outbound_mail.about_customer_id` is the customer a notice to the owner names,
so the notice is deleted with that customer's data. Null on existing mail.

Revision ID: e6c9f3b5d8a1
Revises: d5b8e2a4c7f6
Create Date: 2026-12-25 22:40:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6c9f3b5d8a1"
down_revision: str | None = "d5b8e2a4c7f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the columns, null."""
    for name in ("erased_at", "contact_removed_at"):
        op.add_column(
            "customer", sa.Column(name, sa.DateTime(timezone=True), nullable=True)
        )
    op.add_column(
        "outbound_mail", sa.Column("about_customer_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_outbound_mail_about_customer_id_customer"),
        "outbound_mail",
        "customer",
        ["about_customer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_outbound_mail_about_customer_id"),
        "outbound_mail",
        ["about_customer_id"],
    )


def downgrade() -> None:
    """Drop the columns; what was deleted stays deleted."""
    op.drop_column("outbound_mail", "about_customer_id")
    op.drop_column("customer", "contact_removed_at")
    op.drop_column("customer", "erased_at")
