# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Verified email, order subtotal, shipping and tax, and the mail outbox.

`users.email_verified_at` (null until the address is confirmed; every existing
login is marked verified now, since each was made before verification
existed); `sales_order.subtotal_amount`, `shipping_amount` and `tax_amount`,
with `ck_sales_order_total_is_sum` saying the total is their sum (an existing
order's subtotal is its old total, shipping and tax zero); and `outbound_mail`,
the queue the mail sender reads. A downgrade drops all of it.

Revision ID: d9a4e6b1c8f3
Revises: c3f7a2d9e5b1
Create Date: 2026-12-10 20:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9a4e6b1c8f3"
down_revision: str | None = "c3f7a2d9e5b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the verification stamp, the order parts and the outbox."""
    op.add_column(
        "users", sa.Column("email_verified_at", sa.DateTime(timezone=True))
    )
    op.execute("UPDATE users SET email_verified_at = now()")

    for column in ("subtotal_amount", "shipping_amount", "tax_amount"):
        op.add_column(
            "sales_order",
            sa.Column(
                column,
                sa.Numeric(12, 2),
                nullable=False,
                server_default=sa.text("0"),
            ),
        )
    op.execute("UPDATE sales_order SET subtotal_amount = total_amount")
    op.create_check_constraint(
        "ck_sales_order_total_is_sum",
        "sales_order",
        "total_amount = subtotal_amount + shipping_amount + tax_amount",
    )

    op.create_table(
        "outbound_mail",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("to_address", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "attempts", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
    )
    op.create_index(
        "ix_outbound_mail_unsent",
        "outbound_mail",
        ["next_attempt_at"],
        postgresql_where=sa.text("sent_at IS NULL"),
    )


def downgrade() -> None:
    """Drop the outbox, the order parts and the verification stamp."""
    op.drop_index("ix_outbound_mail_unsent", table_name="outbound_mail")
    op.drop_table("outbound_mail")
    op.drop_constraint("ck_sales_order_total_is_sum", "sales_order", type_="check")
    op.drop_column("sales_order", "tax_amount")
    op.drop_column("sales_order", "shipping_amount")
    op.drop_column("sales_order", "subtotal_amount")
    op.drop_column("users", "email_verified_at")
