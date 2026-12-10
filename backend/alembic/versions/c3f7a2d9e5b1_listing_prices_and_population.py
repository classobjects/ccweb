# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Listing prices beside the asking price, and certificate populations.

`listing.buy_now_price` (an auction's Buy It Now, above its starting bid) and
`listing.minimum_offer` (the lowest offer a fixed-price listing accepts, below
its price), each with its check; `sales_venue.supports_buy_now`, false on every
platform until the owner ticks it; and on `item_certification` the grading
service's population at grade and higher with the date they were read
(docs/specs/item-pricing-and-population-design.md). Nothing existing is
rewritten: `listing.price` keeps its meaning. A downgrade drops all of it.

Revision ID: c3f7a2d9e5b1
Revises: b8e4c2f7a1d3
Create Date: 2026-12-10 18:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f7a2d9e5b1"
down_revision: str | None = "b8e4c2f7a1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the listing prices, the platform setting and the populations."""
    op.add_column("listing", sa.Column("buy_now_price", sa.Numeric(12, 2)))
    op.add_column("listing", sa.Column("minimum_offer", sa.Numeric(12, 2)))
    op.create_check_constraint(
        "ck_listing_buy_now_price",
        "listing",
        "buy_now_price IS NULL OR "
        "(format = 'auction'::listing_format AND buy_now_price > price)",
    )
    op.create_check_constraint(
        "ck_listing_minimum_offer",
        "listing",
        "minimum_offer IS NULL OR "
        "(format = 'fixed_price'::listing_format AND minimum_offer >= 0 "
        "AND minimum_offer < price)",
    )
    op.add_column(
        "sales_venue",
        sa.Column(
            "supports_buy_now",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("item_certification", sa.Column("pop_at_grade", sa.Integer()))
    op.add_column("item_certification", sa.Column("pop_higher", sa.Integer()))
    op.add_column("item_certification", sa.Column("pop_as_of", sa.Date()))
    op.create_check_constraint(
        "ck_item_certification_pop_at_grade_non_negative",
        "item_certification",
        "pop_at_grade IS NULL OR pop_at_grade >= 0",
    )
    op.create_check_constraint(
        "ck_item_certification_pop_higher_non_negative",
        "item_certification",
        "pop_higher IS NULL OR pop_higher >= 0",
    )


def downgrade() -> None:
    """Drop the populations, the platform setting and the listing prices."""
    op.drop_column("item_certification", "pop_as_of")
    op.drop_column("item_certification", "pop_higher")
    op.drop_column("item_certification", "pop_at_grade")
    op.drop_column("sales_venue", "supports_buy_now")
    op.drop_column("listing", "minimum_offer")
    op.drop_column("listing", "buy_now_price")
