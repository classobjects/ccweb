# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Catalog endpoints: public reads only.

A catalog entry is a `listing` joined to the `inventory_item` behind it.
Keeping them separate in the database is what lets an item be listed, delisted
and relisted at different prices without rewriting its history -- and what lets
the public catalog show a listing while the item's cost basis and storage
location stay private. The API presents the pair as one resource, because that
is how a shop is actually operated.

A **lot** listing has no `inventory_item` at all: it offers a group of coins
reached through `sales_lot_item`, and the shop shows it as one thing for sale
whose `members` describe what is in it. The join to `inventory_item` is an
outer one for that reason -- an inner join would drop every lot listing out
of the shop -- and `to_catalog_item` has a branch for each shape.

Writing a listing -- offering an item, changing its price or wording, ending
it -- is `app.routers.offers`. `app.offering_writes` is the only writer of
`listing.status` and the claims that go with it.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, Select, Text, func, or_, select
from sqlalchemy.orm import QueryableAttribute, Session, selectinload

from .. import buyer_offers, grades, offering_writes
from ..clock import local_today
from ..config import settings
from ..deps import DbSession, OptionalUser, is_admin, require_open_shop_or_user
from ..listing_prices import DiscountState, discount_state, price_in_effect
from ..lot_writes import members_held
from ..models import (
    BuyerOffer,
    BuyerOfferStatus,
    Country,
    CurrencyDetail,
    Customer,
    Grade,
    InventoryItem,
    ItemImage,
    ItemKind,
    Listing,
    ListingEndReason,
    Metal,
    SalesLot,
    SalesLotImage,
    SalesLotItem,
    User,
    UserRole,
)
from ..models.base import utcnow
from ..references import code_to_id, id_to_code
from ..schemas import CatalogItemOut, CatalogMemberOut, CatalogPage, ShopStatus
from ..store_text import clean_sales_html, item_heading
from ._resolve import found_or_404
from .images import image_urls

router = APIRouter(
    prefix="/catalog",
    tags=["catalog"],
    dependencies=[Depends(require_open_shop_or_user)],
)
shop_router = APIRouter(prefix="/shop", tags=["catalog"])


@shop_router.get("")
def shop_status() -> ShopStatus:
    """Whether the shop is open. Public: the shop's pages ask it first.

    Closed, a signed-out visitor is shown a coming-soon page rather than a
    catalog the API would refuse them.
    """
    return ShopStatus(
        open=settings.shop_open,
        paypal_client_id=settings.paypal_client_id,
        paypal_env=settings.paypal_env,
    )


def _item_loads() -> tuple[Any, ...]:
    """The classifier chain one inventory item's public shape reads.

    A function rather than a constant because the same chain hangs off two
    different paths -- the listing's own item, and a lot's members -- and
    each call wants its own loader objects rather than a shared one attached
    twice.
    """
    return (
        selectinload(InventoryItem.item_kind),
        selectinload(InventoryItem.country),
        selectinload(InventoryItem.denomination),
        selectinload(InventoryItem.bullion_form),
        selectinload(InventoryItem.strike_type),
        selectinload(InventoryItem.grade).selectinload(Grade.grade_scale),
        selectinload(InventoryItem.grading_service),
        selectinload(InventoryItem.metal),
        # `.image` as well as the link: the public URL is keyed by the
        # image's content hash, so projecting a row reads through to
        # the image itself. Without this the catalog would issue one
        # extra query per photographed item.
        selectinload(InventoryItem.images).selectinload(ItemImage.image),
        # A note's year is its series year, read from its currency detail
        # (`_years`): one query for the page rather than one per item.
        selectinload(InventoryItem.currency_detail),
    )


def _eager[*Ts](stmt: Select[*Ts]) -> Select[*Ts]:
    """Load the classifier rows the response needs in one round trip.

    Without this, rendering a page of 24 results costs a query per classifier
    per row -- roughly 170 extra queries for one page.

    A lot listing has no item of its own and reaches its coins through
    `sales_lot_item`, so the same chain hangs off that path too: without it a
    page holding lots costs a query per member per classifier, which is the
    same arithmetic one row further down.
    """
    return stmt.options(
        selectinload(Listing.inventory_item).options(*_item_loads()),
        selectinload(Listing.sales_lot)
        .selectinload(SalesLot.members)
        .selectinload(SalesLotItem.item)
        .options(*_item_loads()),
        selectinload(Listing.sales_lot)
        .selectinload(SalesLot.photos)
        .selectinload(SalesLotImage.image),
        selectinload(Listing.currency),
    )


