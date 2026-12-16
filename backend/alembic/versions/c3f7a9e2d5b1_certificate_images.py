# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A certificate's images: the addresses of the holder's front and back.

`item_certification.image_front_url` and `image_back_url` hold the
full-size images the grading service's cert page links, on its own image
host. The PMG certs import fills them (docs/pmg-submission-results.md);
the item editor shows them as links. Both start empty. A downgrade drops
both columns and every address recorded in them.

Revision ID: c3f7a9e2d5b1
Revises: b8e3d5a1c7f4
Create Date: 2026-12-15 15:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f7a9e2d5b1"
down_revision: str | None = "b8e3d5a1c7f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the two address columns, empty."""
    op.add_column(
        "item_certification",
        sa.Column("image_front_url", sa.String(2000), nullable=True),
    )
    op.add_column(
        "item_certification",
        sa.Column("image_back_url", sa.String(2000), nullable=True),
    )


def downgrade() -> None:
    """Drop both columns."""
    op.drop_column("item_certification", "image_back_url")
    op.drop_column("item_certification", "image_front_url")
