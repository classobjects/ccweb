# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace listings: connections, orders, end reason, sync state, claims per platform.

`marketplace_connection` and `marketplace_order`; on `listing`, `end_reason`
(why it ended) and `sync_state`, `sync_error`, `synced_at` (what a platform
holds of it); on `offer_claim`, `sales_venue_id`, filled from the claim's
listing, with `uq_offer_claim_active` (one active claim per item) replaced by
`uq_offer_claim_active_venue` (one per item per platform). Every listing that
already ended gets an `end_reason` from its last history note
(`backfill_end_reason`). A downgrade drops the new tables and columns, and
refuses, on the old index, an item that two platforms hold at once.

Revision ID: a7c3e9d1f5b2
Revises: e4b9c2d7f1a3
Create Date: 2026-12-20 10:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection

revision: str = "a7c3e9d1f5b2"
down_revision: str | None = "e4b9c2d7f1a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_END_REASON = postgresql.ENUM(
    "sold", "withdrawn", name="listing_end_reason", create_type=False
)
_SYNC_STATE = postgresql.ENUM(
    "ok", "pending", "failed", name="listing_sync_state", create_type=False
)

#: An ended listing's last history note says how it ended: `end_offer` writes
#: "sold" or "withdrawn" (or its caller's own note), and settling a sale
#: elsewhere writes "ended: sold through listing #N" on the others.
_BACKFILL_END_REASON = """
UPDATE listing SET end_reason = (
    CASE WHEN (
        SELECT h.note FROM listing_status_history h
        WHERE h.listing_id = listing.id
        ORDER BY h.changed_at DESC, h.id DESC
        LIMIT 1
    ) LIKE ANY (ARRAY['sold%', 'ended: sold through%'])
    THEN 'sold' ELSE 'withdrawn' END
)::listing_end_reason
WHERE status = 'ended'::listing_status
"""


def backfill_end_reason(connection: Connection) -> None:
    """Set `end_reason` on every ended listing; one still on offer stays null.

    `sold` where the listing's last history note starts with "sold" or
    "ended: sold through", `withdrawn` otherwise (a listing with no history
    included).
    """
    connection.execute(sa.text(_BACKFILL_END_REASON))


def upgrade() -> None:
    """Create the enums, tables and columns, move the claim index, backfill."""
    bind = op.get_bind()
    _END_REASON.create(bind, checkfirst=False)
    _SYNC_STATE.create(bind, checkfirst=False)

    op.add_column("listing", sa.Column("end_reason", _END_REASON, nullable=True))
    op.add_column("listing", sa.Column("sync_state", _SYNC_STATE, nullable=True))
    op.add_column("listing", sa.Column("sync_error", sa.Text(), nullable=True))
    op.add_column(
        "listing",
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    backfill_end_reason(bind)

    op.create_table(
        "marketplace_connection",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "sales_venue_id",
            sa.Integer(),
            sa.ForeignKey("sales_venue.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("shop_id", sa.String(64)),
        sa.Column("shop_name", sa.String(255)),
        sa.Column("refresh_token_enc", sa.Text()),
        sa.Column("access_token_enc", sa.Text()),
        sa.Column("access_expires_at", sa.DateTime(timezone=True)),
        sa.Column(
            "signed_out",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "settings",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("orders_checked_until", sa.DateTime(timezone=True)),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("sales_venue_id"),
    )

    op.create_table(
        "marketplace_order",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "connection_id",
            sa.Integer(),
            sa.ForeignKey("marketplace_connection.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("external_order_id", sa.String(64), nullable=False),
        sa.Column("external_status", sa.String(32), nullable=False),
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
        sa.Column("tax_amount", sa.Numeric(12, 2)),
        sa.Column(
            "needs_attention",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("note", sa.Text()),
        sa.Column("dismissed_at", sa.DateTime(timezone=True)),
        sa.Column("seen_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "connection_id",
            "external_order_id",
            name="uq_marketplace_order_connection_external",
        ),
    )

    op.add_column("offer_claim", sa.Column("sales_venue_id", sa.Integer()))
    op.execute(
        "UPDATE offer_claim SET sales_venue_id = listing.sales_venue_id "
        "FROM listing WHERE listing.id = offer_claim.listing_id"
    )
    op.alter_column("offer_claim", "sales_venue_id", nullable=False)
    op.create_foreign_key(
        "offer_claim_sales_venue_id_fkey",
        "offer_claim",
        "sales_venue",
        ["sales_venue_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_index("uq_offer_claim_active", table_name="offer_claim")
    op.create_index(
        "uq_offer_claim_active_venue",
        "offer_claim",
        ["inventory_item_id", "sales_venue_id"],
        unique=True,
        postgresql_where=sa.text("state = 'active'"),
    )


def downgrade() -> None:
    """Undo `upgrade`; the orders, connections and end reasons are lost.

    Restoring one active claim per item fails, loudly, while two platforms
    hold the same item: end one of those listings first.
    """
    op.drop_index("uq_offer_claim_active_venue", table_name="offer_claim")
    op.create_index(
        "uq_offer_claim_active",
        "offer_claim",
        ["inventory_item_id"],
        unique=True,
        postgresql_where=sa.text("state = 'active'"),
    )
    op.drop_constraint("offer_claim_sales_venue_id_fkey", "offer_claim", type_="foreignkey")
    op.drop_column("offer_claim", "sales_venue_id")

    op.drop_table("marketplace_order")
    op.drop_table("marketplace_connection")

    op.drop_column("listing", "synced_at")
    op.drop_column("listing", "sync_error")
    op.drop_column("listing", "sync_state")
    op.drop_column("listing", "end_reason")
    bind = op.get_bind()
    _SYNC_STATE.drop(bind, checkfirst=False)
    _END_REASON.drop(bind, checkfirst=False)