def version_token(listing: Listing, item: InventoryItem | None) -> str:
    """One token for a resource that is two rows.

    A catalog entry is a listing plus its inventory item, each with its own
    version counter. The client should not have to know that, and checking
    only one of them lets an edit to the other through unnoticed.

    A **lot** listing has no item, and the token is `"<listing.version>.0"`.
    The lot's own version is deliberately not in it: what a buyer is looking
    at is the listing plus its members, and the members cannot change while
    the lot is offered -- `lot_writes` refuses every membership change once a
    lot leaves `assembling`. A second counter that can never move would only
    suggest it might.
    """
    return f"{listing.version}.{item.version if item is not None else 0}"


def photograph(item: InventoryItem) -> dict[str, str]:
    """The renditions of an item's primary photograph, if one has been chosen.

    Most of a real collection is unphotographed, so this is routinely empty
    and the response says so with nulls rather than a placeholder URL that
    404s. `routers.store_offers` shows an offer's item by it too.
    """
    primary = next((link for link in item.images if link.is_primary), None)
    return image_urls(primary.image.sha256) if primary else {}


def _years(item: InventoryItem) -> tuple[int | None, int | None]:
    """The years a buyer is shown: a note's are its series year.

    A note holds no year of its own -- its series year is its year -- so it
    is read from the note's detail here, not stored twice.
    """
    detail = item.currency_detail
    if detail is not None and detail.series_year is not None:
        return detail.series_year, detail.series_year
    return item.year_start, item.year_end


def _describe(item: InventoryItem) -> dict[str, Any]:
    """The `CatalogDescription` fields of one item, for either public shape."""
    year_start, year_end = _years(item)
    return {
        "item_kind": id_to_code(item.item_kind),
        "country": id_to_code(item.country),
        "denomination": id_to_code(item.denomination),
        "denomination_label": item.denomination.label if item.denomination else None,
        "bullion_form": id_to_code(item.bullion_form),
        "grade": id_to_code(item.grade),
        "strike_type": id_to_code(item.strike_type),
        "grade_display": grades.display_item(item),
        "grading_service": id_to_code(item.grading_service),
        "metal": id_to_code(item.metal),
        "metal_label": item.metal.label if item.metal else None,
        "year_start": year_start,
        "year_end": year_end,
        "fineness": item.fineness,
        "gross_weight_ozt": item.gross_weight_ozt,
        "fine_weight_ozt": item.fine_weight_ozt,
    }


def to_catalog_member(item: InventoryItem) -> CatalogMemberOut:
    """Project one coin of a lot into the public shape.

    Field by field, for the reason `to_catalog_item` is: this function is the
    authorization boundary for everything a lot's members put in front of a
    buyer, and the fields it does not name are the ones that stay private.
    """
    urls = photograph(item)
    return CatalogMemberOut(
        inventory_item_id=item.id,
        item_code=item.item_code,
        title=item_heading(item),
        description=item.description,
        # Cleaned again on the way out, not only when saved: a workbook
        # restore writes the column without the editor's schema.
        sales_description=clean_sales_html(item.sales_description),
        **_describe(item),
        piece_count=item.piece_count,
        thumbnail_url=urls.get("thumbnail_url"),
        image_url=urls.get("image_url"),
    )


def _prices(listing: Listing) -> dict[str, Any]:
    """What a buyer is asked today, and, while a sale runs, what it was.

    `price` is the price in effect (`listing_prices.price_in_effect`), which
    is what checkout charges. `regular_price` and `sale_ends` are filled only
    while a store discount runs, so a scheduled or ended sale shows nothing.
    """
    today = local_today()
    on_sale = discount_state(listing, today) is DiscountState.on_sale
    return {
        "price": price_in_effect(listing, today),
        "regular_price": listing.price if on_sale else None,
        "sale_ends": listing.discount_ends if on_sale else None,
    }


def _is_sold(listing: Listing) -> bool:
    """Nothing is left to buy: no stock, or the listing ended sold."""
    return (
        listing.quantity_available == 0 or listing.end_reason is ListingEndReason.sold
    )


def _for_caller(entry: CatalogItemOut, caller: User | None) -> CatalogItemOut:
    """Take the sale date out of a sold entry shown to anyone but an admin.

    A sold listing's `updated_at` is about the day it sold; a sold page shows
    the item, Sold and the price, never the date.
    """
    if entry.is_sold and not is_admin(caller):
        entry.updated_at = None
    return entry


