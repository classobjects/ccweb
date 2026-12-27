# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Sales: listings, customers, orders and shipments.

`sales_order_item` references `listing`, which references `inventory_item` -- a
single foreign key chain to either a coin or a banknote. That chain is what
keeping one inventory table buys; with split coin/currency tables every order
line would need two nullable foreign keys and a constraint saying exactly one
is set.

**Naming note.** These are `sales_order` and `sales_order_item`, not `order`
and `order_item`: `order` is a reserved word in SQL, so every reference to it
in a view or a hand-written query would need quoting.
"""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import (
    Base,
    ReferenceMixin,
    TimestampMixin,
    VersionedMixin,
    enum_column,
    utcnow,
)

if TYPE_CHECKING:  # relationship targets only -- importing them at
    # runtime would make core and sales import each other in a cycle.
    from .auctions import AuctionLot
    from .core import InventoryItem, Vendor
    from .images import Image
    from .reference import Currency, SalesVenueKind
    from .scaffold import User

__all__ = [
    "Address",
    "AddressKind",
    "BuyerOffer",
    "BuyerOfferStatus",
    "BuyerOfferStep",
    "ClaimState",
    "Conversation",
    "Customer",
    "Listing",
    "ListingEndReason",
    "ListingFormat",
    "ListingStatus",
    "ListingStatusHistory",
    "ListingSyncState",
    "Message",
    "OfferClaim",
    "Payment",
    "PaymentDispute",
    "PaymentMethodKind",
    "PaymentRefund",
    "PaymentRefundSource",
    "PaymentStatus",
    "PaypalWebhookEvent",
    "SalesFeeKind",
    "SalesLot",
    "SalesLotImage",
    "SalesLotItem",
    "SalesLotStatus",
    "SalesOrder",
    "SalesOrderChange",
    "SalesOrderChangeKind",
    "SalesOrderFee",
    "SalesOrderItem",
    "SalesOrderItemShare",
    "SalesVenue",
    "SavedPaymentMethod",
    "Shipment",
]


# SQLAlchemy cascade: delete the children with the parent, and delete
# any child removed from the collection.
_CASCADE_ALL_DELETE_ORPHAN = "all, delete-orphan"

# Foreign-key targets stay strings so SQLAlchemy resolves them at
# mapper-configuration time; a column object would force an import
# between model modules.
_FK_INVENTORY_ITEM = "inventory_item.id"
_FK_SALES_VENUE = "sales_venue.id"
_FK_LISTING = "listing.id"
_FK_SALES_ORDER = "sales_order.id"
_FK_USERS = "users.id"

_ON_DELETE_SET_NULL = "SET NULL"


class AddressKind(enum.StrEnum):
    """What an address is for. A customer may have one of each."""

    shipping = "shipping"
    billing = "billing"


class SalesOrderChangeKind(enum.StrEnum):
    """What one row of an order's history records."""

    placed = "placed"
    line_added = "line_added"
    line_removed = "line_removed"
    quantity = "quantity"
    unit_price = "unit_price"
    customer = "customer"
    notes = "notes"
    status = "status"
    total = "total"
    payment = "payment"
    refund = "refund"
    dispute = "dispute"
    attention = "attention"
    #: The order was placed by accepting a buyer's offer: at what, and by whom.
    offer = "offer"


class PaymentMethodKind(enum.StrEnum):
    """How a buyer paid: a PayPal balance, Venmo, or a card."""

    paypal = "paypal"
    venmo = "venmo"
    card = "card"


class PaymentStatus(enum.StrEnum):
    """Where a payment stands: made out, taken, refused, or abandoned."""

    created = "created"
    captured = "captured"
    denied = "denied"
    voided = "voided"


class PaymentRefundSource(enum.StrEnum):
    """Where a refund was made: in this console, or on PayPal's own site."""

    console = "console"
    paypal = "paypal"


class ListingFormat(enum.StrEnum):
    """How a listing sells: at a fixed price, or to the highest bidder."""

    fixed_price = "fixed_price"
    auction = "auction"


class ListingStatus(enum.StrEnum):
    """Whether a listing is on offer now.

    `paused` is a store listing set aside while its item is offered
    elsewhere; it resumes when that offer ends unsold (selling design).
    """

    active = "active"
    paused = "paused"
    ended = "ended"


class ListingEndReason(enum.StrEnum):
    """Why an ended listing ended: it sold, or it was taken down unsold."""

    sold = "sold"
    withdrawn = "withdrawn"


class ListingSyncState(enum.StrEnum):
    """Where a listing ccweb sends to a marketplace stands with that platform.

    Null on a listing ccweb does not send (the store, a hand-entered eBay
    listing); `ok` once the platform has what ccweb holds, `pending` while a
    change waits to be sent, `failed` when the last send was refused.
    """

    ok = "ok"
    pending = "pending"
    failed = "failed"


class ClaimState(enum.StrEnum):
    """Whether a claim currently holds its item off every other platform.

    `paused` is a store listing set aside while the item is offered
    elsewhere: it keeps the listing and its price, and resumes when that
    offer ends unsold. Only an `active` claim reserves the item, which is
    what the partial unique index below enforces.
    """

    active = "active"
    paused = "paused"
    released = "released"


class BuyerOfferStatus(enum.StrEnum):
    """Where a buyer's offer on a store listing stands.

    `open` is the only live state: a step is waiting on one side. Every
    other state ends the offer and sets `ended_at`.
    """

    open = "open"
    accepted = "accepted"
    declined = "declined"
    expired = "expired"
    withdrawn = "withdrawn"


