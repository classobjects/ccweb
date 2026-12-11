# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""PayPal payments: payments, refunds, disputes, saved methods, webhook events.

Five tables (`payment`, `payment_refund`, `payment_dispute`,
`saved_payment_method`, `paypal_webhook_event`), `customer.paypal_customer_id`,
`sales_order.attention`, and four more `sales_order_change_kind` values
(`payment`, `refund`, `dispute`, `attention`). A downgrade deletes the
history rows of those four kinds, so the code before this revision can read
every order's history again, then drops the tables and columns; it leaves the
four enum values, unused: PostgreSQL cannot remove a value from an enum.

Revision ID: e3b7d1a9c5f2
Revises: d9a4e6b1c8f3
Create Date: 2026-12-11 09:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e3b7d1a9c5f2"
down_revision: str | None = "d9a4e6b1c8f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_CHANGE_KINDS = ("payment", "refund", "dispute", "attention")


def _now() -> sa.TextClause:
    """The server default of every timestamp here."""
    return sa.text("now()")


def upgrade() -> None:
    """Add the payment tables, the two columns and the history kinds."""
    # ADD VALUE cannot run inside a transaction block.
    with op.get_context().autocommit_block():
        for kind in _NEW_CHANGE_KINDS:
            op.execute(
                f"ALTER TYPE sales_order_change_kind ADD VALUE IF NOT EXISTS '{kind}'"
            )

    op.add_column("customer", sa.Column("paypal_customer_id", sa.String(64)))
    op.create_unique_constraint(
        "uq_customer_paypal_customer", "customer", ["paypal_customer_id"]
    )
    op.add_column("sales_order", sa.Column("attention", sa.Text()))

    method_kind = postgresql.ENUM(
        "paypal", "venmo", "card", name="payment_method_kind", create_type=False
    )
    status = postgresql.ENUM(
        "created",
        "captured",
        "denied",
        "voided",
        name="payment_status",
        create_type=False,
    )
    source = postgresql.ENUM(
        "console", "paypal", name="payment_refund_source", create_type=False
    )
    bind = op.get_bind()
    for enum in (method_kind, status, source):
        enum.create(bind, checkfirst=True)

    op.create_table(
        "payment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "sales_order_id",
            sa.Integer(),
            sa.ForeignKey("sales_order.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("paypal_order_id", sa.String(64), nullable=False),
        sa.Column("capture_id", sa.String(64)),
        sa.Column("method", method_kind),
        sa.Column("display_hint", sa.String(64)),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", status, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=_now(),
        ),
        sa.Column("captured_at", sa.DateTime(timezone=True)),
        sa.Column("capture_pending_at", sa.DateTime(timezone=True)),
        sa.Column(
            "save_method",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "capture_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "refund_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.UniqueConstraint("paypal_order_id", name="uq_payment_paypal_order"),
        sa.UniqueConstraint("capture_id", name="uq_payment_capture"),
        sa.CheckConstraint(
            "(capture_id IS NOT NULL) = (status = 'captured')",
            name="ck_payment_capture_id_iff_captured",
        ),
    )
    op.create_index("ix_payment_sales_order_id", "payment", ["sales_order_id"])

    op.create_table(
        "payment_refund",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "payment_id",
            sa.Integer(),
            sa.ForeignKey("payment.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("paypal_refund_id", sa.String(64), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("source", source, nullable=False),
        sa.Column(
            "refunded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=_now(),
        ),
        sa.Column(
            "refunded_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.UniqueConstraint(
            "paypal_refund_id", name="uq_payment_refund_paypal_refund"
        ),
        sa.CheckConstraint("amount > 0", name="ck_payment_refund_amount_positive"),
    )
    op.create_index("ix_payment_refund_payment_id", "payment_refund", ["payment_id"])

    op.create_table(
        "payment_dispute",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "payment_id",
            sa.Integer(),
            sa.ForeignKey("payment.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("paypal_dispute_id", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=_now(),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "paypal_dispute_id", name="uq_payment_dispute_paypal_dispute"
        ),
    )
    op.create_index("ix_payment_dispute_payment_id", "payment_dispute", ["payment_id"])

    op.create_table(
        "saved_payment_method",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customer.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("paypal_token_id", sa.String(64), nullable=False),
        sa.Column("kind", method_kind, nullable=False),
        sa.Column("display_hint", sa.String(255), nullable=False),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=_now(),
        ),
        sa.UniqueConstraint("paypal_token_id", name="uq_saved_payment_method_token"),
    )
    op.create_index(
        "ix_saved_payment_method_customer_id", "saved_payment_method", ["customer_id"]
    )
    op.create_index(
        "uq_saved_payment_method_default",
        "saved_payment_method",
        ["customer_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )

    op.create_table(
        "paypal_webhook_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("resource_id", sa.String(64)),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=_now(),
        ),
        sa.UniqueConstraint("event_id", name="uq_paypal_webhook_event_event"),
    )


def downgrade() -> None:
    """Delete the history rows of the four new kinds, then drop the tables and columns.

    The rows go first: the code before this revision maps
    `sales_order_change.change` to an enum without those four values, and one
    such row would make every read of that order's history fail. The four
    `sales_order_change_kind` values themselves stay, unused: PostgreSQL
    cannot remove a value from an enum.
    """
    kinds = ", ".join(f"'{kind}'" for kind in _NEW_CHANGE_KINDS)
    op.execute(f"DELETE FROM sales_order_change WHERE change IN ({kinds})")
    op.drop_table("paypal_webhook_event")
    op.drop_table("saved_payment_method")
    op.drop_table("payment_dispute")
    op.drop_table("payment_refund")
    op.drop_table("payment")
    for name in ("payment_refund_source", "payment_status", "payment_method_kind"):
        op.execute(f"DROP TYPE {name}")
    op.drop_column("sales_order", "attention")
    op.drop_constraint("uq_customer_paypal_customer", "customer", type_="unique")
    op.drop_column("customer", "paypal_customer_id")