def _lot_entry(listing: Listing) -> CatalogItemOut:
    """Project a lot listing into the public shape: one thing, many coins.

    Most item-describing fields keep their defaults, because no single kind,
    grade, metal or year describes a group -- the same reason the list
    query's item filters cannot match a lot. What a buyer gets instead is
    `members`.

    `piece_count` is the **exception**, and is summed rather than left at 1.
    The column means how many objects the row represents (`models/core.py`),
    so 1 on a three-coin lot is a wrong fact rather than a missing one, and
    is indistinguishable from a genuine single-piece entry. It is summed, not
    counted: a member may itself be a multi-piece row -- a roll, a mint set
    -- so `len(members)` would be a second wrong number.

    The members come from `lot_writes.members_held`, which answers "which
    coins was this group made of" -- the past tense on purpose. The live
    question, `offering_writes.offered_items`, answers "none" for a lot that
    has **sold**, because ending a lot releases every membership; a page a
    buyer bookmarked would then show a group with nothing in it. The two
    answers are identical while a lot is on offer, since a membership is
    released only when the lot ends. It also costs nothing: `_eager` has
    already loaded these rows and their classifiers, and `members_held` reads
    that collection rather than querying again.
    """
    lot = listing.sales_lot
    members = (
        []
        if lot is None
        else [to_catalog_member(row.item) for row in members_held(lot)]
    )
    photos = [] if lot is None else [image_urls(p.image.sha256) for p in lot.photos]
    return CatalogItemOut(
        id=listing.id,
        inventory_item_id=None,
        thumbnail_url=photos[0]["thumbnail_url"] if photos else None,
        image_url=photos[0]["image_url"] if photos else None,
        lot_photo_urls=[urls["image_url"] for urls in photos],
        version=version_token(listing, None),
        item_code=None,
        piece_count=sum(member.piece_count for member in members),
        # The offer's own wording and nothing behind it. An item listing
        # falls back to its item's title and description, which describe the
        # coin; a lot's are the group's working name and note, kept for the
        # office, so a lot listing with no wording shows none. A store lot
        # is neither offered nor edited untitled (`routers.offers`).
        title=listing.title,
        description=listing.description,
        sales_description=(
            "" if lot is None else clean_sales_html(lot.sales_description)
        ),
        **_prices(listing),
        currency=id_to_code(listing.currency) or "USD",
        quantity_available=listing.quantity_available,
        is_active=listing.is_active,
        is_sold=_is_sold(listing),
        accepts_offers=listing.accepts_offers,
        created_at=listing.created_at,
        updated_at=listing.updated_at,
        members=members,
    )


def to_catalog_item(listing: Listing) -> CatalogItemOut:
    """Project a listing and what it offers into the public shape.

    Built field by field on purpose. A `select *` here is how cost basis and
    storage location eventually leak into a customer-facing response -- the
    `public_catalog` view describes the same boundary, but nothing reads it,
    so this function and the tests over it are the boundary.

    A lot listing has no `inventory_item` at all and goes to `_lot_entry`.
    """
    item = listing.inventory_item
    if item is None:
        return _lot_entry(listing)

    urls = photograph(item)
    return CatalogItemOut(
        id=listing.id,
        inventory_item_id=item.id,
        version=version_token(listing, item),
        item_code=item.item_code,
        thumbnail_url=urls.get("thumbnail_url"),
        image_url=urls.get("image_url"),
        # The listing's own title, else the store's heading for the item
        # (`store_text.item_heading`): its store title or its description.
        title=listing.title or item_heading(item),
        description=listing.description or item.description,
        sales_description=clean_sales_html(item.sales_description),
        **_describe(item),
        piece_count=item.piece_count,
        **_prices(listing),
        currency=id_to_code(listing.currency) or "USD",
        quantity_available=listing.quantity_available,
        is_active=listing.is_active,
        is_sold=_is_sold(listing),
        accepts_offers=listing.accepts_offers,
        created_at=listing.created_at,
        updated_at=listing.updated_at,
    )