class SalesVenue(VersionedMixin, TimestampMixin, Base):
    """A platform the business sells through: the web store, eBay, an auction house.

    The owner's own accounts, not shipped reference data -- another
    installation sells elsewhere. `vendor_id` links the platform to the
    purchase source of the same name, so eBay is one partner whether buying
    or selling. The default fees are for estimates only; a sale records what
    was actually charged.
    """

    __tablename__ = "sales_venue"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Machine-facing and immutable, like a reference code.
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sales_venue_kind_id: Mapped[int] = mapped_column(
        ForeignKey("sales_venue_kind.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    #: True on exactly one row, the web store; a partial unique index says so.
    is_own_store: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    vendor_id: Mapped[int | None] = mapped_column(
        ForeignKey("vendor.id", ondelete="RESTRICT"), nullable=True
    )
    #: The owner's username or seller id on the platform.
    account_handle: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: e.g. https://www.ebay.com/itm/{external_id}
    listing_url_template: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: Fractions: 0.1325 is 13.25%.
    commission_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(6, 4), nullable=True
    )
    processing_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(6, 4), nullable=True
    )
    processing_fixed: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    listing_fee: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: When the default fees were read from the platform.
    terms_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    #: Whether an auction here can carry a Buy It Now price
    #: (`app.listing_prices`). Set by the owner on the Platforms page.
    supports_buy_now: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    #: Whether the platform lets a buyer make an offer. A recorded term of
    #: the platform only; ccweb's own Make an offer stays store-only.
    supports_offers: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    kind: Mapped[SalesVenueKind] = relationship()
    vendor: Mapped[Vendor | None] = relationship()

    __table_args__ = (
        UniqueConstraint("code", name="uq_sales_venue_code"),
        UniqueConstraint("vendor_id", name="uq_sales_venue_vendor"),
        Index(
            "uq_sales_venue_own_store",
            "is_own_store",
            unique=True,
            postgresql_where=text("is_own_store"),
        ),
        CheckConstraint(
            "commission_rate >= 0 AND commission_rate <= 1",
            name="ck_sales_venue_commission_rate",
        ),
        CheckConstraint(
            "processing_rate >= 0 AND processing_rate <= 1",
            name="ck_sales_venue_processing_rate",
        ),
        CheckConstraint(
            "processing_fixed >= 0", name="ck_sales_venue_processing_fixed"
        ),
        CheckConstraint("listing_fee >= 0", name="ck_sales_venue_listing_fee"),
    )


