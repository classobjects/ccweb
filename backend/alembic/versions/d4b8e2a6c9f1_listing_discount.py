# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Listings: a discount price in the store, for a run of days.

Three nullable columns on `listing`: `discount_price` (`numeric(12,2)`) and
`discount_starts` and `discount_ends` (dates, both inclusive), with
`ck_listing_discount` holding the rules a row can see
(docs/specs/item-pricing-and-population-design.md, *Discounted price*).
Every existing listing holds none of them.

Revision ID: d4b8e2a6c9f1
Revises: c6a9e3f1d5b7
Create Date: 2026-12-13 10:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8e2a6c9f1"
down_revision: str | None = "c6a9e3f1d5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_listing_discount"


def upgrade() -> None:
    """Add the three columns and the discount's check."""
    op.add_column("listing", sa.Column("discount_price", sa.Numeric(12, 2)))
    op.add_column("listing", sa.Column("discount_starts", sa.Date()))
    op.add_column("listing", sa.Column("discount_ends", sa.Date()))
    op.create_check_constraint(
        _CHECK,
        "listing",
        "(discount_price IS NULL AND discount_starts IS NULL "
        "AND discount_ends IS NULL) OR "
        "(discount_price IS NOT NULL "
        "AND format = 'fixed_price'::listing_format AND discount_price > 0 "
        "AND discount_price < price "
        "AND (discount_starts IS NULL OR discount_ends IS NULL "
        "OR discount_starts <= discount_ends) "
        "AND (minimum_offer IS NULL OR minimum_offer < discount_price))",
    )


def downgrade() -> None:
    """Drop the check, then the three columns and what they held."""
    op.drop_constraint(_CHECK, "listing", type_="check")
    op.drop_column("listing", "discount_ends")
    op.drop_column("listing", "discount_starts")
    op.drop_column("listing", "discount_price")