#: Bounds on what a stranger may ask the public catalog. Each is far past
#: any real use; without them a search the length of a request line is run
#: four times over as a pattern, a deep offset makes the database walk every
#: row before it, and a year beyond a database integer is a 500.
#: The character references the editor's cleaned HTML can hold, each with
#: what a buyer reads; `&amp;` last, so `&amp;lt;` stays the text `&lt;`.
_ENTITIES = (
    ("&nbsp;", " "),
    ("&lt;", "<"),
    ("&gt;", ">"),
    ("&quot;", '"'),
    ("&#39;", "'"),
    ("&#x27;", "'"),
    ("&amp;", "&"),
)


def _read_as_text(
    html: ColumnElement[str] | QueryableAttribute[str],
) -> ColumnElement[str]:
    """A sales description as the words a buyer reads, for searching.

    Every tag becomes a space, so a word is never joined to the next
    paragraph's; runs of space become one, so "Toned &amp; lustrous" is
    found by typing it; and character references become their characters.
    A tag's name and attributes (`strong`, a link's address) are then not
    there to be matched.
    """
    text: ColumnElement[str] = func.regexp_replace(
        html, "<[^>]*>", " ", "g", type_=Text
    )
    text = func.regexp_replace(text, r"\s+", " ", "g", type_=Text)
    for entity, character in _ENTITIES:
        text = func.replace(text, entity, character, type_=Text)
    return text


_MAX_SEARCH_LENGTH = 200
_MAX_CODE_LENGTH = 64
_MAX_YEAR = 10_000
_MAX_OFFSET = 1_000_000