class Listing(VersionedMixin, TimestampMixin, Base):
    """What is offered for sale, and at what price.

    Separate from `inventory_item` because an item may be listed, delisted and
    relisted at different prices, and because the public catalog must be able
    to expose a listing without exposing the item behind it.

    Relisting the same item or lot is always a **new** `Listing` row
    (`offering_writes.offer`), never a reuse of the ended one, and `ended_at`
    has exactly one writer (`offering_writes._end`), which sets it once. The
    timeline across those rows -- every offer, pause, resumption and ending,
    and whether an ending was a sale or a withdrawal -- is
    `ListingStatusHistory`, written in the same flush as each change.
    """

    __tablename__ = "listing"

    # Optimistic concurrency (`VersionedMixin`). The order path decrements
    # `quantity_available` under a row lock it has just re-read, so its own
    # UPDATE never meets a stale version and a buyer is never told to try
    # again. That decrement does move the version, so a listing form opened
    # before a sale is refused (409) when saved after it.

    id: Mapped[int] = mapped_column(primary_key=True)
    inventory_item_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    #: Exactly one of this and `inventory_item_id` is set -- see
    #: `ck_listing_item_xor_lot`. A lot listing offers the group, and its
    #: members are reached through `sales_lot_item`.
    sales_lot_id: Mapped[int | None] = mapped_column(
        ForeignKey("sales_lot.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    #: What is asked on a fixed-price listing; the starting bid on an auction.
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    #: An auction's Buy It Now, which ends it at once; null when bid-only.
    #: Above `price` (`app.listing_prices`, `ck_listing_buy_now_price`).
    buy_now_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: The lowest offer a fixed-price listing accepts, below its `price`,
    #: which may be set high to invite offers (`ck_listing_minimum_offer`).
    minimum_offer: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: A sale price, on a fixed-price listing in the owner's own store only:
    #: above zero and below `price`, and above any `minimum_offer`
    #: (`app.listing_prices`, `ck_listing_discount`). The store sells at it on
    #: the days it runs (`listing_prices.price_in_effect`).
    discount_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    #: The sale's first day, a whole local day, inclusive; null is on sale
    #: now. Never set without `discount_price`.
    discount_starts: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: The sale's last day, inclusive and not before `discount_starts`; null
    #: is until the discount is taken off.
    discount_ends: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: Whether the store takes buyers' offers on this listing; fixed-price
    #: only (`ck_listing_accepts_offers`).
    accepts_offers: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    currency_id: Mapped[int] = mapped_column(
        ForeignKey("currency.id", ondelete="RESTRICT"), nullable=False
    )
    #: Units available. Normally 1, but a lot may be broken up for sale.
    quantity_available: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    sales_venue_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_VENUE, ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    format: Mapped[ListingFormat] = mapped_column(
        enum_column(ListingFormat, "listing_format"),
        default=ListingFormat.fixed_price,
        nullable=False,
    )
    #: Written only by `offering_writes`; see ListingStatus.
    status: Mapped[ListingStatus] = mapped_column(
        enum_column(ListingStatus, "listing_status"),
        default=ListingStatus.active,
        nullable=False,
    )
    #: Generated from `status`, for the readers that ask only whether a
    #: listing is on offer -- checkout, the public catalog, the for-sale
    #: warning. It cannot be written; set `status`.
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        Computed("status = 'active'::listing_status", persisted=True),
        nullable=False,
    )
    #: The platform's own listing number, and its page.
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    #: The offer this store listing was set aside for, so settling that offer
    #: knows which listings to resume. Null unless `status` is `paused`.
    paused_by_listing_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="RESTRICT"), nullable=True
    )
    title: Mapped[str] = mapped_column(
        String(500), default="", server_default=text("''"), nullable=False
    )
    description: Mapped[str] = mapped_column(
        Text, default="", server_default=text("''"), nullable=False
    )
    listed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Why it ended; null while it is on offer or paused.
    end_reason: Mapped[ListingEndReason | None] = mapped_column(
        enum_column(ListingEndReason, "listing_end_reason"), nullable=True
    )
    #: Whether the platform has what ccweb holds; null on a listing ccweb
    #: does not send to a marketplace.
    sync_state: Mapped[ListingSyncState | None] = mapped_column(
        enum_column(ListingSyncState, "listing_sync_state"), nullable=True
    )
    #: What the platform refused, when `sync_state` is `failed`.
    sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: When the platform last accepted a send.
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    inventory_item: Mapped[InventoryItem | None] = relationship(
        back_populates="listings"
    )
    sales_lot: Mapped[SalesLot | None] = relationship()
    currency: Mapped[Currency] = relationship()
    sales_venue: Mapped[SalesVenue] = relationship()
    paused_by: Mapped[Listing | None] = relationship(
        remote_side=lambda: [Listing.id],
        foreign_keys=lambda: [Listing.paused_by_listing_id],
    )
    #: The auction lot this listing is, if any (`uq_auction_lot_listing_id`).
    #: Read-only: `app.auctions` adds and removes `auction_lot` rows, and
    #: `routers.auctions` edits a lot's number and reserve.
    auction_lot: Mapped[AuctionLot | None] = relationship(viewonly=True)

    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_listing_price_non_negative"),
        CheckConstraint(
            "quantity_available >= 0", name="ck_listing_quantity_non_negative"
        ),
        CheckConstraint(
            "(inventory_item_id IS NULL) <> (sales_lot_id IS NULL)",
            name="ck_listing_item_xor_lot",
        ),
        CheckConstraint(
            "sales_lot_id IS NULL OR quantity_available <= 1",
            name="ck_listing_lot_quantity_one",
        ),
        # Only a paused listing names what paused it: `offering_writes` sets
        # the pointer as it pauses a listing and clears it as it resumes or
        # ends one, so a pointer on any other status is a write gone wrong.
        CheckConstraint(
            "status = 'paused'::listing_status OR paused_by_listing_id IS NULL",
            name="ck_listing_paused_by_only_when_paused",
        ),
        # The prices beside `price` (`app.listing_prices`, which says why
        # in words before either check is met).
        CheckConstraint(
            "buy_now_price IS NULL OR "
            "(format = 'auction'::listing_format AND buy_now_price > price)",
            name="ck_listing_buy_now_price",
        ),
        CheckConstraint(
            "minimum_offer IS NULL OR "
            "(format = 'fixed_price'::listing_format AND minimum_offer >= 0 "
            "AND minimum_offer < price)",
            name="ck_listing_minimum_offer",
        ),
        # `discount_price IS NOT NULL` is spelled out in the second branch:
        # without it a date with no price makes that branch NULL, not false,
        # and a CHECK lets NULL through.
        CheckConstraint(
            "(discount_price IS NULL AND discount_starts IS NULL "
            "AND discount_ends IS NULL) OR "
            "(discount_price IS NOT NULL "
            "AND format = 'fixed_price'::listing_format AND discount_price > 0 "
            "AND discount_price < price "
            "AND (discount_starts IS NULL OR discount_ends IS NULL "
            "OR discount_starts <= discount_ends) "
            "AND (minimum_offer IS NULL OR minimum_offer < discount_price))",
            name="ck_listing_discount",
        ),
        CheckConstraint(
            "NOT accepts_offers OR format = 'fixed_price'::listing_format",
            name="ck_listing_accepts_offers",
        ),
        # The public catalog reads only active listings, so the index that
        # serves it excludes everything else.
        Index(
            "ix_listing_active",
            "inventory_item_id",
            postgresql_where=text("is_active"),
        ),
        # The listings an offer paused, read back as it settles or ends
        # (`offering_writes`). Only paused listings carry a pointer.
        Index(
            "ix_listing_paused_by_listing_id",
            "paused_by_listing_id",
            postgresql_where=text("paused_by_listing_id IS NOT NULL"),
        ),
    )


