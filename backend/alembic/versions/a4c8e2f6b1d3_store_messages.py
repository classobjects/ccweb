# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Store messages: conversations, messages and blocked buyers.

Two tables (`conversation`, `message`) and `customer.blocked_at`. A downgrade
drops all three, messages included: the code before this revision has no
place to read them.

Revision ID: a4c8e2f6b1d3
Revises: e3b7d1a9c5f2
Create Date: 2026-12-11 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4c8e2f6b1d3"
down_revision: str | None = "e3b7d1a9c5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the two tables and the blocked column."""
    op.add_column(
        "customer", sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "conversation",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customer.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("last_message_at", sa.DateTime(timezone=True)),
        sa.Column("buyer_read_to", sa.Integer()),
        sa.Column("owner_read_to", sa.Integer()),
        sa.UniqueConstraint("customer_id", name="uq_conversation_customer"),
    )
    op.create_index(
        "ix_conversation_last_message_at", "conversation", ["last_message_at"]
    )

    op.create_table(
        "message",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Integer(),
            sa.ForeignKey("conversation.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_owner", sa.Boolean(), nullable=False),
        sa.Column(
            "sent_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "listing_id",
            sa.Integer(),
            sa.ForeignKey("listing.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "sales_order_id",
            sa.Integer(),
            sa.ForeignKey("sales_order.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "char_length(body) BETWEEN 1 AND 4000", name="ck_message_body_length"
        ),
        sa.CheckConstraint(
            "num_nonnulls(listing_id, sales_order_id) <= 1",
            name="ck_message_one_subject",
        ),
    )
    op.create_index(
        "ix_message_conversation_id_id", "message", ["conversation_id", "id"]
    )


def downgrade() -> None:
    """Drop the tables and the column, messages with them."""
    op.drop_table("message")
    op.drop_table("conversation")
    op.drop_column("customer", "blocked_at")
