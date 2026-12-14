# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Buyer offers: two tables, a listing flag, a message's third subject.

`buyer_offer` and `buyer_offer_step` (the enum `buyer_offer_status`),
`listing.accepts_offers` with `ck_listing_accepts_offers`,
`message.buyer_offer_id`, which widens `ck_message_one_subject` to the three
things a message may be about, and the order history kind `offer` (an order
placed by accepting an offer), and `payment.paypal_token_id`, the vault
token an accepted offer's charge was sent with. A downgrade drops the offers and their steps,
and the `offer` history rows: the code before this revision has no place to
read them. The enum value itself stays, unused: PostgreSQL cannot remove one.

Revision ID: e5c1a7d3b9f2
Revises: d4b8e2a6c9f1
Create Date: 2026-12-13 14:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5c1a7d3b9f2"
down_revision: str | None = "d4b8e2a6c9f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = postgresql.ENUM(
    "open",
    "accepted",
    "declined",
    "expired",
    "withdrawn",
    name="buyer_offer_status",
    create_type=False,
)
_ONE_SUBJECT = "ck_message_one_subject"


def upgrade() -> None:
    """Create the enum and tables, the listing flag and the wider message check."""
    # ADD VALUE cannot run inside a transaction block.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE sales_order_change_kind ADD VALUE IF NOT EXISTS 'offer'")
    _STATUS.create(op.get_bind(), checkfirst=False)

    op.create_table(
        "buyer_offer",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "listing_id",
            sa.Integer(),
            sa.ForeignKey("listing.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customer.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("ended_reason", sa.String(255)),
        sa.Column(
            "sales_order_id",
            sa.Integer(),
            sa.ForeignKey("sales_order.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "charge_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_index("ix_buyer_offer_status", "buyer_offer", ["status"])
    op.create_index(
        "uq_buyer_offer_open",
        "buyer_offer",
        ["listing_id", "customer_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'::buyer_offer_status"),
    )

    op.create_table(
        "buyer_offer_step",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "buyer_offer_id",
            sa.Integer(),
            sa.ForeignKey("buyer_offer.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_owner", sa.Boolean(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False),
        sa.Column("shipping", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax", sa.Numeric(12, 2), nullable=False),
        sa.Column("total", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "shipping_address_id",
            sa.Integer(),
            sa.ForeignKey("address.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "made_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.CheckConstraint("amount > 0", name="ck_buyer_offer_step_amount_positive"),
    )
    op.create_index(
        "ix_buyer_offer_step_buyer_offer_id", "buyer_offer_step", ["buyer_offer_id"]
    )

    op.add_column(
        "listing",
        sa.Column(
            "accepts_offers",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.create_check_constraint(
        "ck_listing_accepts_offers",
        "listing",
        "NOT accepts_offers OR format = 'fixed_price'::listing_format",
    )

    op.add_column(
        "message",
        sa.Column(
            "buyer_offer_id",
            sa.Integer(),
            sa.ForeignKey("buyer_offer.id", ondelete="SET NULL"),
        ),
    )
    op.drop_constraint(_ONE_SUBJECT, "message", type_="check")
    op.create_check_constraint(
        _ONE_SUBJECT,
        "message",
        "num_nonnulls(listing_id, sales_order_id, buyer_offer_id) <= 1",
    )

    # The vault token an accepted offer's charge was sent with.
    op.add_column("payment", sa.Column("paypal_token_id", sa.String(64)))


def downgrade() -> None:
    """Undo `upgrade`, offers and their steps with it, and `offer` history rows."""
    op.execute("DELETE FROM sales_order_change WHERE change = 'offer'")
    op.drop_column("payment", "paypal_token_id")
    op.drop_constraint(_ONE_SUBJECT, "message", type_="check")
    op.create_check_constraint(
        _ONE_SUBJECT, "message", "num_nonnulls(listing_id, sales_order_id) <= 1"
    )
    op.drop_column("message", "buyer_offer_id")
    op.drop_constraint("ck_listing_accepts_offers", "listing", type_="check")
    op.drop_column("listing", "accepts_offers")
    op.drop_table("buyer_offer_step")
    op.drop_table("buyer_offer")
    _STATUS.drop(op.get_bind(), checkfirst=False)