class ListingStatusHistory(Base):
    """Every status a listing has had, and when -- the offer timeline.

    Mirrors `ItemStatusHistory`. Written only by `offering_writes`, the sole
    writer of `listing.status`, in the same flush as the change it records:
    the opening row when an offer is made, and one row for each pause,
    resumption and ending after it. `note` says why, in words -- "sold",
    "withdrawn", "paused for listing #12" -- because the status alone cannot
    tell a sale from a withdrawal, and auction settlement makes that
    difference part of the financial record.

    A re-offer is a new `Listing` row, so an item's or a lot's whole offer
    history is these rows over every listing that held it, in `changed_at`
    order.
    """

    __tablename__ = "listing_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="CASCADE"), nullable=False
    )
    #: Null on the opening row -- a listing has no status before it has one.
    from_status: Mapped[ListingStatus | None] = mapped_column(
        enum_column(ListingStatus, "listing_status"), nullable=True
    )
    to_status: Mapped[ListingStatus] = mapped_column(
        enum_column(ListingStatus, "listing_status"), nullable=False
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_listing_status_history_listing_time", "listing_id", "changed_at"),
    )


class OfferClaim(TimestampMixin, Base):
    """One item's hold on one listing, and the "offered once" guarantee.

    An item listing has one claim; a lot listing has one per member, which is
    why the rule lives here rather than on `listing`.
    Written only by `app.offering_writes`, in the same transaction as the
    listing it mirrors: a claim's state always follows its listing's status.
    """

    __tablename__ = "offer_claim"

    id: Mapped[int] = mapped_column(primary_key=True)
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="RESTRICT"), index=True, nullable=False
    )
    #: Not indexed alone: `uq_offer_claim_pair` leads with it.
    listing_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="RESTRICT"), nullable=False
    )
    state: Mapped[ClaimState] = mapped_column(
        enum_column(ClaimState, "offer_claim_state"),
        default=ClaimState.active,
        nullable=False,
    )
    #: The platform of the claim's listing, copied on insert
    #: (`offering_writes`) so the index below can say "per platform".
    sales_venue_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_VENUE, ondelete="RESTRICT"), nullable=False
    )

    listing: Mapped[Listing] = relationship()
    item: Mapped[InventoryItem] = relationship()

    __table_args__ = (
        UniqueConstraint("listing_id", "inventory_item_id", name="uq_offer_claim_pair"),
        # The guarantee: at most one active claim per item on a platform. A
        # paused or released claim does not reserve anything, so it is
        # excluded. Two platforms may both hold an item (one stock sold on
        # Etsy and the store); the first sale ends the other.
        Index(
            "uq_offer_claim_active_venue",
            "inventory_item_id",
            "sales_venue_id",
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
    )


class SalesLotStatus(enum.StrEnum):
    """Where a sales lot is in its short life."""

    assembling = "assembling"
    offered = "offered"
    sold = "sold"
    dissolved = "dissolved"


class SalesLot(VersionedMixin, TimestampMixin, Base):
    """A temporary grouping of items, offered and sold as one thing.

    Not an inventory item, deliberately: a lot that were an item would be
    counted in inventory and cost basis beside its own members, which is the
    problem split purchase lots already had to be excluded from every view to
    avoid.

    A lot is editable only while `assembling`. Once offered it is frozen --
    the buyer is looking at that exact group -- and when it sells or is
    withdrawn it ends, releasing its members. It never comes back:
    re-offering a dissolved lot starts a new one, so each lot is a faithful
    record of one group that was offered once.
    """

    __tablename__ = "sales_lot"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: The group's working name; a buyer sees its listing's own title.
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    #: The formatted text buyers read, as cleaned HTML (`app.store_text`).
    sales_description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    #: What the owner means to ask for the lot; an offer of it starts here.
    asking_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: When the pieces were made, for a marketplace that asks. Null: the
    #: newest of the pieces' own years, where every piece has one.
    year_made: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[SalesLotStatus] = mapped_column(
        enum_column(SalesLotStatus, "sales_lot_status"),
        nullable=False,
        default=SalesLotStatus.assembling,
        server_default=SalesLotStatus.assembling.value,
    )
    members: Mapped[list[SalesLotItem]] = relationship(
        back_populates="lot", cascade=_CASCADE_ALL_DELETE_ORPHAN
    )
    #: The photographs chosen for the lot, the main one first.
    photos: Mapped[list[SalesLotImage]] = relationship(
        cascade=_CASCADE_ALL_DELETE_ORPHAN,
        order_by="(SalesLotImage.sort_order, SalesLotImage.id)",
    )

    __table_args__ = (
        CheckConstraint("asking_price >= 0", name="ck_sales_lot_asking_price"),
    )


class SalesLotImage(Base):
    """One photograph chosen for a lot: a piece's own, or one added to the lot.

    The lowest `sort_order` is the main photograph. A photograph belongs to
    the lot by being named here, whether or not it is filed on an item.
    """

    __tablename__ = "sales_lot_image"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Not indexed alone: `uq_sales_lot_image_pair` leads with it.
    sales_lot_id: Mapped[int] = mapped_column(
        ForeignKey("sales_lot.id", ondelete="CASCADE"), nullable=False
    )
    image_id: Mapped[int] = mapped_column(
        ForeignKey("image.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    image: Mapped[Image] = relationship()

    __table_args__ = (
        UniqueConstraint("sales_lot_id", "image_id", name="uq_sales_lot_image_pair"),
    )


class SalesLotItem(TimestampMixin, Base):
    """One item's membership of one lot.

    `released_at` rather than deletion: which coins were in a lot that sold is
    part of the sale's record, and a dissolved lot is evidence of what was
    tried. The partial unique index is what stops an item being in two open
    lots at once -- the same shape, and the same reason, as
    `uq_offer_claim_active`. `TimestampMixin`, as on `OfferClaim`, so "which
    coins were in the lot that sold, and when did each join" is answerable
    from `created_at`, not just "when did each leave" from `released_at`.
    """

    __tablename__ = "sales_lot_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Not indexed alone: `uq_sales_lot_item_pair` leads with it.
    sales_lot_id: Mapped[int] = mapped_column(
        ForeignKey("sales_lot.id", ondelete="CASCADE"), nullable=False
    )
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    lot: Mapped[SalesLot] = relationship(back_populates="members")
    #: The item itself. Named here because every reader of a lot needs it --
    #: shares, snapshots and the catalog all ask "which coins" -- and a
    #: membership row with no way to reach its item makes each of them write
    #: its own join.
    item: Mapped[InventoryItem] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "sales_lot_id", "inventory_item_id", name="uq_sales_lot_item_pair"
        ),
        Index(
            "uq_sales_lot_item_open",
            "inventory_item_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
    )


class Customer(TimestampMixin, Base):
    """A buyer.

    Optionally linked to a login: a customer record can exist for someone who
    bought without registering, and a registered user gets exactly one.
    """

    __tablename__ = "customer"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The platform this buyer is known on; null for a store customer.
    sales_venue_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_SALES_VENUE, ondelete="RESTRICT"), nullable=True, index=True
    )
    #: Their username there ("coinfan88"). Null on the platform's single
    #: undisclosed buyer, used by auction houses that do not name buyers.
    venue_username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    #: PayPal's id for this buyer, once they have saved a payment method.
    paypal_customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: When the owner turned off this buyer's messages (and, from release 4,
    #: offers) to the shop; null for a buyer who may write.
    blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    #: When the person's data was deleted on request; the row stays only for
    #: its orders (`app.customer_data`). Null for everyone else.
    erased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: When the name and addresses those orders needed were removed as well.
    contact_removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    addresses: Mapped[list[Address]] = relationship(
        back_populates="customer", cascade=_CASCADE_ALL_DELETE_ORPHAN
    )
    orders: Mapped[list[SalesOrder]] = relationship(back_populates="customer")

    __table_args__ = (
        UniqueConstraint("user_id", name="uq_customer_user"),
        UniqueConstraint("paypal_customer_id", name="uq_customer_paypal_customer"),
        # Indexed on the lowered username, not the plain column: platforms
        # display one account's name inconsistently ("CoinFan88" one order,
        # "coinfan88" the next), and two rows would split one buyer's history
        # in two. Written exactly as PostgreSQL stores it -- see the note on
        # ITEM_CODE_DEFAULT in core.py -- or the drift test reports this
        # index as changed on every run.
        Index(
            "uq_customer_venue_username",
            "sales_venue_id",
            text("lower(venue_username::text)"),
            unique=True,
            postgresql_where=text("venue_username IS NOT NULL"),
        ),
        Index(
            "uq_customer_venue_undisclosed",
            "sales_venue_id",
            unique=True,
            postgresql_where=text(
                "(venue_username IS NULL) AND (sales_venue_id IS NOT NULL)"
            ),
        ),
    )


