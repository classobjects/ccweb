# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Orders and offer steps: the insurance within the shipping charged.

`sales_order.insurance_amount` and `buyer_offer_step.insurance` hold how much
of the shipping is insurance. Every existing row starts at zero, which is
what it was charged. A check keeps each between zero and its shipping.

Revision ID: d5b8e2a4c7f6
Revises: c3a7e5f9d2b4
Create Date: 2026-12-23 11:30:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5b8e2a4c7f6"
down_revision: str | None = "c3a7e5f9d2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add both columns at zero, each with its check."""
    op.add_column(
        "sales_order",
        sa.Column(
            "insurance_amount",
            sa.Numeric(12, 2),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_sales_order_insurance_in_shipping",
        "sales_order",
        "insurance_amount >= 0 AND insurance_amount <= shipping_amount",
    )
    op.add_column(
        "buyer_offer_step",
        sa.Column(
            "insurance",
            sa.Numeric(12, 2),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_buyer_offer_step_insurance_in_shipping",
        "buyer_offer_step",
        "insurance >= 0 AND insurance <= shipping",
    )


def downgrade() -> None:
    """Drop both checks and both columns; the shipping still holds the whole."""
    op.drop_constraint(
        "ck_buyer_offer_step_insurance_in_shipping", "buyer_offer_step", type_="check"
    )
    op.drop_column("buyer_offer_step", "insurance")
    op.drop_constraint(
        "ck_sales_order_insurance_in_shipping", "sales_order", type_="check"
    )
    op.drop_column("sales_order", "insurance_amount")
