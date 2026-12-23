# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace connections and the orders ccweb has seen on them.

A `MarketplaceConnection` is the owner's link from one `SalesVenue` to the
platform's own account (Etsy or eBay): whether ccweb talks to it, the shop it
found, the sealed tokens (`app.marketplaces.sealing`) and how far its order
check has read. A `MarketplaceOrder` is one order the platform reported, kept
so each is acted on once and so the owner sees those that need a look.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, VersionedMixin

if TYPE_CHECKING:  # relationship targets only, as in `sales`.
    from .sales import Listing, SalesOrder, SalesVenue

__all__ = ["MarketplaceConnection", "MarketplaceOrder"]


class MarketplaceConnection(VersionedMixin, TimestampMixin, Base):
    """The link from one sales venue to its account on a marketplace."""

    __tablename__ = "marketplace_connection"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: One connection per venue.
    sales_venue_id: Mapped[int] = mapped_column(
        ForeignKey("sales_venue.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    #: The marketplace: a key of `app.marketplaces.providers.PROVIDERS`.
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Whether ccweb sends listings and reads orders; off until the owner
    #: turns it on.
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    shop_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shop_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: Sealed with `app.marketplaces.sealing`; never stored or shown in clear.
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: True while there is no usable authorization: before the first sign-in
    #: and after the platform refuses the refresh token. `active_history`
    #: keeps the value it had, so the change to signed out is seen
    #: (`app.marketplaces.notices`) even when it was expired before the write.
    signed_out: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"), active_history=True
    )
    #: Provider choices the owner makes (shipping profile, taxonomy, ...).
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    #: Orders up to this moment have been read; the next check starts here.
    orders_checked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    sales_venue: Mapped[SalesVenue] = relationship()


class MarketplaceOrder(TimestampMixin, Base):
    """One order a marketplace reported, kept once however often it is read."""

    __tablename__ = "marketplace_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    connection_id: Mapped[int] = mapped_column(
        ForeignKey("marketplace_connection.id", ondelete="RESTRICT"),
        nullable=False,
    )
    #: The platform's own order number.
    external_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    external_status: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The listing the order was for, when ccweb knows it.
    listing_id: Mapped[int | None] = mapped_column(
        ForeignKey("listing.id", ondelete="SET NULL"), nullable=True
    )
    #: The ccweb order recorded for it, once there is one.
    sales_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("sales_order.id", ondelete="SET NULL"), nullable=True
    )
    #: The tax the marketplace collected on the sale.
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: Set when the order could not be matched or recorded without the owner.
    needs_attention: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: When the owner dismissed the attention flag.
    dismissed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: When the owner first saw it.
    seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    connection: Mapped[MarketplaceConnection] = relationship()
    listing: Mapped[Listing | None] = relationship()
    sales_order: Mapped[SalesOrder | None] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "connection_id",
            "external_order_id",
            name="uq_marketplace_order_connection_external",
        ),
    )