class Address(TimestampMixin, Base):
    """A postal address, with validity dates.

    Customers move, and a historical order must still show where it was
    actually sent -- so an address is superseded rather than edited.
    """

    __tablename__ = "address"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="CASCADE"), index=True, nullable=False
    )
    address_kind: Mapped[AddressKind] = mapped_column(
        enum_column(AddressKind, "address_kind"), nullable=False
    )
    line1: Mapped[str] = mapped_column(String(255), nullable=False)
    line2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str] = mapped_column(String(128), nullable=False)
    region: Mapped[str | None] = mapped_column(String(128), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country_id: Mapped[int | None] = mapped_column(
        ForeignKey("country.id", ondelete="RESTRICT"), nullable=True
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    customer: Mapped[Customer] = relationship(back_populates="addresses")

    __table_args__ = (
        CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="ck_address_validity_range",
        ),
        Index(
            "uq_address_default",
            "customer_id",
            "address_kind",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )


#: The first order's number. An order's number is its id, and the buyer sees
#: it: counted from 1 it would tell them how many orders the shop has had.
FIRST_ORDER_NUMBER = 10001


class SalesOrder(VersionedMixin, TimestampMixin, Base):
    """A customer order. See the naming note at the top of this module."""

    __tablename__ = "sales_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    sales_venue_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_VENUE, ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    #: The platform's order number, for a sale made elsewhere.
    external_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sales_order_status_id: Mapped[int] = mapped_column(
        ForeignKey("sales_order_status.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    shipping_address_id: Mapped[int | None] = mapped_column(
        ForeignKey("address.id", ondelete="RESTRICT"), nullable=True
    )
    billing_address_id: Mapped[int | None] = mapped_column(
        ForeignKey("address.id", ondelete="RESTRICT"), nullable=True
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    #: What the total is made of: the lines, the shipping charged and the
    #: sales tax (`ck_sales_order_total_is_sum`). An order from before the
    #: parts existed has its whole total as subtotal.
    subtotal_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0"),
        nullable=False,
    )
    shipping_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0"),
        nullable=False,
    )
    #: How much of `shipping_amount` is insurance; part of it, never added.
    insurance_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0"),
        nullable=False,
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0"),
        nullable=False,
    )
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Why the owner must look at this order (a dispute, a refund made on
    #: PayPal, a payment that did not match); cleared by hand. Null when
    #: nothing needs attention.
    attention: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The account that entered the order: the buyer, or a manager
    #: acting for them. Null when the account is not known.
    placed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )

    customer: Mapped[Customer] = relationship(back_populates="orders")
    sales_venue: Mapped[SalesVenue] = relationship()
    items: Mapped[list[SalesOrderItem]] = relationship(
        back_populates="order", cascade=_CASCADE_ALL_DELETE_ORPHAN
    )
    fees: Mapped[list[SalesOrderFee]] = relationship(
        back_populates="order", cascade=_CASCADE_ALL_DELETE_ORPHAN
    )
    shipments: Mapped[list[Shipment]] = relationship(
        back_populates="order", cascade=_CASCADE_ALL_DELETE_ORPHAN
    )
    placed_by: Mapped[User | None] = relationship()
    changes: Mapped[list[SalesOrderChange]] = relationship(
        back_populates="order",
        cascade=_CASCADE_ALL_DELETE_ORPHAN,
        order_by="SalesOrderChange.id",
    )

    __table_args__ = (
        CheckConstraint("total_amount >= 0", name="ck_sales_order_total_non_negative"),
        CheckConstraint(
            "total_amount = subtotal_amount + shipping_amount + tax_amount",
            name="ck_sales_order_total_is_sum",
        ),
        CheckConstraint(
            "insurance_amount >= 0 AND insurance_amount <= shipping_amount",
            name="ck_sales_order_insurance_in_shipping",
        ),
    )


class SalesOrderItem(Base):
    """One line of an order.

    ``unit_price`` is captured at purchase time, so a later price change never
    rewrites order history. ``item_snapshot`` does the same for the item: what
    it was called, graded and described as when it was sold (app.sale_snapshot).
    An item returned, corrected and sold again gets a new line with its own
    snapshot; this one keeps the first sale as it was.
    """

    __tablename__ = "sales_order_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_order_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete="CASCADE"), index=True, nullable=False
    )
    listing_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="RESTRICT"), index=True, nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    #: The item and its listing when the line was made. None on a line that
    #: carries no snapshot.
    item_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    snapshot_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    order: Mapped[SalesOrder] = relationship(back_populates="items")
    listing: Mapped[Listing] = relationship()
    shares: Mapped[list[SalesOrderItemShare]] = relationship(
        cascade=_CASCADE_ALL_DELETE_ORPHAN
    )

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_sales_order_item_quantity_positive"),
        CheckConstraint(
            "unit_price >= 0", name="ck_sales_order_item_price_non_negative"
        ),
    )


