# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The store's page of an item: a store title and a sales description.

`inventory_item.store_title` is the heading the store shows an item by when
the owner wants other wording than its description; `sales_description` is
the formatted text under it (docs/specs/store-item-page-design.md). Both
start empty. `public_catalog` is rebuilt to name an item the way the store
API does and to carry the sales description in place of the description,
which is now the heading's fallback. A downgrade drops both columns and
everything written in them.

Revision ID: b8e3d5a1c7f4
Revises: f9d2a6c4b8e1
Create Date: 2026-12-15 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8e3d5a1c7f4"
down_revision: str | None = "f9d2a6c4b8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: `public_catalog` as this revision leaves it: frozen here, because
#: `app.models.views` moves on with later revisions.
_NEW_VIEW = """
CREATE VIEW public_catalog AS
SELECT
    l.id                AS listing_id,
    l.price             AS listing_price,
    cur.code            AS listing_currency,
    l.quantity_available,
    l.listed_at,
    COALESCE(
        NULLIF(l.title, ''), NULLIF(i.store_title, ''),
        NULLIF(i.description, ''), i.source_title
    )                   AS title,
    i.sales_description,
    k.code              AS item_kind,
    d.label             AS denomination_label,
    c.label             AS country,
    i.year_start,
    i.year_end,
    grade_display(
        stk.prefix, stk.suffix, g.numeric_value, g.is_plus, g.label,
        gsc.code = 'sheldon'
    ) AS grade,
    gs.code             AS grading_service,
    bf.label            AS bullion_form,
    mt.code             AS metal,
    i.fineness,
    i.gross_weight_ozt,
    i.fine_weight_ozt
FROM listing l
JOIN inventory_item i     ON i.id = l.inventory_item_id
JOIN item_kind k          ON k.id = i.item_kind_id
JOIN currency cur         ON cur.id = l.currency_id
JOIN sales_venue sv       ON sv.id = l.sales_venue_id
LEFT JOIN denomination d  ON d.id  = i.denomination_id
LEFT JOIN country c       ON c.id  = i.country_id
LEFT JOIN grade g         ON g.id  = i.grade_id
LEFT JOIN grade_scale gsc ON gsc.id = g.grade_scale_id
LEFT JOIN strike_type stk ON stk.id = i.strike_type_id
LEFT JOIN grading_service gs ON gs.id = i.grading_service_id
LEFT JOIN bullion_form bf ON bf.id = i.bullion_form_id
LEFT JOIN metal mt        ON mt.id = i.metal_id
WHERE l.is_active
  AND sv.is_own_store
  AND l.format = 'fixed_price'
  AND l.quantity_available > 0
  AND i.split_at IS NULL
  AND i.deleted_at IS NULL
"""

#: `public_catalog` as the revision before this one left it.
_OLD_VIEW = """
CREATE VIEW public_catalog AS
SELECT
    l.id                AS listing_id,
    l.price             AS listing_price,
    cur.code            AS listing_currency,
    l.quantity_available,
    l.listed_at,
    COALESCE(NULLIF(l.title, ''), i.source_title)      AS title,
    COALESCE(NULLIF(l.description, ''), i.description) AS description,
    k.code              AS item_kind,
    d.label             AS denomination_label,
    c.label             AS country,
    i.year_start,
    i.year_end,
    grade_display(
        stk.prefix, stk.suffix, g.numeric_value, g.is_plus, g.label,
        gsc.code = 'sheldon'
    ) AS grade,
    gs.code             AS grading_service,
    bf.label            AS bullion_form,
    mt.code             AS metal,
    i.fineness,
    i.gross_weight_ozt,
    i.fine_weight_ozt
FROM listing l
JOIN inventory_item i     ON i.id = l.inventory_item_id
JOIN item_kind k          ON k.id = i.item_kind_id
JOIN currency cur         ON cur.id = l.currency_id
JOIN sales_venue sv       ON sv.id = l.sales_venue_id
LEFT JOIN denomination d  ON d.id  = i.denomination_id
LEFT JOIN country c       ON c.id  = i.country_id
LEFT JOIN grade g         ON g.id  = i.grade_id
LEFT JOIN grade_scale gsc ON gsc.id = g.grade_scale_id
LEFT JOIN strike_type stk ON stk.id = i.strike_type_id
LEFT JOIN grading_service gs ON gs.id = i.grading_service_id
LEFT JOIN bullion_form bf ON bf.id = i.bullion_form_id
LEFT JOIN metal mt        ON mt.id = i.metal_id
WHERE l.is_active
  AND sv.is_own_store
  AND l.format = 'fixed_price'
  AND l.quantity_available > 0
  AND i.split_at IS NULL
  AND i.deleted_at IS NULL
"""


def upgrade() -> None:
    """Add the two columns and rebuild the public catalog view over them."""
    op.add_column(
        "inventory_item",
        sa.Column(
            "store_title",
            sa.String(500),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column(
        "inventory_item",
        sa.Column(
            "sales_description",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.execute("DROP VIEW public_catalog")
    op.execute(_NEW_VIEW)


def downgrade() -> None:
    """The view as it was, then drop both columns."""
    op.execute("DROP VIEW public_catalog")
    op.execute(_OLD_VIEW)
    op.drop_column("inventory_item", "sales_description")
    op.drop_column("inventory_item", "store_title")