@router.get("")
def list_catalog(
    db: DbSession,
    caller: OptionalUser,
    q: Annotated[
        str | None,
        Query(
            description="Text to find in the title or description of the "
            "listing or of its item",
            max_length=_MAX_SEARCH_LENGTH,
        ),
    ] = None,
    kind: Annotated[
        str | None, Query(description="item_kind code", max_length=_MAX_CODE_LENGTH)
    ] = None,
    country: Annotated[
        str | None, Query(description="country code", max_length=_MAX_CODE_LENGTH)
    ] = None,
    metal: Annotated[
        str | None, Query(description="metal code", max_length=_MAX_CODE_LENGTH)
    ] = None,
    year_min: Annotated[int | None, Query(ge=-_MAX_YEAR, le=_MAX_YEAR)] = None,
    year_max: Annotated[int | None, Query(ge=-_MAX_YEAR, le=_MAX_YEAR)] = None,
    in_stock: Annotated[bool, Query(description="Only listings with stock")] = False,
    include_inactive: Annotated[
        bool, Query(description="Admin preview of withdrawn listings")
    ] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 24,
    offset: Annotated[int, Query(ge=0, le=_MAX_OFFSET)] = 0,
) -> CatalogPage:
    """Browse the catalog. Withdrawn listings are for administrators only.

    The endpoint itself is public -- the shop has to answer a signed-out
    browser -- but `include_inactive` is not. A withdrawn listing is stock
    the owner took off sale, often because it sold somewhere else, and the
    full set of them is a history of the collection that no buyer is owed.
    """
    if include_inactive and not is_admin(caller):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Manager privileges required to see withdrawn listings",
        )

    # The shop's catalog is the web store's active fixed-price listings, and
    # `app.offering_writes` is where that rule lives -- in this SQL form and
    # in the Python one checkout asks. `include_inactive` is the admin preview
    # of withdrawn listings, which drops only the "active" half.
    # Signed-out or not, the shop also lists what has sold (`shop_visible_filters`);
    # `in_stock` below is what hides it.
    filters: list[ColumnElement[bool]] = (
        offering_writes.shop_listing_filters(active_only=False)
        if include_inactive
        else offering_writes.shop_visible_filters()
    )
    if q:
        # The listing's own wording as well as the item's: an entry shows
        # `listing.description` when the offer has one, and a lot has no item
        # row to read at all. `autoescape` so that `%` and `_` in what was
        # typed are those characters, not wildcards.
        filters.append(
            or_(
                Listing.title.icontains(q, autoescape=True),
                Listing.description.icontains(q, autoescape=True),
                InventoryItem.source_title.icontains(q, autoescape=True),
                InventoryItem.description.icontains(q, autoescape=True),
                InventoryItem.store_title.icontains(q, autoescape=True),
                _read_as_text(InventoryItem.sales_description).icontains(
                    q, autoescape=True
                ),
            )
        )
    if kind:
        filters.append(
            InventoryItem.item_kind_id == code_to_id(db, ItemKind, kind, "kind")
        )
    if country:
        filters.append(
            InventoryItem.country_id == code_to_id(db, Country, country, "country")
        )
    if metal:
        filters.append(InventoryItem.metal_id == code_to_id(db, Metal, metal, "metal"))
    # A note's year is its series year (see `_years`): read from its
    # detail row, through a subquery so the joins below stay as they are.
    year = func.coalesce(
        InventoryItem.year_start,
        select(CurrencyDetail.series_year)
        .where(CurrencyDetail.inventory_item_id == InventoryItem.id)
        .scalar_subquery(),
    )
    if year_min is not None:
        filters.append(year >= year_min)
    if year_max is not None:
        filters.append(year <= year_max)
    if in_stock:
        # "Hide sold items": no stock, and not ended sold (which can keep a
        # stock count after a sale elsewhere).
        filters.append(Listing.quantity_available > 0)
        filters.append(Listing.end_reason.is_distinct_from(ListingEndReason.sold))

    # An **outer** join, because a lot listing's `inventory_item_id` is NULL
    # and an inner join would drop every one of them from the shop outright.
    # The consequence is deliberate rather than tolerated: each of the item
    # filters above (`kind`, `country`, `metal`, `year_min`, `year_max`)
    # compares a column of the missing row, so a lot listing matches none of
    # them and a page filtered by any of them holds no lots. That is the
    # right answer -- a filter on grade or year cannot describe a group of
    # coins that may have several of each. `q` is the exception: it is an
    # `or_` that also matches `Listing.title`, the lot's own wording, so a
    # search still finds one.
    matching = (
        select(Listing)
        .outerjoin(InventoryItem, Listing.inventory_item_id == InventoryItem.id)
        .where(*filters)
    )

    # Counted from the very statement the page is read from, so the total
    # cannot count rows by a join the page does not make.
    total = db.scalar(select(func.count()).select_from(matching.subquery())) or 0
    rows = db.scalars(
        _eager(matching.order_by(Listing.id.desc()).limit(limit).offset(offset))
    ).all()

    return CatalogPage(
        items=[_for_caller(to_catalog_item(row), caller) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def _get_listing(db: Session, listing_id: int) -> Listing:
    """The listing with its item loaded, or a 404."""
    return found_or_404(
        db.scalar(_eager(select(Listing).where(Listing.id == listing_id))),
        "Catalog item not found",
    )


@router.get("/{listing_id}")
def get_catalog_item(
    listing_id: int, db: DbSession, caller: OptionalUser
) -> CatalogItemOut:
    """One catalog entry. Public: it carries no cost basis or location.

    A listing on another platform or sold at auction is not this shop's to
    show -- treated as unknown, the same 404 an unknown id gets, so a caller
    cannot tell "wrong platform" from "does not exist".

    A store listing that is on sale, or that ended **sold**, is public, so a
    buyer's link to a sold item keeps working; it shows the item, Sold and the
    price, never the buyer, the platform or the date. Ids are sequential, so
    this lets a stranger walk every sold item's page one id at a time. The
    owner accepted that: those pages were public while the item was for sale
    (marketplace-listings design, "Decisions").

    A withdrawn or paused listing of the shop's own is served in full to an
    administrator only, as `list_catalog`'s `include_inactive` is. Anyone
    else gets a 410 that says the offer has ended and nothing of what it was:
    serving those would hand a stranger every price and piece ever taken off
    sale without selling.

    A signed-in buyer is also told their own open offer on it, if any.
    """
    listing = _get_listing(db, listing_id)
    if not offering_writes.sellable_in_shop(listing, active_only=False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Catalog item not found"
        )
    if not offering_writes.visible_in_shop(listing) and not is_admin(caller):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This listing is no longer for sale",
        )
    entry = _for_caller(to_catalog_item(listing), caller)
    if caller is not None and caller.role is UserRole.customer:
        entry.open_offer_id = _open_offer_id(db, caller, listing.id)
    return entry


def _open_offer_id(db: Session, user: User, listing_id: int) -> int | None:
    """The buyer's open offer on the listing, unless its step has run out."""
    offer = db.scalar(
        select(BuyerOffer)
        .join(Customer, Customer.id == BuyerOffer.customer_id)
        .where(
            Customer.user_id == user.id,
            BuyerOffer.listing_id == listing_id,
            BuyerOffer.status == BuyerOfferStatus.open,
        )
    )
    if offer is None or buyer_offers.lapsed(offer, utcnow()):
        return None
    return offer.id