class SalesFeeKind(ReferenceMixin, Base):
    """A kind of fee a platform charges on a sale.

    Seeded with the schema rather than from `backend/data/reference/`: this is
    a closed vocabulary the product defines, not numismatic reference data
    with an outside source to cite.
    """

    __tablename__ = "sales_fee_kind"


class SalesOrderFee(Base):
    """One fee line on an order, as the platform's statement shows it.

    Actual money, not an estimate: the platform's own figures are what a tax
    return needs. The estimates shown while offering come from
    `sales_venue`'s default rates and are never stored.

    Net payout is `sales_order.total_amount - sum(amount)`, computed when
    asked. Storing it would give two places to disagree.
    """

    __tablename__ = "sales_order_fee"

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_order_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete="CASCADE"), index=True, nullable=False
    )
    sales_fee_kind_id: Mapped[int] = mapped_column(
        ForeignKey("sales_fee_kind.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    order: Mapped[SalesOrder] = relationship(back_populates="fees")

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_sales_order_fee_non_negative"),
    )


class SalesOrderItemShare(Base):
    """One item's share of an order line's money.

    Every sold line has shares: one row for a single-item listing, one per
    member for a lot. A share of one looks redundant and is deliberate --
    it makes this table the single permanent answer to "which items did this
    order carry", with one query shape instead of two. `app.sale_state`
    depends on that, and so will realized-gain reporting.

    Shares sum to their line exactly (`app.allocation`), so a cent is never
    lost between the order total and the items that made it up.
    """

    __tablename__ = "sales_order_item_share"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Not indexed alone: `uq_share_line_item` leads with it.
    sales_order_item_id: Mapped[int] = mapped_column(
        ForeignKey("sales_order_item.id", ondelete="CASCADE"), nullable=False
    )
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="RESTRICT"), index=True, nullable=False
    )
    #: This item's share of `sales_order_item.unit_price * quantity`.
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    #: This item's share of the order's fees.
    fee_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("0")
    )

    __table_args__ = (
        UniqueConstraint(
            "sales_order_item_id",
            "inventory_item_id",
            name="uq_share_line_item",
        ),
        # The same floor `sales_order_fee.amount` has. A share is a division of
        # a line's money, and `allocation.allocate` cannot produce a negative
        # part of a non-negative whole -- so this is a guard against a future
        # writer, not against today's arithmetic, and it belongs in the
        # database for the same reason the fee's does: a rule that lives only
        # in application code is one new caller away from being untrue.
        CheckConstraint("amount >= 0", name="ck_sales_order_item_share_non_negative"),
        # Its share of the fees, under the same floor as the fees themselves.
        CheckConstraint(
            "fee_amount >= 0", name="ck_sales_order_item_share_fee_non_negative"
        ),
    )


