# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Platform flag: supports Make an offer.

`sales_venue.supports_buy_now`'s companion: `sales_venue.supports_offers`,
boolean, not null, false on every platform. A recorded term of the platform
only; ccweb's own Make an offer stays store-only. A connection's one
`settings.taxonomy_id` becomes `settings.categories`, that category for every
item kind (the owner now chooses one per kind). A downgrade drops the column
and keeps the first category as `taxonomy_id`.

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


#: A connection's one `taxonomy_id` becomes that category for every item kind.
_CATEGORIES_UP = """
UPDATE marketplace_connection
SET settings = (settings - 'taxonomy_id') || jsonb_build_object(
    'categories',
    (SELECT jsonb_object_agg(code, marketplace_connection.settings -> 'taxonomy_id')
     FROM item_kind)
)
WHERE settings -> 'taxonomy_id' IS NOT NULL
"""

#: And back: the first category chosen becomes the one `taxonomy_id`.
_CATEGORIES_DOWN = """
UPDATE marketplace_connection
SET settings = (settings - 'categories') || jsonb_build_object(
    'taxonomy_id',
    (SELECT value FROM jsonb_each(settings -> 'categories') ORDER BY key LIMIT 1)
)
WHERE jsonb_typeof(settings -> 'categories') = 'object'
  AND settings -> 'categories' <> '{}'
"""


def upgrade() -> None:
    """Add `sales_venue.supports_offers`; move each `taxonomy_id` to categories."""
    op.execute(sa.text(_CATEGORIES_UP))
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
    """Drop `sales_venue.supports_offers`; categories back to one `taxonomy_id`."""
    op.execute(sa.text(_CATEGORIES_DOWN))
    op.execute(sa.text("UPDATE marketplace_connection SET settings = settings - 'categories'"))
    op.drop_column("sales_venue", "supports_offers")