class SalesOrderChange(Base):
    """One change to an order: who, when, and what it was before and after.

    One save writes several rows sharing `changed_at` and `changed_by_id`.
    Values are text because they are of mixed kinds; `change` is closed.
    """

    __tablename__ = "sales_order_change"

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_order_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete="CASCADE"), index=True, nullable=False
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    changed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    change: Mapped[SalesOrderChangeKind] = mapped_column(
        enum_column(SalesOrderChangeKind, "sales_order_change_kind"), nullable=False
    )
    listing_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="RESTRICT"), nullable=True
    )
    from_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    order: Mapped[SalesOrder] = relationship(back_populates="changes")
    changed_by: Mapped[User | None] = relationship()
    listing: Mapped[Listing | None] = relationship()


class Payment(Base):
    """One PayPal payment for an order.

    Made out (`created`) when checkout starts and taken (`captured`) when the
    buyer approves it; only a captured payment has a `capture_id` and a
    `method`.
    """

    __tablename__ = "payment"

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_order_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete="RESTRICT"), index=True, nullable=False
    )
    paypal_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    capture_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Null until the payment is captured: PayPal says what was used then.
    method: Mapped[PaymentMethodKind | None] = mapped_column(
        enum_column(PaymentMethodKind, "payment_method_kind"), nullable=True
    )
    #: What PayPal named the source captured ("Visa ending 4242", an email),
    #: when it named one; null otherwise.
    display_hint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[PaymentStatus] = mapped_column(
        enum_column(PaymentStatus, "payment_status"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: When PayPal first answered that it holds the capture as PENDING; null
    #: when it never did. A `created` payment with this set is money PayPal
    #: may still take, so its order must not be canceled by hand.
    capture_pending_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: The saved method's PayPal vault token, for a charge the shop made with
    #: no buyer present (an accepted offer); null for a payment the buyer
    #: approved at PayPal. Kept so a charge PayPal never confirmed is sent
    #: again with exactly that token, and so nothing the buyer does to their
    #: own checkout can close it.
    paypal_token_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: The buyer asked to keep this payment method for next time.
    save_method: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    #: Capture tries PayPal declined; part of the capture request id, so a new
    #: try after a decline is not answered with the stored decline.
    capture_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    #: Console refunds PayPal has answered for certain; the end of the refund
    #: request id. Not moved by a call PayPal never answered, so a retry
    #: replays that refund rather than making a second one.
    refund_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

    order: Mapped[SalesOrder] = relationship()
    refunds: Mapped[list[PaymentRefund]] = relationship(
        back_populates="payment", order_by="PaymentRefund.id"
    )
    disputes: Mapped[list[PaymentDispute]] = relationship(
        back_populates="payment", order_by="PaymentDispute.id"
    )

    __table_args__ = (
        UniqueConstraint("paypal_order_id", name="uq_payment_paypal_order"),
        UniqueConstraint("capture_id", name="uq_payment_capture"),
        CheckConstraint(
            "(capture_id IS NOT NULL) = (status = 'captured')",
            name="ck_payment_capture_id_iff_captured",
        ),
    )

    @property
    def refunded_total(self) -> Decimal:
        """The sum of every refund made against this payment."""
        return sum((r.amount for r in self.refunds), Decimal("0.00"))

    @property
    def refundable(self) -> Decimal:
        """What may still be refunded: the amount captured less the refunds.

        Never below zero, and zero for a payment that was not captured.
        """
        if self.status != PaymentStatus.captured:
            return Decimal("0.00")
        return max(self.amount - self.refunded_total, Decimal("0.00"))


class PaymentRefund(Base):
    """Money returned to the buyer against one payment."""

    __tablename__ = "payment_refund"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payment.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    paypal_refund_id: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    source: Mapped[PaymentRefundSource] = mapped_column(
        enum_column(PaymentRefundSource, "payment_refund_source"), nullable=False
    )
    refunded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    refunded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )

    payment: Mapped[Payment] = relationship(back_populates="refunds")
    refunded_by: Mapped[User | None] = relationship()

    __table_args__ = (
        UniqueConstraint("paypal_refund_id", name="uq_payment_refund_paypal_refund"),
        CheckConstraint("amount > 0", name="ck_payment_refund_amount_positive"),
    )


class PaymentDispute(Base):
    """A dispute the buyer opened with PayPal over one payment."""

    __tablename__ = "payment_dispute"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payment.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    paypal_dispute_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    payment: Mapped[Payment] = relationship(back_populates="disputes")

    __table_args__ = (
        UniqueConstraint("paypal_dispute_id", name="uq_payment_dispute_paypal_dispute"),
    )


class SavedPaymentMethod(Base):
    """A payment method a buyer kept in PayPal's vault for next time.

    Only PayPal's token and a hint to recognise it by are held here; never a
    card number.
    """

    __tablename__ = "saved_payment_method"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="CASCADE"), index=True, nullable=False
    )
    paypal_token_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[PaymentMethodKind] = mapped_column(
        enum_column(PaymentMethodKind, "payment_method_kind"), nullable=False
    )
    #: What the buyer is shown: "Visa ending 4242", or the PayPal address.
    display_hint: Mapped[str] = mapped_column(String(255), nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )

    customer: Mapped[Customer] = relationship()

    __table_args__ = (
        UniqueConstraint("paypal_token_id", name="uq_saved_payment_method_token"),
        Index(
            "uq_saved_payment_method_default",
            "customer_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )


class PaypalWebhookEvent(Base):
    """A webhook PayPal sent, kept so a repeat delivery is recognised."""

    __tablename__ = "paypal_webhook_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("event_id", name="uq_paypal_webhook_event_event"),
    )


class Conversation(Base):
    """The one conversation between a buyer and the shop owner.

    `buyer_read_to` and `owner_read_to` are message ids: everything up to and
    including that id has been read by that side. They name no foreign key,
    so a read mark never blocks the deletion of anything.
    """

    __tablename__ = "conversation"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    buyer_read_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_read_to: Mapped[int | None] = mapped_column(Integer, nullable=True)

    customer: Mapped[Customer] = relationship()
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", order_by="Message.id"
    )

    __table_args__ = (UniqueConstraint("customer_id", name="uq_conversation_customer"),)


class Message(Base):
    """One message in a conversation, plain text, from the buyer or the owner."""

    __tablename__ = "message"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversation.id", ondelete="RESTRICT"), nullable=False
    )
    from_owner: Mapped[bool] = mapped_column(Boolean, nullable=False)
    #: The login that wrote it; null once that login is deleted.
    sent_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: What the message is about: at most one of a listing, an order or a
    #: buyer's offer.
    listing_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    sales_order_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    buyer_offer_id: Mapped[int | None] = mapped_column(
        ForeignKey("buyer_offer.id", ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    __table_args__ = (
        Index("ix_message_conversation_id_id", "conversation_id", "id"),
        CheckConstraint(
            "char_length(body) BETWEEN 1 AND 4000", name="ck_message_body_length"
        ),
        CheckConstraint(
            "num_nonnulls(listing_id, sales_order_id, buyer_offer_id) <= 1",
            name="ck_message_one_subject",
        ),
    )


class BuyerOffer(Base):
    """A buyer's offer on a store listing, and the counters that follow it.

    The offer is the thread; each proposal in it is a `BuyerOfferStep`. A
    buyer has at most one open offer per listing (`uq_buyer_offer_open`).
    `sales_order_id` is set on acceptance, once the order exists.
    """

    __tablename__ = "buyer_offer"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_LISTING, ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[BuyerOfferStatus] = mapped_column(
        enum_column(BuyerOfferStatus, "buyer_offer_status"),
        default=BuyerOfferStatus.open,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Why it ended, in words both the buyer and the owner see.
    ended_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: The order an accepted offer became; null until then.
    sales_order_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    #: Charges of the saved card tried on acceptance and failed.
    charge_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

    steps: Mapped[list[BuyerOfferStep]] = relationship(
        back_populates="buyer_offer",
        order_by="BuyerOfferStep.id",
        cascade=_CASCADE_ALL_DELETE_ORPHAN,
    )

    __table_args__ = (
        Index("ix_buyer_offer_status", "status"),
        Index(
            "uq_buyer_offer_open",
            "listing_id",
            "customer_id",
            unique=True,
            postgresql_where=text("status = 'open'::buyer_offer_status"),
        ),
    )


class BuyerOfferStep(Base):
    """One proposal in a buyer's offer: the buyer's, or the owner's counter.

    Holds the whole price the buyer would pay -- amount, shipping, tax and
    total -- for the address named, so acceptance charges exactly what the
    other side saw.
    """

    __tablename__ = "buyer_offer_step"

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_offer_id: Mapped[int] = mapped_column(
        ForeignKey("buyer_offer.id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_owner: Mapped[bool] = mapped_column(Boolean, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    shipping: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    #: How much of `shipping` is insurance; part of it, never added.
    insurance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default=text("0"),
        nullable=False,
    )
    tax: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    shipping_address_id: Mapped[int] = mapped_column(
        ForeignKey("address.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("now()"),
        nullable=False,
    )
    #: When the step lapses if the other side has not answered.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    #: The login that made it; null once that login is deleted.
    made_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )

    buyer_offer: Mapped[BuyerOffer] = relationship(back_populates="steps")

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_buyer_offer_step_amount_positive"),
        CheckConstraint(
            "insurance >= 0 AND insurance <= shipping",
            name="ck_buyer_offer_step_insurance_in_shipping",
        ),
    )


class Shipment(TimestampMixin, Base):
    """An outgoing parcel -- unused scaffolding.

    Nothing in the application reads or writes it: an order's fulfillment is
    its `sales_order_status`. The shape is kept for when parcels are
    recorded: on the order rather than the item, because one parcel carries
    many lines, and one-to-many, so partial shipment would work the way
    partial receipt does on the buying side.
    """

    __tablename__ = "shipment"

    id: Mapped[int] = mapped_column(primary_key=True)
    sales_order_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_SALES_ORDER, ondelete="CASCADE"), index=True, nullable=False
    )
    carrier_id: Mapped[int | None] = mapped_column(
        ForeignKey("carrier.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    shipment_status_id: Mapped[int] = mapped_column(
        ForeignKey("shipment_status.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    tracking_number: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    service_level: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    insured_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    #: Parcel weight. Avoirdupois ounces -- this is a postal weight, not a
    #: metal weight, and must not be confused with the troy ounces used
    #: everywhere else in the schema.
    weight_oz: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)

    order: Mapped[SalesOrder] = relationship(back_populates="shipments")

    __table_args__ = (
        CheckConstraint("cost IS NULL OR cost >= 0", name="ck_shipment_cost"),
        CheckConstraint(
            "insured_value IS NULL OR insured_value >= 0",
            name="ck_shipment_insured_value",
        ),
    )


# The id column owns its counter, so its start is set once the table exists. A
# migration does the same for a database built by `alembic upgrade`.
event.listen(
    SalesOrder.__table__,
    "after_create",
    DDL(
        f"ALTER SEQUENCE sales_order_id_seq START WITH {FIRST_ORDER_NUMBER} RESTART"
    ).execute_if(dialect="postgresql"),
)
