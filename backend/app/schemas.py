# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Pydantic request/response models.

**Classifiers cross the API as codes, not ids.** A client sends
``"item_kind": "bullion"``, never ``"item_kind_id": 3``. Ids are internal and
may differ between installations; codes are the stable contract. The routers
resolve them, and an unknown code is a 422 rather than a silently null column.

**Money and weight are `Decimal`.** They are declared with the precision of
the columns that store them, so a value with more digits or decimal places
than its column holds is a 422 rather than a rounding surprise several layers
down. A JSON number is accepted and read as a decimal; a string such as
``"12.50"`` says exactly what was meant, and is what responses send back.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from . import plates
from .fr_format import fr_district, fr_problem, normalize_fr
from .models import AddressKind, Theme, UserRole
from .store_text import MAX_SALES_HTML, MAX_SALES_HTML_SENT, clean_sales_html

#: A price, cost, fee or reserve in dollars and cents. Never negative, and
#: held to the `NUMERIC(12,2)` columns it is stored in: `decimal_places` must
#: be given alongside `max_digits`, or `1E+11` passes pydantic and fails in
#: PostgreSQL as a `DataError` that nothing turns into a 422.
Money = Annotated[Decimal, Field(ge=Decimal("0"), max_digits=12, decimal_places=2)]

#: A weight in troy ounces, held to the `NUMERIC(12,6)` columns it is stored
#: in for the reason `Money` is held to its own.
Weight = Annotated[Decimal, Field(ge=Decimal("0"), max_digits=12, decimal_places=6)]

#: A fee rate as a fraction of the sale -- 0.1325 is 13.25% -- held to the
#: `NUMERIC(6,4)` columns it is stored in: a fifth decimal place would be
#: rounded away by PostgreSQL while the response reported what was sent.
Rate = Annotated[
    Decimal, Field(ge=Decimal("0"), le=Decimal("1"), max_digits=6, decimal_places=4)
]

#: A note's Coolness Index: a percentage, 0 to 100, two decimal places, held
#: to the `NUMERIC(5,2)` column it is stored in. Optional.
CoolnessIndex = Annotated[
    Decimal | None,
    Field(
        ge=Decimal("0"),
        le=Decimal("100"),
        max_digits=5,
        decimal_places=2,
    ),
]

#: The bounds of a banknote's series year, wherever one is sent. 1690 is the
#: first paper money issued in America, and the collection holds notes back
#: to 1801; 2200 is the same far bound the item years use.
SERIES_YEAR_MIN = 1690
SERIES_YEAR_MAX = 2200

#: Where a note was printed: `dc` (Washington) or `fw` (Fort Worth).
_PRINTING_FACILITY = "^(dc|fw)$"
SeriesYear = Annotated[int, Field(ge=SERIES_YEAR_MIN, le=SERIES_YEAR_MAX)]


def _strip_or_none(value: str | None) -> str | None:
    """Surrounding space is not part of it; nothing left is None."""
    return (value or "").strip() or None


def _name_or_refuse(value: str) -> str:
    """A name without its surrounding space; one with nothing left is refused."""
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    return trimmed


#: The seller's id for the listing an item was bought from -- eBay's item
#: number. Text, as the seller prints it; blank clears it.
SellersItemId = Annotated[
    str | None, Field(max_length=64), AfterValidator(_strip_or_none)
]


def _stripped(value: str | None) -> str | None:
    """Surrounding space is not part of it; blank stays blank, not None."""
    return None if value is None else value.strip()


def _cleaned_html(value: str | None) -> str | None:
    """The HTML the store may show (`app.store_text.clean_sales_html`).

    Measured once cleaned: what a paste brings in and cleaning removes is
    not counted against the description.
    """
    if value is None:
        return None
    cleaned = clean_sales_html(value)
    if len(cleaned) > MAX_SALES_HTML:
        raise PydanticCustomError(
            "sales_description_too_long",
            "The sales description is {length} characters of HTML; it may be "
            "{limit} at most.",
            {"length": len(cleaned), "limit": MAX_SALES_HTML},
        )
    return cleaned


#: The heading the store shows an item by; blank means its description.
StoreTitle = Annotated[str | None, Field(max_length=500), AfterValidator(_stripped)]

#: The store's formatted text for an item, cleaned on arrival.
SalesDescription = Annotated[
    str | None,
    Field(max_length=MAX_SALES_HTML_SENT),
    AfterValidator(_cleaned_html),
]


#: Where a piece stands for grading: to send, sent, or (null) not
#: being considered. Null clears it.
GradingFlag = Literal["send", "sent"] | None

#: The owner's rating of the piece, in their own words; blank clears it.
Rating = Annotated[str | None, Field(max_length=2000), AfterValidator(_strip_or_none)]


def _web_address_or_none(value: str | None) -> str | None:
    """Trimmed; blank is None; otherwise it must be an http(s) address."""
    address = _strip_or_none(value)
    if address is not None and not _HTTP_URL.match(address):
        raise ValueError("must start with http:// or https://")
    return address


#: The web address of the listing an item was bought from -- an eBay, HiBid
#: or Whatnot page. Only http(s), so it can be offered as a link; blank
#: clears it.
ListingUrl = Annotated[
    str | None, Field(max_length=1000), AfterValidator(_web_address_or_none)
]


def _web_link_or_withheld(value: str | None) -> str | None:
    """A stored address as a response offers it: http(s), otherwise None."""
    return value if value is not None and _HTTP_URL.match(value) else None


def _store_link_or_withheld(value: str | None) -> str | None:
    """A stored address as a response offers it: http(s) or `mailto:`, else None."""
    if value is not None and _MAILTO_ADDRESS.match(value):
        return value
    return _web_link_or_withheld(value)


#: A stored web address a response sends for the console to render as a
#: link. Entry refuses anything else, but a row written another way -- an
#: import, an older version, the database directly -- is not re-checked
#: there, and an `href` of `javascript:` runs. So what is not http(s) is
#: withheld rather than sent.
WebLinkOut = Annotated[str | None, AfterValidator(_web_link_or_withheld)]
#: The same, for a seller's address, which may also be `mailto:` (`StoreUrl`).
StoreLinkOut = Annotated[str | None, AfterValidator(_store_link_or_withheld)]
#: A face plate in its stored form (`app.plates.face_plate`): `E82`, `153`,
#: `F` on a large-size note, or `FW E82` for a Fort Worth note.
FacePlate = Annotated[
    str | None, Field(max_length=16), AfterValidator(plates.face_plate)
]
#: A back plate, digits only (`app.plates.back_plate`).
BackPlate = Annotated[
    str | None, Field(max_length=16), AfterValidator(plates.back_plate)
]
#: A National Bank Note's charter number, as printed on it: 1 to 99999.
CharterNumber = Annotated[int | None, Field(ge=1, le=99999)]
#: The bank that issued a National, as written ("The First NB"); trimmed,
#: and blank clears it.
BankName = Annotated[str | None, Field(max_length=200), AfterValidator(_strip_or_none)]
#: The bank's town and state, free text ("Adairville, Kentucky"); trimmed,
#: and blank clears it.
BankTown = Annotated[str | None, Field(max_length=100), AfterValidator(_strip_or_none)]

# --------------------------------------------------------------------------
# Auth / users
# --------------------------------------------------------------------------


class UserCreate(BaseModel):
    """Registration payload. The password is never stored or echoed back."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=255)


class UserOut(BaseModel):
    """A user as the API returns them -- no password material of any kind."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    email_verified: bool
    theme: Theme
    created_at: datetime


class VerifyEmailRequest(BaseModel):
    """The token a verification link carries."""

    token: str


class UserPreferences(BaseModel):
    """What an account may change about itself: its light/dark choice."""

    model_config = ConfigDict(extra="forbid")

    theme: Theme


class TokenPair(BaseModel):
    """The two tokens issued on login: a short access one and a long refresh one."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    """Exchange a refresh token for a new access token."""

    refresh_token: str


class UserUpdate(BaseModel):
    """The fields an administrator may change on someone else's account."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=255)
    role: UserRole | None = None
    is_active: bool | None = None


class AccountCreate(BaseModel):
    """An account an administrator opens for someone else.

    The role has no default. Self-registration can only ever produce a
    customer; here either role is possible, so an administrator is never made
    by a field left out. The password is the administrator's to set and pass
    on out of band, the same as `PasswordSet` -- there is no mail to send an
    invitation with.
    """

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: Annotated[str, Field(max_length=255)] = ""
    role: UserRole
    password: Annotated[str, Field(min_length=8, max_length=128)]


class PasswordSet(BaseModel):
    """A new password, chosen by an administrator.

    There is no mail configuration, so a reset link is not possible. An
    administrator sets the password and tells the person out of band.
    """

    model_config = ConfigDict(extra="forbid")

    password: Annotated[str, Field(min_length=8, max_length=128)]


# --------------------------------------------------------------------------
# Catalog
#
# A catalog entry is a `listing` joined to the `inventory_item` behind it.
# The two are separate tables because an item may be listed, delisted and
# relisted at different prices, and because the public catalog must be able
# to show a listing without exposing the item's cost basis or location. The
# API presents them as one resource, since that is how a shop is operated.
# --------------------------------------------------------------------------


class ImageOut(BaseModel):
    """A stored photograph and the URLs its renditions are served from.

    No URL for the original: public requests are answered only from
    derivatives, which is what keeps a file that somehow retained metadata
    unreachable.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    sha256: str
    media_type: str
    byte_size: int
    width: int | None = None
    height: int | None = None
    captured_at: datetime | None = None
    #: The web address it was fetched from, when it was.
    source_url: WebLinkOut = None
    thumbnail_url: str
    image_url: str


class ImageLinkOut(BaseModel):
    """One photograph as it is filed: the link, and the image it points at.

    Both together because every console surface that lists photographs needs
    both, and a second request per thumbnail is a page that arrives in pieces.
    """

    model_config = ConfigDict(from_attributes=True)

    #: Null for a photograph nobody has filed yet.
    link_id: int | None = None
    inventory_item_id: int | None = None
    item_code: str | None = None
    image_id: int
    image_role: str | None = None
    is_primary: bool = False
    sort_order: int = 0
    captured_at: datetime | None = None
    #: The web address the photograph was fetched from, when it was.
    source_url: WebLinkOut = None
    #: These two names are `routers.images.image_urls`'s own keys, so the
    #: helper can be splatted straight in. It returns `image_url`, not
    #: `web_url` -- matching `ImageOut`, which does the same.
    thumbnail_url: str
    image_url: str


class ImageLinkUpdate(BaseModel):
    """What may change about a filed photograph."""

    model_config = ConfigDict(extra="forbid")

    image_role: str | None = None
    is_primary: bool | None = None
    #: Set after a refusal (app.sale_state).
    acknowledge_for_sale: bool = False


class ImageLinkMove(BaseModel):
    """The item a filed photograph moves to."""

    model_config = ConfigDict(extra="forbid")

    inventory_item_id: int
    #: Set after a refusal (app.sale_state); covers both items.
    acknowledge_for_sale: bool = False


class ImageFromUrl(BaseModel):
    """A photograph to fetch from a web address and file against an item."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2000)
    inventory_item_id: int
    image_role: str | None = None
    is_primary: bool = False
    #: Set after a refusal to say the caller knows the item is for sale.
    acknowledge_for_sale: bool = False


class ImageLinkIn(BaseModel):
    """Filing a photograph against an item."""

    model_config = ConfigDict(extra="forbid")

    inventory_item_id: int
    image_role: str | None = None
    is_primary: bool = False
    #: Its place among the item's photographs; none goes after the last.
    #: Bounded to the INTEGER column it is stored in.
    sort_order: int | None = Field(default=None, ge=-(2**31), le=2**31 - 1)
    #: Set after a refusal to say the caller knows the item is for sale
    #: (app.sale_state). The shop serves an item's primary photograph.
    acknowledge_for_sale: bool = False


class CatalogDescription(BaseModel):
    """What describes a coin to a buyer: its classifiers, grade, years and metal.

    Shared by `CatalogItemOut` and `CatalogMemberOut`, so a coin sold on its
    own and the same coin inside a lot are described by one set of fields.
    Every one is a fact a customer may see; cost basis and storage location
    are not here, and must not be added. Null throughout on a lot listing's
    own entry, because no single value of any of them describes a group.
    """

    item_kind: str | None = None
    country: str | None = None
    denomination: str | None = None
    #: What a buyer reads: Dollar, where `denomination` is usd_coin_1_00. The
    #: shop may not read the vocabulary, so the label comes with the code.
    denomination_label: str | None = None
    bullion_form: str | None = None
    grade: str | None = None
    strike_type: str | None = None
    #: As collectors write it: MS65, PR69+. `grade` is the code alone.
    grade_display: str | None = None
    grading_service: str | None = None
    metal: str | None = None
    #: What a buyer reads: Silver, where `metal` is silver -- and Manganese
    #: Brass where it is manganese_brass. Sent for the same reason as
    #: `denomination_label`.
    metal_label: str | None = None

    year_start: int | None = None
    year_end: int | None = None
    fineness: Decimal | None = None
    gross_weight_ozt: Decimal | None = None
    fine_weight_ozt: Decimal | None = None


class CatalogMemberOut(CatalogDescription):
    """One coin inside a lot, as a buyer sees it.

    The descriptive half of `CatalogItemOut` and nothing else: a member has
    no price, no stock and no listing of its own, because the lot is the one
    thing for sale. Every field here is one a single-item catalog entry
    already shows a customer, so nothing becomes public by being a member --
    and cost basis and storage location are absent for the same reason they
    are absent there.
    """

    model_config = ConfigDict(from_attributes=True)

    inventory_item_id: int
    #: The item's permanent code, as `CatalogItemOut.item_code` is for a coin
    #: sold on its own.
    item_code: str
    title: str
    description: str
    #: The member's sales description, as cleaned HTML; empty for none.
    sales_description: str = ""
    piece_count: int = 1

    #: Renditions of this member's primary photograph, null when it has none
    #: -- the same shape, and the same caveat, as `CatalogItemOut`'s.
    thumbnail_url: str | None = None
    image_url: str | None = None


class CatalogItemOut(CatalogDescription):
    """What a buyer sees: one coin, or one lot of them.

    Deliberately carries no cost basis, storage location or internal catalog
    number -- see `public_catalog` in the database design. The admin views read
    the same shape, so a field cannot be added here for staff and leak to
    customers.

    **A listing offers an item or a lot, never both** (`ck_listing_item_xor_lot`),
    which is why the two item-only fields below are optional: a lot listing's
    `inventory_item_id` is NULL and it has no item code of its own. Its coins
    are in `members`, and the item-describing fields -- kind, grade, metal,
    year -- stay null, because no single value of any of them describes a
    group.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    #: Null on a lot listing; `members` carries the coins instead.
    inventory_item_id: int | None = None
    #: Opaque -- it covers both the listing and the item behind it, so a
    #: caller cannot use it to detect a change to only one of them.
    version: str
    #: The item's permanent code -- stable across sale, return and relisting,
    #: which is what makes it usable on a packing slip and in an audit. Null
    #: on a lot listing: a lot is not an item and has no code.
    item_code: str | None = None
    title: str
    #: The listing's own wording; for an item listing, the item's
    #: description when the listing has none.
    description: str
    #: The item's or lot's sales description, as cleaned HTML: the store's
    #: text under the heading. Empty when it has none.
    sales_description: str = ""
    #: How many objects this entry is: the item's own count for a coin, and
    #: the **sum** of its members' for a lot. Summed rather than counted
    #: because a member may itself be a multi-piece row, and never left at 1
    #: for a group -- a wrong count reads exactly like a genuine single piece.
    piece_count: int = 1

    #: What checkout charges today: a store discount on its days, else the
    #: listing's price (`listing_prices.price_in_effect`).
    price: Decimal
    #: The listing's own price, struck through beside `price`; filled only
    #: while a sale runs, so null before it starts and after it ends.
    regular_price: Decimal | None = None
    #: The sale's last day, inclusive; null when it runs until taken off, and
    #: whenever no sale runs.
    sale_ends: date | None = None
    currency: str
    quantity_available: int
    is_active: bool
    #: Nothing is left to buy: no stock, or the listing ended sold. The page
    #: says Sold and nothing of who bought, where or when.
    is_sold: bool = False

    #: Renditions of the item's primary photograph. Null when it has none --
    #: most of a real collection is unphotographed, and the UI has to cope.
    #: A lot listing's are the lot's main photograph, null when none was
    #: chosen; its members carry theirs.
    thumbnail_url: str | None = None
    image_url: str | None = None
    #: Every photograph chosen for a lot, the main one first; empty for an item.
    lot_photo_urls: list[str] = Field(default_factory=list)

    #: The coins the lot is made of, in item id order -- the one order every
    #: lot reader uses. Empty for a listing that offers a single item, so a
    #: client can read this field without first asking which kind of entry it
    #: holds, and never empty for a lot.
    #:
    #: Past tense once the listing has ended: a lot releases every membership
    #: when it is sold or dissolved, so these are the coins the group **held**
    #: -- after a dissolved lot, one of them may already be on sale again on
    #: its own. `lot_writes.members_held` is what answers that question;
    #: `offered_items`, which answers "offered now", would say none.
    members: list[CatalogMemberOut] = Field(default_factory=list)

    #: Whether the store takes buyers' offers on this listing.
    accepts_offers: bool = False
    #: The signed-in buyer's open offer on this listing, on the detail only;
    #: null for anyone else, and in the list.
    open_offer_id: int | None = None

    created_at: datetime
    #: Null on a sold entry shown to anyone but an administrator: for a sold
    #: listing it is about when it sold, which a buyer is never told.
    updated_at: datetime | None


class CatalogPage(BaseModel):
    """A page of catalog results plus the total matching count."""

    items: list[CatalogItemOut]
    total: int
    limit: int
    offset: int


class ShopStatus(BaseModel):
    """Whether the public shop is open, and how its pages take payment.

    `paypal_client_id` is public by PayPal's design; the secret is never here.
    Unset, payments are off.
    """

    open: bool
    paypal_client_id: str | None
    paypal_env: str


# --------------------------------------------------------------------------
# Customers
# --------------------------------------------------------------------------


#: E.164: a leading +, a country code that cannot start with 0, then digits.
#: Stored whole rather than split into a country code and the rest, because two
#: columns can disagree and this one cannot. The default country code is a
#: presentation concern and belongs in the form, not the database.
_E164 = re.compile(r"^\+[1-9]\d{6,14}$")


def _e164_or_none(value: str | None) -> str | None:
    """Require E.164, so a number is dialable from anywhere.

    A bare '555 1234' is ambiguous the moment the other party is not in the
    same country, and this collection already has overseas buyers in
    prospect. Spaces, brackets, dashes and dots are dropped; empty clears it.
    """
    if value is None or value.strip() == "":
        return None
    compact = re.sub(r"[\s()\-.]", "", value.strip())
    if not _E164.match(compact):
        raise ValueError("phone must be in international form, e.g. +12125551234")
    return compact


class AddressOut(BaseModel):
    """An address as the API returns it.

    The country is not included. `valid_to` is the date the address was
    superseded, null while it is current.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    address_kind: AddressKind
    line1: str
    line2: str | None
    city: str
    region: str | None
    postal_code: str | None
    is_default: bool
    valid_to: object | None


class CustomerOut(BaseModel):
    """A customer and their addresses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None
    display_name: str
    email: EmailStr | None
    phone: str | None
    notes: str | None
    #: When their data was deleted; the row then stands only for its orders.
    erased_at: datetime | None
    addresses: list[AddressOut] = []


class CustomerUpdate(BaseModel):
    """The fields an administrator may correct on a customer record."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = None
    notes: str | None = None

    @field_validator("display_name")
    @classmethod
    def _named(cls, value: str | None) -> str | None:
        """A name sent is trimmed and may not be blank.

        It is how the customer is shown on every order and picked from
        every list; a blank one is a row nobody can find.
        """
        if value is None:
            return None
        return _name_or_refuse(value)

    @field_validator("phone")
    @classmethod
    def _e164(cls, value: str | None) -> str | None:
        """Require E.164 (`_e164_or_none`); empty clears the number."""
        return _e164_or_none(value)


class AddressIn(BaseModel):
    """A new address. Supersedes the previous default of the same kind."""

    model_config = ConfigDict(extra="forbid")

    address_kind: AddressKind = AddressKind.shipping
    line1: Annotated[str, Field(min_length=1, max_length=255)]
    line2: str | None = Field(default=None, max_length=255)
    city: Annotated[str, Field(min_length=1, max_length=128)]
    region: str | None = Field(default=None, max_length=128)
    postal_code: str | None = Field(default=None, max_length=32)
    country: str | None = None
    is_default: bool = True


#: The 50 states and DC: the only places the store ships.
_STATE_CODES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY"
)
US_STATES = frozenset(_STATE_CODES.split())
NON_US_REFUSAL = (
    "The store ships to US addresses only. Message us about shipping elsewhere."
)
_ZIP = r"^\d{5}(-\d{4})?$"
_ZIP_SHAPE = re.compile(_ZIP)
_PHONE = re.compile(r"^[0-9 +\-().]{7,20}$")


def is_us_state(value: str | None) -> bool:
    """Whether `value` is the code of a US state or DC (case and padding aside)."""
    return value is not None and value.strip().upper() in US_STATES


def is_us_zip(value: str | None) -> bool:
    """Whether `value` is a 5-digit ZIP or ZIP+4."""
    return value is not None and _ZIP_SHAPE.match(value) is not None


class ShipToIn(BaseModel):
    """A buyer's US shipping address, as they type it."""

    # Stripped before the length checks, so an all-space line or city is
    # refused exactly as an empty one is.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    line1: Annotated[str, Field(min_length=1, max_length=255)]
    line2: str | None = Field(default=None, max_length=255)
    city: Annotated[str, Field(min_length=1, max_length=128)]
    state: str
    postal_code: Annotated[str, Field(pattern=_ZIP)]
    country: str = "US"

    @field_validator("state")
    @classmethod
    def _state(cls, value: str) -> str:
        """Stripped, uppercased, and one of the 50 states or DC."""
        if not is_us_state(value):
            raise ValueError("state must be a US state or DC, e.g. CT")
        return value.strip().upper()

    @field_validator("country")
    @classmethod
    def _us_only(cls, value: str) -> str:
        """Anything but the US is refused with the store's one sentence."""
        if value.strip().upper() != "US":
            raise PydanticCustomError("non_us", NON_US_REFUSAL)
        return "US"


class ShipToOut(BaseModel):
    """A US shipping address read back."""

    line1: str
    line2: str | None
    city: str
    state: str
    postal_code: str
    #: The country as stored: blank for a console address entered without one.
    country: str


class AccountUpdate(BaseModel):
    """What a buyer may change about their account."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = None

    @field_validator("full_name")
    @classmethod
    def _named(cls, value: str | None) -> str | None:
        """A name sent is trimmed and may not be blank."""
        if value is None:
            return None
        return _name_or_refuse(value)

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        """7 to 20 characters of digits, spaces and `+-().`; empty clears it."""
        if value is None or value.strip() == "":
            return None
        phone = value.strip()
        if not _PHONE.match(phone):
            raise ValueError("phone must be 7 to 20 digits, spaces or + - ( )")
        return phone


class AccountOut(BaseModel):
    """The signed-in buyer's account and what a purchase still needs."""

    full_name: str
    email: str
    email_verified: bool
    phone: str | None
    shipping_address: ShipToOut | None
    missing: list[Literal["email_verified", "phone", "shipping_address"]]


class AccountDeleteIn(BaseModel):
    """The password, asked again before the account and its data are deleted."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(max_length=1024)


class DataDeletedOut(BaseModel):
    """What a deletion left: the orders that keep the name for the tax records."""

    orders_kept: int
    #: For how many years after each order.
    years: int


class SavedMethodOut(BaseModel):
    """A payment method the buyer kept in PayPal's vault, as shown to them."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: Literal["paypal", "venmo", "card"]
    display_hint: str
    is_default: bool


class SetupTokenIn(BaseModel):
    """Which kind of payment method the buyer is about to save."""

    kind: Literal["paypal", "venmo", "card"]


class SetupTokenOut(BaseModel):
    """PayPal's setup token for the buyer's browser to approve."""

    setup_token_id: str


class SavedMethodIn(BaseModel):
    """An approved setup token, to be turned into a saved method."""

    setup_token_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class SavedMethodDefaultIn(BaseModel):
    """Make a saved method the default; there is no way to unset one."""

    is_default: Literal[True]


# --------------------------------------------------------------------------
# Orders
# --------------------------------------------------------------------------


class OrderLineIn(BaseModel):
    """One line of an order: which listing, how many, and the price seen.

    `expected_price` is the listing's price as the buyer's cart showed it.
    When sent, checkout refuses the line, 409, if the price has changed since.
    """

    listing_id: int
    quantity: int = Field(ge=1)
    expected_price: Money | None = None


def _refuse_duplicate_listings(listing_ids: list[int]) -> None:
    """Refuse the same listing twice in one order.

    Two lines for one listing would each be checked against stock separately,
    so together they could pass while overselling it.
    """
    if len(set(listing_ids)) != len(listing_ids):
        raise ValueError("each listing_id may appear at most once per order")


class OrderCreate(BaseModel):
    """An order as placed. At least one line, at most 50, and no listing twice.

    Capped because checkout locks every listing named, in one transaction.
    """

    items: list[OrderLineIn] = Field(min_length=1, max_length=50)
    #: The total the buyer was shown. When sent, checkout refuses, 409, if the
    #: order now comes to something else.
    expected_total: Money | None = None

    @field_validator("items")
    @classmethod
    def no_duplicate_listings(cls, items: list[OrderLineIn]) -> list[OrderLineIn]:
        """Refuse the same listing twice in one order."""
        _refuse_duplicate_listings([item.listing_id for item in items])
        return items


class PayMethodIn(BaseModel):
    """How the buyer means to pay an order already placed.

    `save_method` asks PayPal to keep the method for next time; during a
    purchase that is for a card only.
    """

    save_method: bool = False
    method: Literal["paypal", "venmo", "card"] = "paypal"


class CheckoutPayIn(PayMethodIn, OrderCreate):
    """A cart to pay for through PayPal, and how the buyer means to pay."""


class CheckoutOut(BaseModel):
    """The order placed and the PayPal order the buyer approves."""

    order_id: int
    paypal_order_id: str


class QuoteOut(BaseModel):
    """What an order would cost, and what the account still lacks to place it."""

    subtotal: Decimal
    shipping: Decimal
    #: How much of `shipping` is insurance; already in it.
    insurance: Decimal
    tax: Decimal
    total: Decimal
    missing: list[Literal["email_verified", "phone", "shipping_address"]]


class AdminOrderLineIn(BaseModel):
    """A line an administrator enters. No price means the listing's price."""

    model_config = ConfigDict(extra="forbid")

    listing_id: int
    quantity: int = Field(ge=1)
    unit_price: Money | None = None


class AdminOrderCreate(BaseModel):
    """An order an administrator places for a customer."""

    model_config = ConfigDict(extra="forbid")

    items: list[AdminOrderLineIn] = Field(min_length=1)
    notes: str | None = None

    @field_validator("items")
    @classmethod
    def no_duplicate_listings(
        cls, items: list[AdminOrderLineIn]
    ) -> list[AdminOrderLineIn]:
        """Refuse the same listing twice in one order."""
        _refuse_duplicate_listings([item.listing_id for item in items])
        return items


class OrderItemOut(BaseModel):
    """An order line as stored, with the price frozen at purchase time."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    listing_id: int
    #: What was bought, as it was called when it was sold.
    title: str
    quantity: int
    unit_price: Decimal
    #: The item and listing as sold (app.sale_snapshot). Console only: it
    #: holds costs. None for a shopper, and on a line that carries none.
    snapshot: dict[str, object] | None = None
    #: Whether the listing this line bought from has ended -- a lot bought in
    #: the shop, or any outside sale. Canceling an unshipped order with such
    #: a line is refused (`order_writes._no_stock_to_return`); the console
    #: reads this to gray the option out instead of offering it and failing.
    listing_ended: bool = False


class PaymentRefundOut(BaseModel):
    """One refund made against a payment."""

    amount: Decimal
    #: `console` or `paypal`: where the refund was made.
    source: str
    refunded_at: datetime


class PaymentDisputeOut(BaseModel):
    """One dispute the buyer opened with PayPal over a payment."""

    reason: str | None
    status: str
    opened_at: datetime
    resolved_at: datetime | None


class PaymentOut(BaseModel):
    """A payment for an order, with its refunds and disputes. Console only."""

    method: str | None
    display_hint: str | None
    amount: Decimal
    status: str
    captured_at: datetime | None
    refunds: list[PaymentRefundOut]
    disputes: list[PaymentDisputeOut]
    #: What may still be refunded; zero unless the payment was captured.
    refundable: Decimal
    #: A `created` payment whose capture PayPal holds as PENDING: money PayPal
    #: may still take, so the order must not be canceled.
    pending: bool = False


class AttentionClear(BaseModel):
    """Mark an order's attention note handled."""

    model_config = ConfigDict(extra="forbid")

    #: The version the order was read at; a mismatch is a 409.
    version: int


class OrderOut(BaseModel):
    """An order and its lines."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    #: Who placed it. A customer only ever sees their own orders, so this adds
    #: nothing they did not know; the management console needs it to say who.
    customer_name: str
    customer_email: str | None
    #: The platform this order sold on. Safe for a shopper: which platform a
    #: sale happened on is not staff-only, and a store order simply reads
    #: `store`.
    sales_venue_code: str
    sales_venue_name: str
    status: str
    total_amount: Decimal
    #: What the total is made of: the lines, shipping, and sales tax.
    subtotal_amount: Decimal
    shipping_amount: Decimal
    #: How much of `shipping_amount` is insurance; already in it.
    insurance_amount: Decimal
    tax_amount: Decimal
    #: Where it ships, when the order was priced for an address.
    shipping_address: ShipToOut | None = None
    placed_at: datetime
    items: list[OrderItemOut]
    version: int
    notes: str | None
    #: The account that entered the order, when known.
    placed_by_email: str | None
    #: A paid order whose total changed after it was paid. Payments are not
    #: recorded, so this prompts a person; it never charges or refunds.
    payment_adjustment_due: bool
    #: PayPal has captured a payment for the order. The console offers Refund
    #: instead of Paid, Refunded and Canceled for it.
    paid_by_paypal: bool = False
    #: What the captured payment was made with: its hint, else its kind's name.
    paid_with: str | None = None
    #: Why the owner must look at the order, until marked handled. Console
    #: only: a shopper's own view carries none.
    attention: str | None = None
    #: The order's payments with their refunds and disputes. Console only:
    #: empty in a shopper's view.
    payments: list[PaymentOut] = Field(default_factory=list)
    #: PayPal holds the order's capture as PENDING: paid for, not yet cleared.
    #: Shown to the buyer too; it says nothing they did not do.
    payment_pending: bool = False
    #: An unpaid order an accepted offer placed: when it must be paid by
    #: (the acceptance plus `buyer_offers.PAY_HOURS`), while the buyer may
    #: pay it now -- no payment of it under way -- else None.
    pay_by: datetime | None = None
    #: An accepted offer's order whose charge of the saved method PayPal has
    #: not yet confirmed (`buyer_offers.charge_pending_orders`): nothing to
    #: pay meanwhile. Shown to the buyer too.
    charge_pending: bool = False


class OrderRevisionLineIn(BaseModel):
    """A line of an order's desired contents, at the price it should carry."""

    model_config = ConfigDict(extra="forbid")

    listing_id: int
    quantity: int = Field(ge=1)
    unit_price: Money


class OrderRevision(BaseModel):
    """An order's complete desired contents, and the version they were read at."""

    model_config = ConfigDict(extra="forbid")

    version: int
    customer_id: int
    items: list[OrderRevisionLineIn] = Field(min_length=1)
    notes: str | None = None

    @field_validator("items")
    @classmethod
    def no_duplicate_listings(
        cls, items: list[OrderRevisionLineIn]
    ) -> list[OrderRevisionLineIn]:
        """Refuse the same listing twice in one order."""
        _refuse_duplicate_listings([item.listing_id for item in items])
        return items


class OrderStatusUpdate(BaseModel):
    """Advance an order to another status, by `sales_order_status` code."""

    model_config = ConfigDict(extra="forbid")

    #: A `sales_order_status` code: pending, paid, packed, shipped,
    #: delivered, canceled, refunded.
    status: str = Field(min_length=1, max_length=64)
    #: The version the order was read at; a mismatch is a 409, so a status
    #: chosen from a stale page is not applied over a change never seen.
    version: int


class RefundIn(BaseModel):
    """A refund from the console, sent to PayPal against the order's capture."""

    model_config = ConfigDict(extra="forbid")

    #: How much to give back; None gives back all that is left.
    amount: Money | None = None
    #: The version the order was read at; a mismatch is a 409.
    version: int


class RefundOut(OrderOut):
    """The order after a console refund, and what PayPal refunded."""

    #: What PayPal says it refunded, and what was recorded.
    refunded_amount: Decimal
    #: What the console asked for.
    asked_amount: Decimal
    #: Set when PayPal refunded another amount than was asked: a retry
    #: answered with the refund an earlier, unanswered try had made.
    refund_note: str | None = None


class OrderChangeOut(BaseModel):
    """One row of an order's history, with who made it and which line."""

    id: int
    changed_at: datetime
    changed_by_email: str | None
    change: str
    listing_id: int | None
    listing_title: str | None
    from_value: str | None
    to_value: str | None


# --------------------------------------------------------------------------
# Reference vocabularies
# --------------------------------------------------------------------------


class ReferenceValueOut(BaseModel):
    """One classifier, shaped for a dropdown.

    `code` is what gets submitted, `label` is what a person reads. Table
    specific columns arrive in `extra` rather than being flattened, so a client
    can show a denomination's face value or an error type's `applies_to`
    without the API needing a response model per table.
    """

    code: str
    label: str
    sort_order: int
    source: str
    #: False for a retired value, which only include_inactive lists.
    is_active: bool = True
    #: False for a value the application looks up by its code, which may be
    #: renamed but not retired.
    retirable: bool = True
    extra: dict[str, object] = Field(default_factory=dict)
    #: Other names people use for it ("Mercury", "Legal Tender"), which
    #: search and the pickers also recognize.
    aliases: list[str] = Field(default_factory=list)
    #: Shipped aliases someone removed, listed only with include_inactive so
    #: the console can offer them back.
    retired_aliases: list[str] = Field(default_factory=list)


class ReferenceFieldOut(BaseModel):
    """One of a vocabulary's own columns, as a form asks for it."""

    #: The key it is sent under in `extra`. A column naming another
    #: vocabulary goes by that column's name less `_id`, and takes a code.
    name: str
    label: str
    #: `text`, `integer`, `decimal`, `boolean`, `choice` (one of `choices`)
    #: or `reference` (a code from `table`).
    kind: str
    #: A value cannot be added without it.
    required: bool = False
    choices: list[str] = Field(default_factory=list)
    table: str | None = None
    max_length: int | None = None


class ReferenceTableOut(BaseModel):
    """One vocabulary, ordered as a picker should show it."""

    table: str
    values: list[ReferenceValueOut]
    #: The vocabulary's own columns, beyond code, label and position.
    fields: list[ReferenceFieldOut] = Field(default_factory=list)
    #: False for a vocabulary the application acts on value by value: one
    #: added to it would be a value nothing knows what to do with.
    addable: bool = True
    #: True when the values are in a meaningful order (`sort_order`) rather
    #: than alphabetical: grades, denominations, lifecycles. The Vocabularies
    #: page offers to change the order only for these.
    sequenced: bool = False


# --------------------------------------------------------------------------
# Splitting a lot into its pieces
# --------------------------------------------------------------------------


class SplitPieceIn(BaseModel):
    """One piece to create when breaking a lot apart."""

    model_config = ConfigDict(extra="forbid")

    source_title: str = Field(min_length=1, max_length=500)
    piece_count: int = Field(default=1, ge=1, le=2**31 - 1)
    #: The value of ONE piece, on whatever basis the caller chose -- face
    #: value, melt, a catalog price. Required in `relative` mode, ignored in
    #: `equal`. What it measures is the caller's decision; this only divides
    #: the cost in proportion to it.
    relative_value: Decimal | None = Field(default=None, ge=0)
    #: Classifier overrides for this piece, by code. A mint set's pieces have
    #: different denominations from each other and from the set.
    denomination: str | None = Field(default=None, max_length=64)
    #: A number (65, 64+) or a compound grade (MS65, PR69+), which is split
    #: into the number and `strike_type`.
    grade: str | None = Field(default=None, max_length=64)
    strike_type: str | None = Field(default=None, max_length=64)
    metal: str | None = Field(default=None, max_length=64)
    #: The piece's design series, by code -- each quarter of a set of five
    #: designs is its own. Of the lot's side: a coin lot's pieces take a
    #: coin's series, a note lot's a note's. Omitted, the piece has none.
    series: str | None = Field(default=None, max_length=64)
    year_start: int | None = Field(default=None, ge=-3000, le=2200)
    #: What this piece is, in the owner's words -- "1980 US Proof Set" out of
    #: a lot of nine. Omitted, the piece keeps the lot's description.
    description: str | None = None


class ItemMoveIn(BaseModel):
    """The purchase an item entered on the wrong one belongs on."""

    model_config = ConfigDict(extra="forbid")

    purchase_order_id: int
    #: The version read before moving: a move made against an item changed
    #: since is a 409, as an edit is.
    version: int


class SplitRequest(BaseModel):
    """How to break a lot into pieces, and how to divide its cost."""

    model_config = ConfigDict(extra="forbid")

    #: `equal` divides the cost evenly per piece; `relative` divides it in
    #: proportion to each piece's `relative_value`.
    mode: str = Field(default="equal", pattern="^(equal|relative)$")
    pieces: list[SplitPieceIn] = Field(min_length=2)
    #: Set after a refusal to say the caller knows the lot is offered
    #: somewhere (app.sale_state). An order refuses the split regardless.
    acknowledge_for_sale: bool = False


class SplitResultOut(BaseModel):
    """What the split produced, with the arithmetic laid out to be checked."""

    parent_item_code: str
    mode: str
    #: What the lot cost, and what the pieces cost. `item_cost` and
    #: `shipping_cost` always reconcile exactly.
    parent_cost: Decimal
    allocated_cost: Decimal
    parent_shipping: Decimal
    allocated_shipping: Decimal
    #: Taxes are generated per row at a fixed rate, so the sum of the pieces'
    #: rounded taxes can differ from the lot's by a cent or two. Reported
    #: rather than hidden -- see the note in the split endpoint.
    parent_total_cost: Decimal
    allocated_total_cost: Decimal
    total_cost_difference: Decimal
    pieces: list[InventoryItemOut]


class TakeOutRequest(BaseModel):
    """How many pieces to take out of a roll, tube or lot, as one new item."""

    model_config = ConfigDict(extra="forbid")

    #: At least one, and fewer than the item holds (`splitting.take_out`).
    count: int = Field(default=1, ge=1, le=2**31 - 1)
    #: Set after a refusal to say the caller knows the item is offered
    #: somewhere (app.sale_state). An order refuses it regardless.
    acknowledge_for_sale: bool = False


class TakeOutOut(BaseModel):
    """What a take-out left and what it made."""

    #: The item taken from: its code, and what it holds and carries now.
    item_code: str
    piece_count: int
    item_cost: Decimal
    shipping_cost: Decimal
    #: The new item of the pieces taken out.
    piece: InventoryItemOut


class UndoSplitPieceOut(BaseModel):
    """A piece that undoing a split deletes, and what goes with it."""

    item_code: str
    description: str
    #: Fields changed on it since the split, as the item's History names them.
    changed: list[str]
    photographs: int


class UndoSplitOut(BaseModel):
    """What undoing a lot's split does, or has done."""

    item_code: str
    #: What the lot carries as one item again.
    total_cost: Decimal
    pieces: list[UndoSplitPieceOut]


class UndoSplitRequest(BaseModel):
    """Undo a split."""

    model_config = ConfigDict(extra="forbid")

    #: Set to say the caller has seen what was entered on the pieces since
    #: the split and gives it up. Without it such a split is not undone.
    discard_changes: bool = False


class InventoryItemOut(BaseModel):
    """An inventory item as staff see it: cost basis included."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    item_code: str
    version: int
    source_title: str
    year_start: int | None = None
    piece_count: int
    item_cost: Decimal
    shipping_cost: Decimal
    sales_tax: Decimal
    total_cost: Decimal
    parent_item_id: int | None = None
    split_at: datetime | None = None


class SerialZipOut(BaseModel):
    """A ZIP code a note's serial starts or ends with (`app.zip_codes`)."""

    code: str
    #: The county most of it lies in, with the state: "Marion County, IN".
    place: str
    #: The letters of the Federal Reserve districts it lies in: "G", "BC".
    districts: str


class ItemAttributeOut(BaseModel):
    """One attribute an item carries."""

    code: str
    label: str
    #: serial, variety, release, verification or qualifier.
    group: str
    #: `derived` (read by a rule) or `manual`.
    source: str
    #: The rule that read it: `serial_pattern`, `attribute_rule`, `no_cost`.
    derived_by: str | None = None


class SaleUseOut(BaseModel):
    """One reason an item is for sale: a listing, or an open order."""

    kind: str
    id: int
    text: str


class ItemSaleOut(BaseModel):
    """One sale of an item: the order line, and the item as it was sold.

    **`quantity` and `unit_price` are the *line*'s, not the coin's.** For a
    lot line they describe the whole group -- one lot at 1,000.00 -- so every
    member of a three-coin lot would otherwise report the whole price as its
    own. `sales_lot_id` says the line was a group sale, and `share_amount`
    is what this coin was actually credited with inside it. A reader showing
    money against one coin wants `share_amount` whenever it is there.
    """

    order_id: int
    status: str
    placed_at: datetime
    customer_name: str
    #: The line's quantity and unit price -- the lot's, for a lot line.
    quantity: int
    unit_price: Decimal
    #: The lot this line sold, or null for an ordinary item sale. The one
    #: field that says "this coin went out inside a group".
    sales_lot_id: int | None = None
    #: This coin's share of the line, cost-weighted by `total_cost`
    #: (`order_writes._sync_shares`). It equals the line total for an item
    #: sale and is a fraction of it for a lot member. Null only for a line
    #: that has no share rows, which `_sync_shares` allows for.
    #: A `Decimal` on a Pydantic model, so it crosses the wire as a string.
    share_amount: Decimal | None = None
    #: The item and listing when the line was made; None on a line that
    #: carries no snapshot.
    snapshot: dict[str, object] | None = None
    snapshot_at: datetime | None = None


class FieldChangeOut(BaseModel):
    """A field's most recent change by a person's edit: who, and when."""

    by: str | None
    at: datetime


class SuggestedDescriptionOut(BaseModel):
    """A description composed from an item's saved record (`app.item_descriptions`).

    Empty when the record holds nothing to describe.
    """

    description: str


class ItemHistoryEventOut(BaseModel):
    """One entry in an item's history (`app.item_history`).

    `kind` says which log it came from: `field` (an edit, `field` naming the
    field as the editor does), `status` or `location`. Values are shown as a
    person reads them -- a classifier's label, a location's name -- and may
    be a list, for `attributes`. `old_value` is null on an item's first
    status and first location.
    """

    kind: Literal["field", "status", "location"]
    field: str
    old_value: Any = None
    new_value: Any = None
    by: str | None
    at: datetime
    note: str | None = None
    arrived_on: date | None = None


class CatalogNumber(BaseModel):
    """A number a catalog gives an item: Criswell NC-125, Pick 123a.

    `catalog` is a code of the `catalog` vocabulary; `number` is text as the
    catalog prints it, trimmed. Both directions: the item detail sends these
    and an edit sends them back.
    """

    model_config = ConfigDict(extra="forbid")

    catalog: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]
    number: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class CertificationOut(BaseModel):
    """One grading certificate of an item, with its recorded population."""

    cert_number: str
    #: A `grading_service` code, or null when none was recorded.
    grading_service: str | None = None
    #: How many the service has graded at this grade, and higher, as read
    #: off the cert page on `pop_as_of`. Typed by the owner, never fetched.
    pop_at_grade: int | None = None
    pop_higher: int | None = None
    pop_as_of: date | None = None
    #: The full-size image of the holder's front and back on the grading
    #: service's image host, as the PMG or NGC certs import recorded them. Read
    #: only: shown as links, never fetched.
    image_front_url: str | None = None
    image_back_url: str | None = None
    #: The grading service's guide value, and the day it was read.
    price_guide: Decimal | None = None
    price_guide_as_of: date | None = None


class CertPopulationIn(BaseModel):
    """A certificate's population, all three fields replaced together.

    Together because they are one reading: a count kept beside the date of a
    different reading would say something nobody read. Null clears a field.
    """

    model_config = ConfigDict(extra="forbid")

    pop_at_grade: int | None = Field(default=None, ge=0, le=2**31 - 1)
    pop_higher: int | None = Field(default=None, ge=0, le=2**31 - 1)
    pop_as_of: date | None = None


class CertPriceGuideIn(BaseModel):
    """A certificate's price guide: the value and the day it was read, together.

    One reading, as a population is: a value kept beside the date of another
    reading would say something nobody read. Null clears a field.
    """

    model_config = ConfigDict(extra="forbid")

    price_guide: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2
    )
    price_guide_as_of: date | None = None


class ItemDetailOut(InventoryItemOut):
    """One item, with everything the edit form needs in one round trip.

    `lot_claims` is *derived* by comparing the item to its parent and says
    what the lot claimed -- it cannot drift out of sync because it is
    recomputed.
    """

    #: The lot this piece came out of, if any. Only a split lot's pieces
    #: have one: no parent is the normal state, not an orphan.
    parent_item_code: str | None = None
    #: Whether that lot is split now. A roll that pieces are taken out of is
    #: their lot and is not split: there is nothing to undo.
    parent_split: bool = False
    #: The pieces a split lot became, oldest first; empty for anything else.
    piece_codes: list[str] = Field(default_factory=list)
    #: What the lot said, for the fields a piece inherits. The form shows
    #: these beside the item's own values, so it is always visible what is
    #: being overridden and what is still only the seller's word.
    lot_claims: dict[str, object] = Field(default_factory=dict)
    #: Fields holding a default filled from known facts, as column to the rule
    #: that filled it (`note_type_id`: `note_issue`). The form marks them as
    #: suggestions; saving one by hand makes it the person's.
    derived: dict[str, str] = Field(default_factory=dict)
    #: The purchase it was bought on, read-only here: the editor links to it,
    #: and the purchase's own page changes its number.
    purchase_order_id: int | None = None
    order_number: str | None = None
    vendor: str | None = None
    #: The seller's id for the listing it was bought from -- eBay's item
    #: number (`app.ebay_orders`).
    sellers_item_id: str | None = None
    #: The web address of the listing it was bought from.
    listing_url: str | None = None
    #: Where it is kept (`/api/storage-locations`); None when not recorded.
    storage_location_id: int | None = None

    # -- the rest of EDITABLE_SCALARS: not on InventoryItemOut, which is the
    # shape a split's pieces come back as and has no reason to carry these.
    description: str = ""
    #: The store's heading for the item; empty means its description.
    store_title: str = ""
    #: The store's formatted text for the item, as cleaned HTML.
    sales_description: str = ""
    #: The owner's rating, in their own words; never shown to a buyer.
    rating: str | None = None
    #: `send`, `sent`, or None when the piece is not being considered for
    #: grading.
    grading_flag: GradingFlag = None
    year_end: int | None = None
    #: The piece has no date at all, as distinct from a year not recorded.
    no_date: bool = False
    fineness: Decimal | None = None
    gross_weight_ozt: Decimal | None = None
    fine_weight_ozt: Decimal | None = None
    weight_note: str | None = None
    #: The target price, as last recorded: what the owner means to sell the
    #: item for. The item editor sets it, and the offer dialog shows it
    #: beside cost when pricing.
    numismatic_value: Decimal | None = None
    tax_rate: Decimal
    tax_includes_shipping: bool
    #: The rate a new item would be stamped with today. The form's "No sales
    #: tax charged" box restores it when unticked on an item recorded as
    #: untaxed, which has no non-zero rate of its own to go back to.
    default_tax_rate: Decimal

    # -- every classifier the edit form can set, by code. Without these the
    # form's dropdowns have nothing to preselect: a coin already graded MS65
    # would show an empty Grade box, and saving from it would overwrite the
    # grade with nothing.
    item_kind: str | None = None
    country: str | None = None
    denomination: str | None = None
    bullion_form: str | None = None
    #: What kind of set: proof set, mint set, mixed sets... (`set_form`).
    set_form: str | None = None
    grade: str | None = None
    strike_type: str | None = None
    #: As collectors write it: MS65, PR69+. `grade` is the code alone.
    grade_display: str | None = None
    grade_designation: str | None = None
    grading_service: str | None = None
    #: The holder's certificate numbers, oldest first. Usually one; a lot
    #: of certified pieces carries several.
    cert_numbers: list[str] = Field(default_factory=list)
    #: The same certificates, with the population the owner recorded for
    #: each (`PUT .../certifications/{cert_number}/population`).
    certifications: list[CertificationOut] = Field(default_factory=list)
    #: The numbers other catalogs give the item, as recorded, oldest first.
    #: A note's Friedberg number is `friedberg_number`, not one of these.
    catalog_numbers: list[CatalogNumber] = Field(default_factory=list)
    metal: str | None = None
    series: str | None = None
    storage_form: str | None = None
    authenticity: str | None = None
    status: str | None = None
    disposition: str | None = None

    # -- the coin's own detail; null for a note, or where not recorded.
    #: The mint mark's code (`S`, `CC`); `P` is Philadelphia.
    mint: str | None = None
    variety: str | None = None

    # -- the note's currency detail; all null for anything but a note.
    note_type: str | None = None
    seal_color: str | None = None
    fed_district: str | None = None
    signature_combination: str | None = None
    series_year: int | None = None
    series_letter: str | None = None
    #: A note's, or a bullion item's own (on its coin detail).
    serial_number: str | None = None
    face_plate_number: str | None = None
    back_plate_number: str | None = None
    #: `dc` (Washington) or `fw` (Fort Worth); None when not known.
    printing_facility: str | None = None
    #: Typed by the owner: a percentage with two decimals, and a star run's size.
    coolness_index: Decimal | None = None
    star_run_size: int | None = None
    #: A National Bank Note's charter, issuing bank and its town, as typed.
    charter_number: int | None = None
    bank_name: str | None = None
    bank_town: str | None = None
    #: The Friedberg number attached to the note, if any. Set through
    #: `POST`/`DELETE /inventory/{id}/friedberg`, never by a PATCH.
    friedberg_id: int | None = None
    friedberg_number: str | None = None
    #: unknown, proposed, confirmed or conflicting; None for anything but a note.
    friedberg_status: str | None = None
    #: Whether the attached catalog row has been confirmed by anyone.
    friedberg_verified: bool | None = None
    #: What the series and back plate say (`app.mule_rules`): a mule, not
    #: one, or None where no rule speaks. The Friedberg lookup narrows by it.
    mule_by_plates: bool | None = None

    #: Each field's most recent change by an edit, keyed by field: who made
    #: it and when (`item_field_change`). The editor names them when it warns
    #: about a field changed elsewhere. A field never edited has no entry.
    last_changes: dict[str, FieldChangeOut] = Field(default_factory=dict)

    #: What the item is beyond its grade: Star Note, No Motto, First Strike.
    #: Removed ones are not listed.
    attributes: list[ItemAttributeOut] = Field(default_factory=list)
    #: Why the item is up for sale, if it is: a save then needs
    #: `acknowledge_for_sale` (app.sale_state).
    sale_state: list[SaleUseOut] = Field(default_factory=list)
    #: The ZIP codes the saved serial starts or ends with, for the editor to
    #: show beside the attributes: start first, each once. A note only.
    serial_zips: list[SerialZipOut] = Field(default_factory=list)


#: One certificate number: text, since serials carry leading zeros and
#: letters; surrounding spaces dropped, and never blank.
CertNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]


# --------------------------------------------------------------------------
# PMG certs import: saved cert pages -> population and a National's bank
# --------------------------------------------------------------------------


class PmgCertRowOut(BaseModel):
    """One note a saved cert page matched: what it holds, and what the page says.

    `new_*` is the page's reading; None where it says nothing -- no
    population on a page PMG did not grade, no bank unless the note is a
    National and its description splits (`app.pmg_cert.national_bank`), no
    grade unless the note was matched by serial, holds none, and PMG's
    maps to exactly one note grade.
    """

    item_id: int
    item_code: str
    description: str
    #: "cert": the note holds the page's certificate. "serial": no note does,
    #: and this one has the page's serial; the certificate is offered to it.
    matched_by: Literal["cert", "serial"]
    #: The serial looked for, as PMG prints it (the Treasury's, on a National).
    serial: str
    #: The note's grading service now, by code.
    grading_service: str | None
    #: The certificate as the item holds it, with or without its dash; for a
    #: note matched by serial, PMG's, the one to record.
    cert_number: str
    #: The certificate as PMG writes it, `INVOICE-LINE`.
    cert: str
    #: PMG's grade, as its page gives it ("30 EPQ").
    grade: str
    #: An offer or an unshipped order holds it: a bank change needs saying so.
    for_sale: bool
    pop_at_grade: int | None
    pop_higher: int | None
    pop_as_of: date | None
    new_pop_at_grade: int | None
    new_pop_higher: int | None
    bank_name: str | None
    bank_town: str | None
    new_bank_name: str | None
    new_bank_town: str | None
    #: The note grade PMG's maps to ("N30"), its label, and the paper
    #: quality ("EPQ"), offered as a choice of its own.
    new_grade: str | None
    new_grade_label: str | None
    new_grade_designation: str | None
    #: The certificate's image addresses now (None for a note matched by
    #: serial, which holds no certificate yet), and the page's: the
    #: full-size front and back on PMG's image host, None where the page
    #: links no image of this note.
    image_front_url: str | None = None
    image_back_url: str | None = None
    new_image_front_url: str | None = None
    new_image_back_url: str | None = None


class PmgCertMissOut(BaseModel):
    """A page that matched no note, and why."""

    cert: str
    reason: str


class PmgCertPreviewOut(BaseModel):
    """What the saved cert pages would change, before anything is written."""

    #: The cert pages read from the file.
    pages: int
    rows: list[PmgCertRowOut]
    #: The pages that matched no note, by cert or by serial, in the file's
    #: order.
    unmatched: list[PmgCertMissOut]


class PmgPopulationIn(BaseModel):
    """A cert page's population, as the preview read it."""

    model_config = ConfigDict(extra="forbid")

    pop_at_grade: int = Field(ge=0, le=2**31 - 1)
    pop_higher: int = Field(ge=0, le=2**31 - 1)


class PmgBankIn(BaseModel):
    """A National's bank and town to write, and what the preview showed it held.

    `was_*` is the note's value when the preview was read: a value changed
    since is not overwritten unseen.
    """

    model_config = ConfigDict(extra="forbid")

    bank_name: BankName = None
    bank_town: BankTown = None
    was_bank_name: BankName = None
    was_bank_town: BankTown = None


class PmgRecordCertIn(BaseModel):
    """Record PMG's certificate on a note the preview matched by serial.

    `serial` is the one the preview matched (`app.pmg_cert.wanted_serial`):
    the note must still be the only one with it. With no grading service the
    note is given PMG's. `grade` and `grade_designation`, when chosen, set a
    grade the note does not yet have.
    """

    model_config = ConfigDict(extra="forbid")

    serial: str = Field(min_length=1, max_length=64)
    grade: str | None = Field(default=None, max_length=32)
    grade_designation: str | None = Field(default=None, max_length=32)


#: An image address as sent; `routers.pmg_certs` accepts only PMG's own
#: full-size ones (`app.pmg_cert.image_cert`).
ImageUrl = Annotated[str, StringConstraints(max_length=2000)]


class PmgImagesIn(BaseModel):
    """A certificate's image addresses to write, and what the preview showed.

    `was_*` is the certificate's when the preview was read: addresses
    changed since are not overwritten unseen.
    """

    model_config = ConfigDict(extra="forbid")

    front_url: ImageUrl
    back_url: ImageUrl
    was_front_url: ImageUrl | None = None
    was_back_url: ImageUrl | None = None


class PmgCertChangeIn(BaseModel):
    """The changes chosen for one note: population, bank, image addresses.

    `record_cert` first, for a note matched by serial: `cert_number` is then
    PMG's, recorded on it, and the population and images are written to it.
    """

    model_config = ConfigDict(extra="forbid")

    item_id: int
    cert_number: CertNumber
    population: PmgPopulationIn | None = None
    bank: PmgBankIn | None = None
    images: PmgImagesIn | None = None
    record_cert: PmgRecordCertIn | None = None


class PmgCertApplyIn(BaseModel):
    """The chosen changes, written together in one transaction.

    A malformed change or a bank moved since the preview writes none of
    them; a note matched by serial that moved since is left out, and named
    in the answer's `refused` (`routers.pmg_certs.apply`).
    """

    model_config = ConfigDict(extra="forbid")

    #: The day the pages were saved: the population's `pop_as_of`.
    pop_as_of: date
    changes: list[PmgCertChangeIn] = Field(max_length=5000)
    #: Required, as true, to change the bank of a note that is for sale.
    acknowledge_for_sale: bool = False


class PmgCertRefusedOut(BaseModel):
    """A note matched by serial that was not changed, and why."""

    item_code: str
    cert: str
    reason: str


class PmgCertApplyOut(BaseModel):
    """What the import wrote, and the notes it left alone."""

    populations: int
    banks: int
    #: Certificates whose image addresses were written.
    images: int
    #: Certificates recorded on notes matched by serial.
    certs: int
    grades: int
    #: The items changed, by code, in the order sent.
    items: list[str]
    #: Notes matched by serial that changed since the preview: not written.
    refused: list[PmgCertRefusedOut]


# --------------------------------------------------------------------------
# NGC certs import: saved cert-lookup pages -> population, price guide, images
# --------------------------------------------------------------------------


class NgcCertRowOut(BaseModel):
    """One NGC certificate of the collection a saved page names, and what it says.

    `new_*` is the page's reading; None where it says nothing -- a page
    with no population ("View"), no price guide ("Not Available"), or no
    full-size photograph of each side. A certificate NGC did not find
    (`found` false) has no reading at all.
    """

    item_id: int
    item_code: str
    description: str
    #: The certificate as the item holds it, with or without its hyphen.
    cert_number: str
    #: The certificate as NGC prints it.
    cert: str
    #: False when NGC's page said it does not know the certificate.
    found: bool
    #: The day the page was read; None for a capture that did not say.
    read: date | None
    #: The file the page came from, by name, as uploaded.
    file: str
    #: NGC's description and grade, as its page gives them.
    ngc_description: str
    grade: str
    #: The item's grade as recorded ("MS69", "PF (Proof) 68"); None if none.
    recorded_grade: str | None
    #: Whether NGC's grade is the one recorded, number and strike; None when
    #: either is missing or NGC's has no Sheldon number to compare by.
    grade_agrees: bool | None
    #: How many items of the collection hold this certificate: more than
    #: one is almost always a typing slip, or a lot not yet split.
    holders: int = 1
    pop_at_grade: int | None
    pop_higher: int | None
    pop_as_of: date | None
    new_pop_at_grade: int | None
    new_pop_higher: int | None
    price_guide: Decimal | None
    price_guide_as_of: date | None
    new_price_guide: Decimal | None
    #: As NGC prints it: "$25.00*", "Not Available"; empty when it prints none.
    new_price_guide_text: str
    image_front_url: str | None
    image_back_url: str | None
    new_image_front_url: str | None
    new_image_back_url: str | None


class NgcCertMissOut(BaseModel):
    """A certificate on one side only: a page's, or the collection's."""

    cert: str
    #: The item holding it, for one the files do not name; None for a page.
    item_code: str | None = None


class NgcSkippedOut(BaseModel):
    """A saved record no certificate was read from, and why."""

    file: str
    #: Its place in the file, counted from 1.
    record: int
    reason: str


class NgcCertPreviewOut(BaseModel):
    """What the saved pages would change, before anything is written."""

    #: Records in the files, and certificates read from them.
    records: int
    pages: int
    rows: list[NgcCertRowOut]
    #: Certificates the files name that no NGC-graded item holds.
    not_in_collection: list[NgcCertMissOut]
    #: The collection's NGC certificates the files do not name.
    not_in_files: list[NgcCertMissOut]
    skipped: list[NgcSkippedOut]


class NgcPopulationIn(BaseModel):
    """A page's population to write, and what the preview showed it held.

    NGC may give no higher count. `was_*` is the certificate's when the
    preview was read: a population changed since is not overwritten unseen.
    """

    model_config = ConfigDict(extra="forbid")

    pop_at_grade: int = Field(ge=0, le=2**31 - 1)
    pop_higher: int | None = Field(default=None, ge=0, le=2**31 - 1)
    was_pop_at_grade: int | None = Field(default=None, ge=0, le=2**31 - 1)
    was_pop_higher: int | None = Field(default=None, ge=0, le=2**31 - 1)
    was_pop_as_of: date | None = None


#: A guide value as a certificate holds it.
PriceGuide = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class NgcPriceGuideIn(BaseModel):
    """A page's guide value to write, and what the preview showed it held.

    `was_*` is the certificate's when the preview was read: a value changed
    since is not overwritten unseen.
    """

    model_config = ConfigDict(extra="forbid")

    price_guide: PriceGuide
    was_price_guide: PriceGuide | None = None
    was_price_guide_as_of: date | None = None


class NgcImagesIn(BaseModel):
    """A certificate's image addresses to write, and what the preview showed.

    `routers.ngc_certs` accepts only NGC's own full-size photographs of the
    certificate (`app.ngc_cert.image_cert`).
    """

    model_config = ConfigDict(extra="forbid")

    front_url: ImageUrl
    back_url: ImageUrl
    was_front_url: ImageUrl | None = None
    was_back_url: ImageUrl | None = None


class NgcCertChangeIn(BaseModel):
    """The changes chosen for one certificate, read on `read`."""

    model_config = ConfigDict(extra="forbid")

    item_id: int
    cert_number: CertNumber
    #: The day the page was read: the population's and price guide's date.
    read: date
    population: NgcPopulationIn | None = None
    price_guide: NgcPriceGuideIn | None = None
    images: NgcImagesIn | None = None


class NgcCertApplyIn(BaseModel):
    """The chosen changes, written together in one transaction."""

    model_config = ConfigDict(extra="forbid")

    changes: list[NgcCertChangeIn] = Field(max_length=5000)


class NgcCertApplyOut(BaseModel):
    """What the import wrote: changes that moved a value, by kind."""

    populations: int
    price_guides: int
    images: int
    #: The items changed, by code, in the order sent.
    items: list[str]


class InventoryItemUpdate(BaseModel):
    """A partial edit to an item, in the item's own vocabulary.

    Not `ListingUpdate` (`app.routers.offers`). That one speaks the shop's
    language -- a listing has a `title` and a `price`, meaning what the shop
    calls the item and what it is offered for. This one speaks the item's:
    `source_title` is what the seller called the item, and `item_cost` is
    what was paid for it. The workbook backup uses these names too, so there
    is one vocabulary at this boundary rather than two.

    Every field optional, and applied with `exclude_unset`, so an omitted
    field is left alone rather than nulled. An unknown field is a 422, not
    dropped: a misspelt field, or one this edit cannot change
    (`purchase_order_id`), would otherwise answer 200 for a change never made.
    """

    model_config = ConfigDict(extra="forbid")

    #: The version read before editing: a conflicting save is a 409 rather
    #: than a silent overwrite. `PATCH /inventory/{id}` needs this or
    #: `base` (422 for neither): an edit made against nothing would
    #: overwrite whatever another save had just written. A dry run
    #: (`ItemSuggestIn`) sends neither; it writes nothing.
    version: int | None = None
    #: The value each field being changed had when the edit began, as
    #: `GET /inventory/{id}` returned it, keyed like the fields sent. With it
    #: a save is merged field by field: a change made elsewhere since then
    #: stops it only if it touched one of these fields (409 naming each, with
    #: both values), and `version` is not compared. Without it, `version`
    #: guards the whole item.
    base: dict[str, Any] | None = None

    source_title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    #: The store's heading for the item; blank, its description is used.
    store_title: StoreTitle = None
    #: The store's formatted text for the item, as HTML; cleaned on
    #: arrival, so what is saved is what the store may show.
    sales_description: SalesDescription = None
    #: The owner's own words about the piece. The search and the passes
    #: read it as evidence, so a wrong word here is corrected here.
    rating: Rating = None
    #: To send for grading, sent, or null: not being considered.
    grading_flag: GradingFlag = None
    #: The seller's id for the listing it was bought from -- eBay's item
    #: number. Text, as the seller prints it; blank clears it.
    sellers_item_id: SellersItemId = None
    listing_url: ListingUrl = None
    #: Where it is kept; null means not recorded. A move is kept in its
    #: location history, and never needs `acknowledge_for_sale`: it does
    #: not show to a buyer.
    storage_location_id: int | None = None

    year_start: int | None = Field(default=None, ge=-3000, le=2200)
    year_end: int | None = Field(default=None, ge=-3000, le=2200)
    #: True: the piece has no date at all -- its years are cleared and it
    #: leaves "No year recorded". A year sent later clears it. Refused beside
    #: a year in the same request, and on a note (its year is its series year).
    no_date: bool | None = None
    #: Above zero, as `ck_inventory_item_fineness_fraction` requires: a piece
    #: with no precious metal has no fineness, not a fineness of nought.
    fineness: Decimal | None = Field(default=None, gt=0, le=1, decimal_places=4)
    gross_weight_ozt: Weight | None = None
    fine_weight_ozt: Weight | None = None
    #: The weight as written, where it is not one number ("1 oz each").
    weight_note: str | None = Field(default=None, max_length=200)
    piece_count: int | None = Field(default=None, ge=1, le=2**31 - 1)
    item_cost: Money | None = None
    shipping_cost: Money | None = None
    #: The target price: what the owner means to sell the item for. Null
    #: clears it; its earlier values are in the field-change log.
    numismatic_value: Money | None = None
    #: A fraction, not a percentage: 0.0635 is 6.35%. Zero records a purchase
    #: that was charged no sales tax. Bounded, so 6.35 typed for 6.35% is a
    #: 422 rather than a cost multiplied by 7.35.
    tax_rate: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1"), max_digits=6, decimal_places=4
    )
    tax_includes_shipping: bool | None = None

    # Classifiers, by code.
    item_kind: str | None = Field(default=None, max_length=64)
    country: str | None = Field(default=None, max_length=64)
    denomination: str | None = Field(default=None, max_length=64)
    bullion_form: str | None = Field(default=None, max_length=64)
    set_form: str | None = Field(default=None, max_length=64)
    #: A number (65, 64+) or a compound grade (MS65, PR69+), which is split
    #: into the number and `strike_type`.
    grade: str | None = Field(default=None, max_length=64)
    strike_type: str | None = Field(default=None, max_length=64)
    grade_designation: str | None = Field(default=None, max_length=64)
    grading_service: str | None = Field(default=None, max_length=64)
    metal: str | None = Field(default=None, max_length=64)
    series: str | None = Field(default=None, max_length=64)
    storage_form: str | None = Field(default=None, max_length=64)
    authenticity: str | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=64)
    disposition: str | None = Field(default=None, max_length=64)

    # Coin fields, on the coin's own detail. Refused for a banknote.
    mint: str | None = Field(default=None, max_length=64)
    variety: str | None = Field(default=None, max_length=128)

    # Banknote fields, on the note's currency detail. Refused by name for an
    # item that is not a note, as `ItemCreate` refuses them.
    note_type: str | None = Field(default=None, max_length=64)
    seal_color: str | None = Field(default=None, max_length=64)
    fed_district: str | None = Field(default=None, max_length=64)
    signature_combination: str | None = Field(default=None, max_length=64)
    series_year: SeriesYear | None = None
    series_letter: str | None = Field(default=None, max_length=4)
    #: Bullion takes one too, on its coin detail; another kind refuses it.
    serial_number: str | None = Field(default=None, max_length=64)
    #: `E82`, `153`, or `FW E82` for a Fort Worth note (`app.plates`).
    face_plate_number: FacePlate = None
    #: Digits, as printed on the back.
    back_plate_number: BackPlate = None
    #: `dc` or `fw`; read from the face plate when that is sent.
    printing_facility: str | None = Field(default=None, pattern=_PRINTING_FACILITY)
    #: The Coolness Index, 0 to 100 with two decimal places.
    coolness_index: CoolnessIndex = None
    #: A star run's size, a whole number above 0.
    star_run_size: int | None = Field(default=None, gt=0)
    #: A National Bank Note's charter number, 1 to 99999.
    charter_number: CharterNumber = None
    #: The issuing bank as written; blank clears it.
    bank_name: BankName = None
    #: The bank's town and state, free text; blank clears it.
    bank_town: BankTown = None

    #: Required, as true, to change an item that is up for sale: a listing
    #: offers it or an unshipped order holds it (app.sale_state).
    acknowledge_for_sale: bool = False

    #: The item's whole set of attribute codes, replacing what it carries.
    #: One the item had and this omits is marked removed, so no rule adds it
    #: back (app.item_attributes). Single-item edits only.
    attributes: list[str] | None = Field(default=None, max_length=64)
    #: The item's whole set of certificate numbers, replacing what it holds:
    #: one kept is left as it is, one omitted is removed, a new one is
    #: recorded as graded by the item's grading service. `[]` clears them.
    cert_numbers: list[CertNumber] | None = Field(default=None, max_length=64)
    #: The item's whole set of catalog numbers, replacing what it holds, in
    #: the order given. `[]` clears them. Single-item edits only.
    catalog_numbers: list[CatalogNumber] | None = Field(default=None, max_length=64)

    @field_validator("catalog_numbers")
    @classmethod
    def _no_repeated_catalog_number(
        cls, numbers: list[CatalogNumber] | None
    ) -> list[CatalogNumber] | None:
        """The same number in the same catalog twice is a typing slip."""
        if numbers is not None:
            keys = [(n.catalog, n.number) for n in numbers]
            if len(set(keys)) != len(keys):
                raise ValueError("each catalog number may appear at most once")
        return numbers

    @field_validator("cert_numbers")
    @classmethod
    def _no_repeated_cert(cls, numbers: list[str] | None) -> list[str] | None:
        """The same certificate twice is a typing slip, not two holders."""
        if numbers is not None and len(set(numbers)) != len(numbers):
            raise ValueError("each certificate number may appear at most once")
        return numbers

    @field_validator("attributes")
    @classmethod
    def _no_repeated_attribute(cls, codes: list[str] | None) -> list[str] | None:
        """The same attribute twice is a client mistake, not two facts."""
        if codes is not None and len(set(codes)) != len(codes):
            raise ValueError("each attribute may appear at most once")
        return codes


class BulkEditRequest(BaseModel):
    """One set of changes, applied to many items in one transaction.

    `changes` is validated as an `InventoryItemUpdate`, so bulk and single
    edits share one schema and the same codes. Two field lists would drift.
    The router then refuses, by name, the fields only a single edit can set:
    `attributes`, `no_date`, `mint`, `variety`, `cert_numbers`,
    `catalog_numbers` and `base`
    (`routers.inventory._refuse_single_edit_fields`).
    """

    model_config = ConfigDict(extra="forbid")

    #: At least one. "Apply to nothing" is far more likely a selection that
    #: was lost than something anyone meant.
    ids: list[int] = Field(min_length=1)
    changes: InventoryItemUpdate


class ForSaleRefusedOut(BaseModel):
    """A bulk edit's 409: items in the selection are for sale.

    `detail` is the message a person reads (`app.sale_state.refusal`);
    `for_sale` names the items as codes, so the console tells this refusal
    from any other 409, and names the items, without reading the wording.
    Sending the edit again with `acknowledge_for_sale` makes it.
    """

    detail: str
    for_sale: list[str]


#: Fields on `ItemCreate` valid only when `item_kind` is not `currency`: the
#: coin's detail, and the years -- a note's year is its series year.
_COIN_ONLY_FIELDS: tuple[str, ...] = ("mint", "variety", "year_start", "year_end")

#: Currency-detail fields on `ItemCreate`, valid only when `item_kind` is
#: `currency` -- but `serial_number`, which bullion takes too.
_CURRENCY_ONLY_FIELDS: tuple[str, ...] = (
    "serial_number",
    "series_year",
    "series_letter",
    "seal_color",
    "fed_district",
    "note_type",
    "signature_combination",
    "face_plate_number",
    "back_plate_number",
    "printing_facility",
    "coolness_index",
    "star_run_size",
    "charter_number",
    "bank_name",
    "bank_town",
)


class ItemCreate(BaseModel):
    """A coin, banknote or other item bought on an existing purchase.

    This creates the item alone, with no listing, on a purchase order that
    must already exist -- entering what was bought, not putting it up for
    sale. Offering it later is `POST /api/offers` (`app.routers.offers`). See
    the decision in `docs/specs/entry-panels-design.md`: no item is entered
    outside a purchase, so a standalone buy is a purchase holding one item.
    """

    model_config = ConfigDict(extra="forbid")

    purchase_order_id: int
    item_kind: str = Field(min_length=1, max_length=64)
    source_title: str = Field(min_length=1, max_length=500)
    description: str = ""

    year_start: int | None = Field(default=None, ge=-3000, le=2200)
    year_end: int | None = Field(default=None, ge=-3000, le=2200)
    #: The piece has no date at all (a gold bar), not merely one unknown.
    #: Refused with a year, and on a note.
    no_date: bool = False

    #: Pieces in the lot itself. A lot is simply piece_count > 1 -- splitting
    #: it into individually tracked pieces is a later step.
    piece_count: int = Field(default=1, ge=1, le=2**31 - 1)

    item_cost: Money = Decimal("0.00")
    shipping_cost: Money = Decimal("0.00")
    #: None means "use the configured default". Unlike `item_cost`, this has
    #: no default of its own: `Decimal("0")` is a real, different answer -- a
    #: purchase charged no sales tax at all -- so the caller must say so
    #: explicitly rather than the field quietly defaulting to it.
    tax_rate: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1"), max_digits=6, decimal_places=4
    )
    #: None means "use the configured default", for the same reason as
    #: `tax_rate`.
    tax_includes_shipping: bool | None = None

    #: An `item_status` code. Only `ordered` or `received` describe an item
    #: as it is entered -- anything else this schema would have to accept and
    #: the router would then have to explain is wrong.
    status: str = "ordered"

    # Classifiers, by code. Unknown -> 422 naming the field, resolved by the
    # router since that is where the database lives.
    country: str | None = Field(default=None, max_length=64)
    denomination: str | None = Field(default=None, max_length=64)
    #: A number (65, 64+) or a compound grade (MS65, PR69+), which is split
    #: into the number and `strike_type`.
    grade: str | None = Field(default=None, max_length=64)
    strike_type: str | None = Field(default=None, max_length=64)
    grade_designation: str | None = Field(default=None, max_length=64)
    grading_service: str | None = Field(default=None, max_length=64)
    metal: str | None = Field(default=None, max_length=64)
    series: str | None = Field(default=None, max_length=64)
    bullion_form: str | None = Field(default=None, max_length=64)
    set_form: str | None = Field(default=None, max_length=64)
    #: Weight, per piece, in troy ounces, and the fraction of it that is the
    #: metal. A fine weight left out is worked out from the other two.
    fineness: Decimal | None = Field(default=None, gt=0, le=1, decimal_places=4)
    gross_weight_ozt: Weight | None = None
    fine_weight_ozt: Weight | None = None
    weight_note: str | None = Field(default=None, max_length=200)
    #: null -> `single`.
    storage_form: str | None = Field(default=None, max_length=64)
    #: null -> `unverified`.
    authenticity: str | None = Field(default=None, max_length=64)

    #: Creates one `item_certification` row, graded by `grading_service`.
    #: Trimmed and never blank, as `InventoryItemUpdate.cert_numbers` is, so
    #: the number stored here is the one a later edit compares against.
    cert_number: CertNumber | None = None

    #: The seller's id for the listing it was bought from -- eBay's item
    #: number. Text, as the seller prints it; blank clears it.
    sellers_item_id: SellersItemId = None
    #: The web address of the listing it was bought from.
    listing_url: ListingUrl = None
    #: Where it is kept, if that is known as it is entered.
    storage_location_id: int | None = None

    #: Coin detail. Refused with a 422 when `item_kind` is `currency`.
    mint: str | None = Field(default=None, max_length=64)
    variety: str | None = Field(default=None, max_length=128)

    #: Currency detail. Refused with a 422 for every `item_kind` but
    #: `currency` -- except `serial_number`, which bullion takes too.
    serial_number: str | None = Field(default=None, max_length=64)
    series_year: SeriesYear | None = None
    series_letter: str | None = Field(default=None, max_length=4)
    seal_color: str | None = Field(default=None, max_length=64)
    fed_district: str | None = Field(default=None, max_length=64)
    note_type: str | None = Field(default=None, max_length=64)
    signature_combination: str | None = Field(default=None, max_length=64)
    #: `E82`, `153`, or `FW E82` for a Fort Worth note (`app.plates`).
    face_plate_number: FacePlate = None
    #: Digits, as printed on the back.
    back_plate_number: BackPlate = None
    #: `dc` or `fw`; read from the face plate when that is sent.
    printing_facility: str | None = Field(default=None, pattern=_PRINTING_FACILITY)
    #: The Coolness Index, 0 to 100 with two decimal places.
    coolness_index: CoolnessIndex = None
    #: A star run's size, a whole number above 0.
    star_run_size: int | None = Field(default=None, gt=0)
    #: A National Bank Note's charter number, 1 to 99999.
    charter_number: CharterNumber = None
    #: The issuing bank as written; blank clears it.
    bank_name: BankName = None
    #: The bank's town and state, free text; blank clears it.
    bank_town: BankTown = None

    #: Fields whose value is a suggestion the form filled from the facts and
    #: the person left as it was, by field name. They are recorded as derived
    #: defaults; everything else sent is the person's.
    suggested: list[str] = Field(default_factory=list)
    #: What the piece is beyond its grade -- Binary, Star, CAC -- by code,
    #: fitting its kind (app.item_attributes).
    attributes: list[str] = Field(default_factory=list, max_length=64)

    @field_validator("status")
    @classmethod
    def _known_status(cls, value: str) -> str:
        """Only `ordered` or `received` describe an item as it is entered."""
        if value not in {"ordered", "received"}:
            raise ValueError(f"status must be 'ordered' or 'received', not {value!r}")
        return value

    @model_validator(mode="after")
    def _refuse_a_date_beside_no_date(self) -> ItemCreate:
        """No date and a year are a contradiction; a note has no date flag."""
        if self.no_date and (self.year_start is not None or self.year_end is not None):
            raise ValueError("no_date: a piece with no date cannot also have a year")
        if self.no_date and self.item_kind == "currency":
            raise ValueError(
                "no_date: not valid for item_kind 'currency' -- a note's year is "
                "its series year"
            )
        return self

    @model_validator(mode="after")
    def _refuse_cross_kind_details(self) -> ItemCreate:
        """Refuse a detail field that belongs to the other kind, by name.

        A currency-detail field silently dropped for an item that turns out
        to be a coin, or the reverse, is data loss the caller is never told
        about -- a serial number that vanished rather than one that was
        refused. So this is a 422 naming exactly which field does not belong,
        not a silent no-op.
        """
        is_currency = self.item_kind == "currency"
        wrong_fields = _COIN_ONLY_FIELDS if is_currency else _CURRENCY_ONLY_FIELDS
        if self.item_kind == "bullion":
            # A bar, round or Goldback may carry a serial of its own.
            wrong_fields = tuple(f for f in wrong_fields if f != "serial_number")
        offending = sorted(f for f in wrong_fields if getattr(self, f) is not None)
        if offending:
            raise ValueError(
                f"{', '.join(offending)}: not valid for item_kind {self.item_kind!r}"
            )
        return self


class NoteSuggestionOut(BaseModel):
    """Classifier codes the facts decide for a note being entered; null if open."""

    note_type: str | None = None
    seal_color: str | None = None
    signature_combination: str | None = None
    fed_district: str | None = None
    #: The design series these facts decide (`app.series_classify`).
    series: str | None = None
    #: Set when the denomination's issues are on record but none is of this
    #: series -- "No $2 note of Series 1953E is on record" -- so a series
    #: typed wrong is said, not answered with silence.
    warning: str | None = None


class CoinSuggestionOut(BaseModel):
    """What a coin's denomination, country and year decide; null if open."""

    metal: str | None = None
    #: The design series its denomination and year decide.
    series: str | None = None


class ItemKindDefaultOut(BaseModel):
    """The kind this installation mostly deals in (`DEFAULT_ITEM_KIND`)."""

    #: An active `item_kind` code: the kind a purchase's new item starts as,
    #: and the inventory the console opens on.
    item_kind: str


#: The four outcomes a receipt can record. `received` is the common one;
#: the rest close out a line that will not arrive. Without them there is no
#: way to finish an order except to leave it permanently outstanding.
RECEIVE_OUTCOMES: frozenset[str] = frozenset(
    {"received", "missing", "returned", "canceled"}
)


class ReceiveRequest(BaseModel):
    """One receipt, applied to one or many items at once."""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[int] = Field(min_length=1)
    outcome: str
    arrived_on: date | None = None
    storage_location_id: int | None = None
    note: str | None = None
    #: Set after a refusal to say the caller knows an item is for sale
    #: (app.sale_state). Only the outcomes that are not `received` can be
    #: refused: an item that has not been received cannot be offered.
    acknowledge_for_sale: bool = False


class ItemErrorIn(BaseModel):
    """One mint or printing error, as part of an item's whole set."""

    model_config = ConfigDict(extra="forbid")

    error_type: str = Field(max_length=64)
    #: Free text, per error -- so miscut and overprint on the same bill each
    #: get their own note rather than sharing one field.
    details: str | None = None


class HeldFriedbergIn(BaseModel):
    """A Friedberg number the editor holds for Save: one chosen, or a clearing.

    `friedberg_id` null is the note's number cleared; otherwise the
    catalog row chosen, with the status it will be attached with.
    """

    model_config = ConfigDict(extra="forbid")

    friedberg_id: int | None = None
    status: str = "proposed"


class ItemSuggestIn(BaseModel):
    """What the item editor shows that is not saved yet, for a description.

    `changes` is exactly what Save would send (`InventoryItemUpdate`), so a
    suggestion reads the screen rather than the saved record. `errors`, when
    sent, is the whole set the errors panel holds; omitted, the saved errors
    are read. `friedberg`, when sent, is the Friedberg number the editor
    holds for Save; omitted, the saved one is read. Nothing is written.
    """

    model_config = ConfigDict(extra="forbid")

    changes: InventoryItemUpdate = Field(default_factory=InventoryItemUpdate)
    errors: list[ItemErrorIn] | None = None
    friedberg: HeldFriedbergIn | None = None


class ItemErrorsRequest(BaseModel):
    """The whole set of errors an item carries.

    A replace, not an add/remove pair: `PUT /inventory/{item_id}/errors`
    stores exactly this list and discards whatever was recorded before.
    """

    model_config = ConfigDict(extra="forbid")

    errors: list[ItemErrorIn] = Field(default_factory=list)
    #: The set as the caller read it. Sent, the save is refused (409) when
    #: the item's set has changed since into something other than `errors`;
    #: omitted, it replaces whatever is there.
    base: list[ItemErrorIn] | None = None
    #: Set after a refusal to say the caller knows the item is for sale
    #: (app.sale_state).
    acknowledge_for_sale: bool = False

    @field_validator("errors")
    @classmethod
    def _no_repeated_type(cls, errors: list[ItemErrorIn]) -> list[ItemErrorIn]:
        """The same error twice in one request is a client mistake, not two facts.

        Caught here rather than left to the database's unique constraint so
        the caller gets a 422 naming the repeat instead of a 500 from a bulk
        insert that half-applied.
        """
        seen = {e.error_type for e in errors}
        if len(seen) != len(errors):
            raise ValueError("each error_type may appear at most once per item")
        return errors


class ItemErrorOut(BaseModel):
    """One recorded error, as the API returns it."""

    error_type: str
    details: str | None = None
    source: str
    noted_by_id: int | None = None
    noted_at: datetime


class ItemErrorsOut(BaseModel):
    """Every error recorded against one item."""

    inventory_item_id: int
    errors: list[ItemErrorOut]


class SameListingItemOut(BaseModel):
    """An item already recorded from the listing one is being entered from."""

    item_code: str
    piece_count: int
    #: Whether it is on the same purchase as the item being entered.
    same_purchase: bool


class SameListingOut(BaseModel):
    """How many items a listing already has recorded, and the first few."""

    total: int
    items: list[SameListingItemOut]


class SerialPairOut(BaseModel):
    """A note whose serial pairs with another's: one a star note, one not."""

    id: int
    item_code: str
    serial_number: str
    #: The denomination's label and the series as printed (`2017A`), for
    #: telling a pair of one issue from two notes that share only digits.
    denomination: str | None
    series: str | None


# --------------------------------------------------------------------------
# Inventory browse
# --------------------------------------------------------------------------


class FacetValueOut(BaseModel):
    """One value a filter could take, and how many rows would match it."""

    value: object
    count: int
    #: What a person reads: "Cent" for `usd_coin_0_01`. The filter still takes
    #: `value`. Absent where the value is already readable, as a series year is.
    label: str | None = None


class InventoryPageOut(BaseModel):
    """A page of inventory rows.

    `rows` are plain dictionaries whose keys are the view's own columns rather
    than a declared model per view. The two views differ in exactly the columns
    that make them worth separating, and restating forty-odd fields twice in
    Python would add no safety over the view definition while adding a second
    place to drift. The returned column set is fixed by the view specification,
    not by `select *`.

    Money and weight arrive as strings, never floats.
    """

    view: str
    rows: list[dict[str, object]]
    total: int
    limit: int
    offset: int
    sort: str
    descending: bool
    facets: dict[str, list[FacetValueOut]] = Field(default_factory=dict)
    #: How many rows in this result set hit each named check. Populated when
    #: `facets=true`, and computed ignoring any `issue` filter so the sizes
    #: of the other jobs stay visible.
    issues: dict[str, int] = Field(default_factory=dict)
    #: What each check in `issues` means, written once here rather than
    #: copied into the client. `no_weight_bullion` does not explain itself
    #: from its code alone; this is what a chip's tooltip reads from.
    issue_descriptions: dict[str, str] = Field(default_factory=dict)
    #: The columns this view can be sorted by. The table makes only these
    #: headers clickable; the server refuses any other with "cannot sort by".
    sortable: list[str] = Field(default_factory=list)


class ReferenceValueCreate(BaseModel):
    """Add a value to a vocabulary while picking from it.

    This is how the tables grow organically: an operator entering an item that
    does not fit the shipped vocabulary adds the missing value in place rather
    than abandoning the entry or forcing it into an approximate one.

    Created rows are marked `manual`, so they stay distinguishable from the
    shipped catalog and are excluded from an export by default.
    """

    model_config = ConfigDict(extra="forbid")

    #: Left out, the value is given one: named for its label, or for what it
    #: is where the vocabulary's codes say that (a denomination's). No `/`:
    #: a code is a segment of the value's own address, `/{table}/{code}`,
    #: and one holding a slash could never be reached there.
    code: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_+.-]+$"
    )
    label: str = Field(min_length=1, max_length=255)
    #: Bounded to the column's own range, as a move's is.
    sort_order: int = Field(default=500, ge=0, le=2**31 - 1)
    #: Columns specific to the table, such as a denomination's face value. One
    #: naming another vocabulary takes that value's code: `currency: "USD"`.
    extra: dict[str, object] = Field(default_factory=dict)


class ReferenceValueRename(BaseModel):
    """Change a value: what it is called, where it sorts, whether it is offered.

    The label always travels; `sort_order`, `is_active` and `extra` change
    only when sent. Never the code. The code is the API contract -- it
    appears in saved filters, bookmarked searches and any integration -- so
    it is immutable, and renaming is exactly the operation that lets a
    badly-worded label be fixed without breaking those.

    Because every record refers to the value by foreign key, a rename takes
    effect everywhere at once. There is nothing to migrate.
    """

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    #: Bounded to the column's own range: a larger number would overflow the
    #: INTEGER and surface as a 500 instead of a 422.
    sort_order: int | None = Field(default=None, ge=0, le=2**31 - 1)
    is_active: bool | None = None
    #: Changes to the vocabulary's own columns, keyed as `extra` is when a
    #: value is added. Only the columns named change; a blank empties one.
    extra: dict[str, object] | None = None


class ReferenceMergeIn(BaseModel):
    """The value to merge into, and whether only to say what would happen."""

    model_config = ConfigDict(extra="forbid")

    into: str = Field(min_length=1, max_length=64)
    #: True: report what the merge would move, and change nothing.
    dry_run: bool = False
    #: Set after a refusal to say the caller knows some of the items the
    #: merge moves are for sale (app.sale_state).
    acknowledge_for_sale: bool = False


class ReferenceMergeOut(BaseModel):
    """What a merge moved, or would move."""

    table: str
    code: str
    into: str
    dry_run: bool
    #: Rows moved, by "table.column".
    moved: dict[str, int]
    #: Distinct items those rows describe.
    items: int
    #: Rows dropped because the item already had the kept value.
    dropped: int
    #: Names the kept value gains (or would gain).
    aliases: list[str]
    #: Old names the kept value cannot take, each with the reason: one over
    #: the length an alias may be, or one that is another value's own name.
    names_not_kept: list[str] = Field(default_factory=list)
    #: Item codes among those moved that are for sale, at most ten.
    for_sale: list[str] = Field(default_factory=list)
    #: How many are for sale in total, however many are named above.
    for_sale_count: int = 0


class ReferenceAliasIn(BaseModel):
    """Another name for a value: what people write instead of its label."""

    model_config = ConfigDict(extra="forbid")

    alias: str = Field(min_length=1, max_length=64)


# --------------------------------------------------------------------------
# Acquisitions: vendors, purchase orders and storage locations
# --------------------------------------------------------------------------

#: `mailto:` and a whole mail address.
_MAILTO_ADDRESS = re.compile(r"^mailto:[^\s@]+@[^\s@]+$", re.IGNORECASE)
_MAIL_ADDRESS = re.compile(r"^[^\s@:/]+@[^\s@:/]+$")


def _store_address_or_none(value: str | None) -> str | None:
    """Trimmed; blank is None; otherwise an http(s) or a `mailto:` address.

    A mail address typed alone is stored as its `mailto:` form.
    """
    address = _strip_or_none(value)
    if address is None:
        return None
    if _MAIL_ADDRESS.match(address):
        return f"mailto:{address}"
    if not (_HTTP_URL.match(address) or _MAILTO_ADDRESS.match(address)):
        raise ValueError("must be a mail address, or start with http:// or https://")
    return address


#: Where a seller is reached: their store or profile page, or -- for one who
#: sells by mail -- a `mailto:` address, which a mail address typed alone
#: becomes. Nothing else, so it can be offered as a link; blank clears it.
StoreUrl = Annotated[
    str | None, Field(max_length=1000), AfterValidator(_store_address_or_none)
]
#: The person behind a seller's account; blank clears it.
ContactName = Annotated[
    str | None, Field(max_length=255), AfterValidator(_strip_or_none)
]
#: Their mail address; blank clears it, and anything else must be one.
ContactEmail = Annotated[
    Annotated[EmailStr, Field(max_length=255)] | None, BeforeValidator(_strip_or_none)
]
#: Their phone, in E.164 as a customer's is; blank clears it.
ContactPhone = Annotated[str | None, AfterValidator(_e164_or_none)]

#: A web address is only ever `http://` or `https://` -- the same rule
#: `PurchaseOrderDetailOut.source_url` is filtered by before it is offered as
#: a link. Refused at entry rather than silently stored and withheld later,
#: since a value being entered is worth telling the caller is wrong.
_HTTP_URL = re.compile(r"^https?://", re.IGNORECASE)


def _require_http_url(value: str | None) -> str | None:
    """Refuse a URL that is not `http://` or `https://`."""
    if value is not None and not _HTTP_URL.match(value):
        raise ValueError("must start with http:// or https://")
    return value


class SellerOut(BaseModel):
    """A seller, for picking on a purchase."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    store_url: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    #: Purchases that name this seller -- a seller with none may be deleted.
    order_count: int = 0


class SellerCreate(BaseModel):
    """A seller added inline while entering a purchase.

    Names are unique, checked case-insensitively, as vendors' are.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    #: Their store or profile page, or a `mailto:` address; blank is none.
    store_url: StoreUrl = None
    contact_name: ContactName = None
    contact_email: ContactEmail = None
    contact_phone: ContactPhone = None

    @field_validator("name")
    @classmethod
    def _trimmed_name(cls, value: str) -> str:
        """Surrounding space is never part of a seller's name."""
        return _name_or_refuse(value)


class SellerUpdate(BaseModel):
    """A change to a seller; only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    #: Blank clears it, as it does each contact field.
    store_url: StoreUrl = None
    contact_name: ContactName = None
    contact_email: ContactEmail = None
    contact_phone: ContactPhone = None

    @field_validator("name")
    @classmethod
    def _trimmed_name(cls, value: str | None) -> str | None:
        """A name sent is trimmed and may not be blank."""
        if value is None:
            return None
        return _name_or_refuse(value)


class VendorOut(BaseModel):
    """A vendor, for picking on the entry panels."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    url: str | None = None
    #: A `vendor_kind` code: marketplace, auction, mint, dealer, private,
    #: unknown.
    vendor_kind: str | None = None
    #: Purchases and sales platforms that name this vendor -- a vendor with
    #: none may be deleted.
    order_count: int = 0


class VendorUpdate(BaseModel):
    """A correction to a vendor; only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    #: Blank clears it; the host is worked out again from it.
    url: str | None = Field(default=None, max_length=500)
    vendor_kind: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _trimmed_name(cls, value: str | None) -> str | None:
        """A name sent is trimmed and may not be blank."""
        if value is None:
            return None
        return _name_or_refuse(value)

    @field_validator("url")
    @classmethod
    def _blank_url(cls, value: str | None) -> str | None:
        """A blank link is no link; any other is `http://` or `https://`."""
        return _require_http_url(_strip_or_none(value))


class VendorCreate(BaseModel):
    """A vendor added inline while entering a purchase.

    Names are unique, checked case-insensitively -- "eBay.com" and "ebay.com"
    are refused as the same vendor rather than becoming two rows a report
    then has to know to merge.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    url: str | None = Field(default=None, max_length=500)
    #: A `vendor_kind` code. Null becomes `unknown`: a vendor named with
    #: nothing else known about it.
    vendor_kind: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _trimmed_name(cls, value: str) -> str:
        """Leading and trailing whitespace is never part of a vendor's name."""
        return _name_or_refuse(value)

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        """Only `http://` or `https://`."""
        return _require_http_url(value)


_VENUE_CODE = r"^[a-z0-9][a-z0-9_-]*$"
_URL_PLACEHOLDER = "{external_id}"


def _template_has_placeholder(value: str | None) -> str | None:
    """A listing URL template says where the listing number goes, on the web.

    It becomes a listing's link wherever the listing has none of its own, so
    it is held to the `http://` or `https://` every other link is.
    """
    if value is not None and _URL_PLACEHOLDER not in value:
        raise ValueError(f"must contain {_URL_PLACEHOLDER}")
    return _require_http_url(value)


class SalesVenueOut(BaseModel):
    """A sales platform, for the Platforms page."""

    #: What an offer names it by (`OfferIn.venue_ids`).
    id: int
    code: str
    name: str
    #: A `sales_venue_kind` code.
    kind: str
    is_own_store: bool
    vendor_id: int | None = None
    vendor_name: str | None = None
    account_handle: str | None = None
    listing_url_template: str | None = None
    commission_rate: Decimal | None = None
    processing_rate: Decimal | None = None
    processing_fixed: Decimal | None = None
    listing_fee: Decimal | None = None
    terms_as_of: date | None = None
    notes: str | None = None
    is_active: bool
    #: Whether an auction here can carry a Buy It Now price.
    supports_buy_now: bool
    #: Whether a buyer can make an offer there; a recorded term only.
    supports_offers: bool
    #: Its marketplace connection (`routers.marketplaces`), if it has one.
    connection_id: int | None = None
    #: Whether ccweb manages it: a connection, enabled and signed in
    #: (`listing_sets.is_connected`). Such a platform is offered on beside
    #: the store; any other alone.
    connected: bool = False
    #: The longest title it takes, where ccweb manages it; None elsewhere.
    title_max: int | None = None
    version: int


class _SalesVenueFields(BaseModel):
    """The editable fields a platform shares between create and update."""

    model_config = ConfigDict(extra="forbid")

    account_handle: str | None = Field(default=None, max_length=255)
    listing_url_template: str | None = Field(default=None, max_length=500)
    commission_rate: Rate | None = None
    processing_rate: Rate | None = None
    processing_fixed: Money | None = None
    listing_fee: Money | None = None
    terms_as_of: date | None = None
    notes: str | None = None
    vendor_id: int | None = None

    @field_validator("listing_url_template")
    @classmethod
    def _placeholder(cls, value: str | None) -> str | None:
        """The template names where the listing number goes."""
        return _template_has_placeholder(value)


class SalesVenueCreate(_SalesVenueFields):
    """A new platform. The web store already exists and cannot be added."""

    code: str = Field(min_length=1, max_length=64, pattern=_VENUE_CODE)
    name: str = Field(min_length=1, max_length=255)
    kind: str = Field(min_length=1, max_length=64)
    supports_buy_now: bool = False
    supports_offers: bool = False


class SalesVenueUpdate(_SalesVenueFields):
    """A change to a platform. Omitted fields are left alone; `code` is fixed."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    kind: str | None = Field(default=None, min_length=1, max_length=64)
    is_active: bool | None = None
    supports_buy_now: bool | None = None
    supports_offers: bool | None = None
    #: The version the form loaded; a mismatch is a 409. Required: an
    #: edit made against nothing would overwrite another's unseen.
    version: int


class OfferItemIn(BaseModel):
    """One item in an offer batch, and what it is offered for."""

    model_config = ConfigDict(extra="forbid")

    item_id: int
    #: Shaped like `listing.price`, `Numeric(12, 2)`. Without the precision
    #: limits a price of `10.005` is rounded by PostgreSQL on the way in and
    #: the response still reports what was sent, and twelve integer digits
    #: raise `DataError` -- which is not `IntegrityError` and is caught
    #: nowhere. Both become a 422 here instead.
    price: Money
    #: An auction's Buy It Now, and a fixed-price listing's minimum offer
    #: (`app.listing_prices`). Each only on its own format.
    buy_now_price: Money | None = None
    minimum_offer: Money | None = None
    #: A sale in the store, on its days, both inclusive; either day may be
    #: empty (`app.listing_prices`). Only on a fixed-price store offer.
    discount_price: Money | None = None
    discount_starts: date | None = None
    discount_ends: date | None = None
    title: str = Field(default="", max_length=500)
    description: str = ""
    external_id: str | None = Field(default=None, max_length=128)


#: The lot half of `OfferIn`: what a lot listing is priced and worded as.
#: Meaningless on a batch of items, which carries a row per item instead, so
#: `OfferIn._one_subject` refuses them together rather than ignoring these.
_LOT_ONLY_FIELDS = (
    "price",
    "buy_now_price",
    "minimum_offer",
    "discount_price",
    "discount_starts",
    "discount_ends",
    "title",
    "description",
    "external_id",
)


class OfferIn(BaseModel):
    """Offer one or more items, **or** one assembled lot, on its platforms.

    One format for the whole batch, and one set of platforms: either any
    one platform, or the store and connected platforms together, each item
    offered on every one (`app.listing_sets`). Offering five items half on
    eBay and half in the shop is still two requests, and the whole batch is
    refused as one.

    A lot is one thing however many coins are in it, so a lot body carries
    one price, title, description and external id at the top level rather
    than a row per item. Exactly one of `items` and `lot_id`: refusing both or
    neither is what keeps `offering_writes.offer`'s two `ValueError`s
    unreachable from outside this API; that `offer` raises them is pinned by
    `test_offering_neither_an_item_nor_a_lot_is_a_programming_error` and
    `test_offering_both_an_item_and_a_lot_is_a_programming_error`
    (`test_offering_writes.py`).
    """

    model_config = ConfigDict(extra="forbid")

    #: The platforms, by `sales_venue` id: the store and connected platforms
    #: together (`app.listing_sets`), or any one platform alone.
    venue_ids: list[int] = Field(min_length=1, max_length=20)
    #: `fixed_price` or `auction`.
    format: str = "fixed_price"
    #: Held to `listing.quantity_available`, an INTEGER.
    quantity: int = Field(default=1, ge=1, le=2**31 - 1)
    #: Capped because one batch is one transaction holding one `FOR UPDATE`
    #: row lock per item: an unbounded list is a single request that can lock
    #: every item in the table. 200 is well past any real screenful -- the
    #: console offers what an administrator has selected -- and far short of
    #: a lock set that would matter.
    #:
    #: No `min_length=1`: an empty list is one half of "neither", which
    #: `_one_subject` refuses by name. A `min_length` here would answer an
    #: empty *body* and an empty *lot* with the same 422, and a test that
    #: meant to prove the second would pass on the first.
    items: list[OfferItemIn] = Field(default_factory=list, max_length=200)
    #: Whether the store takes buyers' offers on what is offered: only a
    #: fixed-price store listing of an item (`routers.offers`).
    accepts_offers: bool = False
    #: The assembled lot to offer as one thing, instead of `items`.
    lot_id: int | None = None
    #: The lot's price. The precision limits of `OfferItemIn.price`, for the
    #: same two reasons. Required with `lot_id`, refused without it.
    price: Money | None = None
    #: The lot's other prices, as `OfferItemIn` carries an item's.
    buy_now_price: Money | None = None
    minimum_offer: Money | None = None
    discount_price: Money | None = None
    discount_starts: date | None = None
    discount_ends: date | None = None
    #: The lot's wording, as `OfferItemIn` carries an item's.
    title: str = Field(default="", max_length=500)
    description: str = ""
    external_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _one_subject(self) -> OfferIn:
        """Exactly one subject, with only the fields that subject can use.

        A lot-only field sent alongside `items` is refused rather than
        ignored: silently dropping a price someone typed is the same data
        loss `ItemCreate._refuse_cross_kind_details` refuses above.

        `quantity` is refused rather than overridden for a lot.
        `ck_listing_lot_quantity_one` caps a lot listing at one unit and
        `offering_writes.offer` already forces it, so an explicit `2` would
        be accepted and quietly ignored -- the caller would believe two lots
        were on offer. So it is a 422 instead.
        """
        if len(set(self.venue_ids)) != len(self.venue_ids):
            raise ValueError("venue_ids names a platform more than once")
        if self.lot_id is not None and self.items:
            raise ValueError("Offer items or a lot, not both")
        if self.lot_id is None and not self.items:
            raise ValueError("Offer at least one item, or a lot")
        if self.lot_id is not None:
            if self.price is None:
                raise ValueError("price is required when offering a lot")
            if self.quantity != 1:
                raise ValueError("a lot is one thing: quantity must be 1")
            return self
        sent = sorted(f for f in _LOT_ONLY_FIELDS if f in self.model_fields_set)
        if sent:
            raise ValueError(
                f"{', '.join(sent)}: belongs on each item of a batch, not on the batch"
            )
        return self


class OfferRefusalOut(BaseModel):
    """Why one item of a batch could not be offered."""

    item_code: str
    reason: str


class ListingOut(BaseModel):
    """One offer, for the owner's console. Admin-only: it carries cost basis.

    `external_url` is **computed for this response** from the platform's
    `listing_url_template` when the listing has an external id and no URL of
    its own; it is never written back to the row. Nothing in the application
    writes `listing.external_url` -- a row holds one only if it was put
    there directly -- and a derived value stored there would go stale the
    day a platform changes its URLs.

    **A listing offers an item or a lot, never both** (`ck_listing_item_xor_lot`),
    so the two pairs below are mutually exclusive and both are optional:
    `routers.offers.listing_out` fills the item pair for an item listing and
    the lot pair for a lot listing, and never reads the item of a lot
    listing, which has none.
    """

    id: int
    #: Null on a lot listing; `sales_lot_id` is filled instead.
    item_id: int | None = None
    item_code: str | None = None
    #: The item's `source_title`, or the **lot's** title for a lot listing:
    #: one field the console can always show, whichever kind this is.
    item_title: str
    #: A `sales_venue` code.
    venue: str
    venue_name: str
    format: str
    status: str
    #: What is asked; an auction's starting bid.
    price: Decimal
    buy_now_price: Decimal | None = None
    minimum_offer: Decimal | None = None
    #: The store sale, its first and last days (`app.listing_prices`).
    discount_price: Decimal | None = None
    discount_starts: date | None = None
    discount_ends: date | None = None
    #: `scheduled`, `on_sale` or `ended` today; null with no discount.
    discount_state: str | None = None
    #: What the listing sells for today: the discount on its days, else
    #: `price`.
    price_in_effect: Decimal
    currency: str
    quantity_available: int
    title: str
    description: str
    external_id: str | None = None
    external_url: WebLinkOut = None
    listed_at: datetime
    ended_at: datetime | None = None
    paused_by_listing_id: int | None = None
    #: Null on an item listing; the lot being offered, for a lot listing.
    sales_lot_id: int | None = None
    #: How many coins that lot holds, so the Listings page can say "3 items"
    #: without a request per row. Null on an item listing, which is one.
    member_count: int | None = None
    #: `inventory_item.total_cost`, or the sum of the members' for a lot.
    #: Staff-only, and never added to `CatalogItemOut`, which a customer
    #: reads.
    cost_basis: Decimal | None = None
    #: Whether the store takes buyers' offers on it.
    accepts_offers: bool = False
    #: How its marketplace has taken it (`app.marketplaces.sync`): `ok`,
    #: `pending` or `failed`; null on a listing ccweb does not send.
    sync_state: str | None = None
    #: Why the last send failed, or what it left behind; never a token.
    sync_error: str | None = None
    #: Why it ended, `sold` or `withdrawn`; null while it is on offer.
    end_reason: str | None = None
    #: The platforms of the item's other active listings, by name: the rest
    #: of its listing set (`app.listing_sets`). Empty for a listing in no
    #: set, and wherever the answer does not read sets (an auction's lots).
    set_venue_names: list[str] = Field(default_factory=list)
    #: The auction this listing is a lot of, else null. Such a listing is
    #: ended and sold only through its auction, so the console offers
    #: neither End nor Record sale on it.
    auction_id: int | None = None
    #: Send this back on a PATCH to be told about a conflicting edit. An
    #: `int`, like `SalesVenueOut.version` and unlike `CatalogItemOut.version`
    #: -- that one is a composite token over two separately versioned rows,
    #: while this is one `listing.version` column and nothing else.
    version: int


class ListingSyncOut(BaseModel):
    """How sending one listing to its marketplace went, after the commit.

    `app.marketplaces.sync.PushResult`. `error` is the marketplace's safe
    text (never a token), None when the listing was sent.
    """

    listing_id: int
    ok: bool
    error: str | None = None


class ListingSentOut(ListingOut):
    """One offer after a change, with how its set's marketplaces took it."""

    sync: list[ListingSyncOut] = Field(default_factory=list)


class OfferBatchOut(BaseModel):
    """What a successful offer batch wrote, and how its marketplaces took it."""

    listings: list[ListingOut]
    sync: list[ListingSyncOut] = Field(default_factory=list)


class OfferSetOut(BaseModel):
    """An item already for sale: the price its listing set shares, and where."""

    price: Decimal
    #: The platforms of its active listings in the set, by name.
    venue_names: list[str]


class OfferTitlesOut(BaseModel):
    """A suggested public title per item id (`app.offer_titles`).

    Ids that do not exist are absent rather than an error: the dialog asking
    is only filling in defaults, and keeps the wording it already has.
    """

    titles: dict[int, str]
    #: The title built from the item's facts alone, usually shorter: what the
    #: dialog offers when a marketplace does not take one as long as `titles`'.
    short_titles: dict[int, str] = Field(default_factory=dict)
    #: `MARKET_PRICE_DIVISOR`: the dialog suggests an item's target price /
    #: this as its one price on every platform (spec, *One price*).
    market_price_divisor: Decimal
    #: Per item id, the set the item is already for sale in -- the store and
    #: connected platforms (`listing_sets.set_prices`). An offer there takes
    #: that price, so the dialog shows it rather than asking one. An item in
    #: no set is absent.
    set_prices: dict[int, OfferSetOut] = Field(default_factory=dict)


class OfferRefusedOut(BaseModel):
    """The 409 body when a batch is refused: nothing was written."""

    detail: str
    refused: list[OfferRefusalOut]


class ListingUpdate(BaseModel):
    """A change to an offer. Omitted fields are left alone."""

    model_config = ConfigDict(extra="forbid")

    #: The precision limits of `OfferItemIn.price`, for the same two reasons.
    price: Money | None = None
    #: Null clears either; each only on its own format (`app.listing_prices`).
    buy_now_price: Money | None = None
    minimum_offer: Money | None = None
    #: The store sale. Null clears each; the three are judged together, as
    #: they would stand after the edit.
    discount_price: Money | None = None
    discount_starts: date | None = None
    discount_ends: date | None = None
    title: str | None = Field(default=None, max_length=500)
    description: str | None = None
    external_id: str | None = Field(default=None, max_length=128)
    #: Whether the store takes buyers' offers; a fixed-price store listing of
    #: an item only. Turning it off leaves open offers to run their course.
    accepts_offers: bool | None = None
    #: The version the form loaded; a mismatch is a 409. Required, as a
    #: platform's is.
    version: int


# --------------------------------------------------------------------------
# Sales lots
# --------------------------------------------------------------------------


class SalesLotIn(BaseModel):
    """Start a lot. It begins `assembling` and empty; members are a PATCH."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    description: str = ""
    #: The text buyers read, as HTML; cleaned on arrival, as an item's is.
    sales_description: SalesDescription = None
    asking_price: Money | None = None
    year_made: int | None = Field(default=None, ge=1, le=2200)


class SalesLotUpdate(BaseModel):
    """A change to an assembling lot: its wording, its membership, or both.

    One endpoint rather than three, because the three are one edit as far as
    the person assembling a lot is concerned, and splitting them would give
    a screenful of changes three chances to lose a race instead of one.
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    sales_description: SalesDescription = None
    #: Null clears it; omitted leaves it. So does `year_made`.
    asking_price: Money | None = None
    year_made: int | None = Field(default=None, ge=1, le=2200)
    #: Every photograph of the lot, in order, the main one first; omitted
    #: leaves them as they are.
    image_ids: list[int] | None = Field(default=None, max_length=50)
    #: Capped for the reason `OfferIn.items` is: one request is one
    #: transaction holding one row lock per item named here.
    add_item_ids: list[int] = Field(default_factory=list, max_length=200)
    remove_item_ids: list[int] = Field(default_factory=list, max_length=200)
    #: The version the form loaded; a mismatch is a 409. Required, as a
    #: platform's is.
    version: int


class LotPhotoOut(BaseModel):
    """A photograph a lot has, or could take from one of its pieces."""

    image_id: int
    thumbnail_url: str
    image_url: str


class SalesLotMemberOut(BaseModel):
    """One coin in a lot, with the two staff-only figures a lot is judged on."""

    inventory_item_id: int
    item_code: str
    title: str
    #: `inventory_item.total_cost`. A `Decimal` field, so it crosses the wire
    #: as a string; the same figure in a plain `dict` would be a float.
    cost_basis: Decimal
    #: `inventory_item.numismatic_value`, the hand-entered collector premium.
    #: Null when nobody has valued this coin yet.
    value: Decimal | None = None
    #: The piece's own photographs, primary first, to choose the lot's from.
    photos: list[LotPhotoOut] = Field(default_factory=list)


class SalesLotOut(BaseModel):
    """One lot for the console. Admin-only: the figures below are staff-only.

    `cost_basis` and `value` are running totals over the members, which is
    what an owner assembling a lot is watching -- what the group cost against
    what it is thought to be worth, as coins go in and out.
    """

    id: int
    title: str
    description: str
    sales_description: str
    asking_price: Decimal | None = None
    year_made: int | None = None
    #: The lot's photographs, the main one first.
    photos: list[LotPhotoOut] = Field(default_factory=list)
    #: The platforms the lot is on sale on now, and the one price they share;
    #: empty and null while it is on none.
    offered_on: list[str] = Field(default_factory=list)
    offered_price: Decimal | None = None
    #: `assembling`, `offered`, `sold` or `dissolved`.
    status: str
    version: int
    members: list[SalesLotMemberOut]
    #: The members' `total_cost`, summed.
    cost_basis: Decimal
    #: The members' `numismatic_value`, summed. An unvalued member
    #: contributes nothing, so this is a floor rather than an estimate --
    #: `unvalued_count` says how many coins are missing from it.
    value: Decimal
    unvalued_count: int


class SalesLotListOut(BaseModel):
    """One page of the lots the filter matched, and how many it matched."""

    lots: list[SalesLotOut]
    #: Every lot the filter matched, not only this page's.
    total: int


class FeeLineIn(BaseModel):
    """One actual fee from the platform's statement."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    #: The precision limits of `OfferItemIn.price`, for the same two reasons:
    #: `max_digits` alone admits `1E+11`, which passes `record_sale`'s own
    #: check and then overflows `sales_order_fee.amount`'s `Numeric(12, 2)`
    #: as a `DataError` PostgreSQL raises, not pydantic -- `decimal_places`
    #: must be given alongside `max_digits` for the ten-whole-digit limit to
    #: apply at all. `ge=0` closes the same gap for sign: `record_sale_lines`
    #: checks a fee's sign itself too, for auction settlement, which does
    #: not pass through this schema; here the schema refuses a negative fee
    #: before the request reaches it.
    amount: Money
    note: str | None = Field(default=None, max_length=255)


class RecordSaleIn(BaseModel):
    """A sale that happened on an outside platform, entered after the fact."""

    model_config = ConfigDict(extra="forbid")

    #: Same bound as `FeeLineIn.amount`, for the same reason.
    price: Money
    buyer_username: str | None = Field(default=None, max_length=128)
    external_order_id: str | None = Field(default=None, max_length=128)
    fees: list[FeeLineIn] = Field(default_factory=list)
    equal_shares: bool = False


class SaleRecordedOut(BaseModel):
    """What was recorded, with the arithmetic the console shows back."""

    id: int
    external_order_id: str | None
    total_amount: Decimal
    fee_total: Decimal
    net_amount: Decimal
    buyer: str
    item_codes: list[str]
    #: The other listings of the item's set, told it sold (Record sale only).
    sync: list[ListingSyncOut] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Auctions
# --------------------------------------------------------------------------


class AuctionIn(BaseModel):
    """Start an auction. It begins `draft`, with no lots."""

    model_config = ConfigDict(extra="forbid")

    #: A `sales_venue` code.
    venue: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    #: The house's own number for the sale.
    external_id: str | None = Field(default=None, max_length=128)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    notes: str | None = None


class AuctionUpdate(BaseModel):
    """A change to an auction's own wording or dates. Omitted fields are left alone.

    Never the platform: an auction's lots are already offered on
    `auction.sales_venue`, and changing it here would desync them from the
    listings `add_lot` created against the venue this row named at the time.
    Never the status either -- each transition is its own endpoint, because
    moving from one status to the next has consequences a field assignment
    cannot express.
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    external_id: str | None = Field(default=None, max_length=128)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    notes: str | None = None
    #: The version the form loaded; a mismatch is a 409. Required, as a
    #: platform's is.
    version: int


class AuctionLotIn(BaseModel):
    """Add a lot to an auction: an assembled lot, or a single item as a lot of one.

    Exactly one of `item_id` and `lot_id` -- the same discipline `OfferIn`
    holds `items` and `lot_id` to, and for the same reason: a request naming
    both or neither is ambiguous rather than merely redundant.
    """

    model_config = ConfigDict(extra="forbid")

    lot_number: str = Field(min_length=1, max_length=32)
    item_id: int | None = None
    lot_id: int | None = None
    reserve: Money | None = None
    #: The starting bid. Defaults to 0 when omitted, `add_lot`'s own meaning
    #: for "none given".
    price: Money | None = None
    title: str | None = Field(default=None, max_length=500)
    description: str | None = None
    external_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _one_subject(self) -> AuctionLotIn:
        """Exactly one of `item_id`, `lot_id` -- never both, never neither."""
        if (self.item_id is None) == (self.lot_id is None):
            raise ValueError("Exactly one of item_id or lot_id is required")
        return self


class AuctionLotUpdate(BaseModel):
    """Renumber a lot, or change its reserve. Omitted fields are left alone."""

    model_config = ConfigDict(extra="forbid")

    lot_number: str | None = Field(default=None, min_length=1, max_length=32)
    reserve: Money | None = None
    #: The **auction's** version as the page loaded it: a lot row has no
    #: version of its own, so the auction's stands for it, and a lot edit
    #: moves it. A mismatch is a 409.
    version: int


class AuctionConsignIn(BaseModel):
    """Mark an auction consigned: when custody moved to the house."""

    model_config = ConfigDict(extra="forbid")

    on_date: date


class AuctionCancelIn(BaseModel):
    """Cancel an auction, and where its consigned items come back to, if any."""

    model_config = ConfigDict(extra="forbid")

    returned_to_location_id: int | None = None


class AuctionLotOut(BaseModel):
    """One lot in an auction: its slot in the sale, and the listing behind it."""

    id: int
    lot_number: str
    reserve: Decimal | None = None
    #: `sold`, `unsold` or `withdrawn`; null until the auction is settled.
    result: str | None = None
    hammer_price: Decimal | None = None
    #: The buyer's display name, once the lot has sold. Null before
    #: settlement, and for an auction house that never named one.
    buyer: str | None = None
    listing: ListingOut


class AuctionOut(BaseModel):
    """One auction, with every lot it currently holds."""

    id: int
    #: A `sales_venue` code.
    venue: str
    venue_name: str
    title: str
    external_id: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: str
    #: When custody moved to the house. Null unless the house holds its lots:
    #: settling or canceling the auction clears it.
    consigned_on: date | None = None
    notes: str | None = None
    #: Send this back on a PATCH to be told about a conflicting edit.
    version: int
    lots: list[AuctionLotOut]


class AuctionListOut(BaseModel):
    """Every auction the filter matched. An object, so a page count can be added."""

    auctions: list[AuctionOut]


class SettlementLineIn(BaseModel):
    """One lot's outcome, as the settlement grid enters it.

    `hammer_price` and `buyer_username` matter only when `result` is `sold`.
    Beside an `unsold` or `withdrawn` result, `app.auctions.settle` refuses a
    `hammer_price` and does not read a `buyer_username`: nothing is recorded
    against that buyer.
    """

    model_config = ConfigDict(extra="forbid")

    auction_lot_id: int
    #: `sold`, `unsold` or `withdrawn`.
    result: str
    #: Same precision limits as `OfferItemIn.price`, for the same two reasons.
    hammer_price: Money | None = None
    buyer_username: str | None = Field(default=None, max_length=128)


class SettlementFeesIn(BaseModel):
    """One buyer's actual fees from the house's statement.

    `buyer_username=None` is the auction house's standing undisclosed buyer
    -- the same meaning `SettlementLineIn.buyer_username=None` carries --
    never a blank the owner still has to fill in; the house's own statement
    either names a buyer or it does not.
    """

    model_config = ConfigDict(extra="forbid")

    buyer_username: str | None = Field(default=None, max_length=128)
    fees: list[FeeLineIn] = Field(default_factory=list)


class SettleIn(BaseModel):
    """A whole settlement grid: every lot's result, and every buyer's fees."""

    model_config = ConfigDict(extra="forbid")

    #: Capped for the reason `OfferIn.items` is: one request is one
    #: transaction holding one row lock per item the auction's lots name.
    #:
    #: No `min_length=1`: an empty grid is `app.auctions.settle`'s own
    #: refusal to make, naming every lot that has no result -- the same
    #: reason `OfferIn.items` carries no minimum either.
    lines: list[SettlementLineIn] = Field(default_factory=list, max_length=500)
    fees: list[SettlementFeesIn] = Field(default_factory=list, max_length=200)
    #: Where a house's unsold and withdrawn lots come back to. Required only
    #: when the house still holds something and at least one lot is coming
    #: back -- `app.auctions.settle` decides that, not this schema.
    returned_to_location_id: int | None = None

    @model_validator(mode="after")
    def _refuse_duplicate_fee_buyers(self) -> SettleIn:
        """Refuse two fee groups naming the same `buyer_username` exactly.

        Two groups whose spelling merely *casefolds* to the same buyer --
        `CoinFan88` and `coinfan88` -- are `app.auctions.settle`'s own job to
        catch and name: each survives into the `Mapping`
        `routers.auctions` builds from this list, because a `dict` keyed on
        the literal strings keeps both. An **exact** repeat of one spelling
        would not: building that `Mapping` from this list would let the second
        entry silently overwrite the first. Caught here, before that
        `Mapping` is ever built, rather than let one buyer's fees vanish.
        """
        seen: set[str | None] = set()
        duplicated: list[str] = []
        for group in self.fees:
            if group.buyer_username in seen:
                duplicated.append(group.buyer_username or "the undisclosed buyer")
            seen.add(group.buyer_username)
        if duplicated:
            raise ValueError(
                f"fees given twice for the same buyer_username: {', '.join(duplicated)}"
            )
        return self


class SettleOut(BaseModel):
    """What a settlement wrote: the auction as it now stands, and every order."""

    auction: AuctionOut
    orders: list[SaleRecordedOut]


class AuctionRefusalOut(BaseModel):
    """One problem a refused auction transition named, as `app.auctions.AuctionRefusal`.

    `lot_number` is set when the problem names one lot in particular --
    most of them do -- and null for one that does not (a buyer's fees, or
    the auction as a whole), or for a refusal from `sales_writes` rather
    than `app.auctions`, which carries no lot at all.
    """

    reason: str
    lot_number: str | None = None


class AuctionRefusedOut(BaseModel):
    """The 409 or 422 body an `AuctionRefused`-family exception produces.

    `refused` always holds at least one entry: most transitions refuse for
    one reason, and `settle` may refuse for several. Built directly from the
    raised exception's own `refusals` attribute
    (`app.auctions.AuctionRefused.refusals`, a list of
    `app.auctions.AuctionRefusal`) rather than by splitting `str(exc)` on
    `"; "` -- a text convention that would break the moment a problem's own
    words contained a semicolon, and that nothing type-checks. A
    `sales_writes.SaleRefused`/`SaleInputInvalid`, which carries no such
    attribute, still produces a `refused` list of exactly one entry, built
    from its plain message.
    """

    detail: str
    refused: list[AuctionRefusalOut]


class PurchaseOrderCreate(BaseModel):
    """A new purchase: a vendor, and everything else optional.

    The order number is optional because a walk-in or show purchase has
    none -- only a vendor is required, so entering one never blocks on a
    field most purchases genuinely lack. A purchase created without one is
    given the next generated number, `Order-0001` and up, so it can be found.
    """

    model_config = ConfigDict(extra="forbid")

    vendor_id: int
    order_number: str | None = Field(default=None, max_length=128)
    #: Not in the future beyond today + 1 day -- the same bound
    #: `POST /api/inventory/receive` applies to `arrived_on`, and for the
    #: same reason: a caller's local "today" can be a day ahead of UTC's.
    ordered_on: date | None = None
    source_url: str | None = Field(default=None, max_length=1000)
    #: Who sold it on the marketplace the vendor names (`/api/sellers`).
    seller_id: int | None = None
    notes: str | None = None

    @field_validator("order_number")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        """An empty order number is the same absence as none at all."""
        return _strip_or_none(value)

    @field_validator("source_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        """Trimmed, blank is none; otherwise `http://` or `https://`.

        The same reading `PurchaseOrderUpdate` gives it, and the rule
        `PurchaseOrderDetailOut` offers it as a link by.
        """
        return _require_http_url(_strip_or_none(value))


class PurchaseOrderOut(BaseModel):
    """One acquisition, with how much of it is still outstanding.

    `outstanding` and `total` are line counts, not dollar amounts: this is
    the row a receiving list shows before anyone opens the order.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_number: str | None
    vendor: str
    #: Who sold it on the marketplace the vendor names; null when none is
    #: recorded.
    seller: str | None = None
    ordered_on: date | None
    outstanding: int
    total: int
    #: What its live items cost in all -- price, shipping and tax.
    total_cost: Decimal = Decimal("0")


class PurchaseOrderLineOut(BaseModel):
    """One line of a purchase order: an item and where it stands."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    item_code: str
    #: The item's own title -- what `NewPurchase`'s items table shows, and
    #: what the item editor wrote when the item was entered. `description`
    #: is kept alongside it because a line can have a description and no
    #: title.
    source_title: str
    description: str
    #: An `item_kind` code: coin, currency, bullion, set, medal, token, other,
    #: unknown.
    item_kind: str
    item_cost: Decimal
    #: What the purchase's total row adds up, with `item_cost`; the same
    #: `total_cost` Order lookup sums for the purchase's Cost.
    shipping_cost: Decimal
    sales_tax: Decimal
    total_cost: Decimal
    #: How the line was taxed: its rate (0 is "No sales tax charged") and
    #: whether shipping was taxed. The Purchases page sets a cloned
    #: purchase's tax boxes from them, so items added to it are taxed alike.
    tax_rate: Decimal
    tax_includes_shipping: bool
    #: An `item_status` code: ordered, received, canceled, returned, missing,
    #: unknown.
    status: str


class PurchaseOrderDetailOut(BaseModel):
    """A purchase order and every line acquired on it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_number: str | None
    vendor: str
    ordered_on: date | None
    #: The vendor's page for the order or listing, when it is a web address.
    #: Free text, so anything else -- "Gift" -- is withheld rather than
    #: offered as a link.
    source_url: WebLinkOut = None
    #: The stored text itself, link or not, for the form that edits it.
    source_text: str | None = None
    #: Who sold it: the seller's id and name, and their store or profile
    #: page (a web address or a `mailto:` address) -- all None when no
    #: seller is named.
    seller_id: int | None = None
    seller: str | None = None
    seller_url: StoreLinkOut = None
    notes: str | None = None
    #: The lot's page a new item on this purchase takes as its listing:
    #: its web address when that is one lot's page, else None
    #: (`listing_links.lot_page`).
    lot_page: WebLinkOut = None
    #: The `item_kind` code a new item on this purchase starts as, before
    #: one is picked (`DEFAULT_ITEM_KIND`).
    default_item_kind: str
    #: The configured sales tax rate (`SALES_TAX_RATE`): where "Change all
    #: items" starts when tax was charged.
    default_tax_rate: Decimal
    lines: list[PurchaseOrderLineOut]


class PurchaseOrderUpdate(BaseModel):
    """A change to a purchase's details; only the fields sent are changed.

    An order number sent blank is not an absence: the purchase is given the
    next generated one (`Order-0001`, ...), as a new purchase with none is,
    so it can always be found by its number.
    """

    model_config = ConfigDict(extra="forbid")

    order_number: str | None = Field(default=None, max_length=128)
    ordered_on: date | None = None
    source_url: str | None = Field(default=None, max_length=1000)
    #: Null clears it.
    seller_id: int | None = None
    notes: str | None = None

    @field_validator("order_number", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        """Surrounding space is not part of the value; nothing left is None."""
        return _strip_or_none(value)

    @field_validator("source_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        """Blank clears it; otherwise `http://` or `https://`, as on create."""
        if value is None or not value.strip():
            return None
        return _require_http_url(value.strip())


class PurchaseOrderClone(BaseModel):
    """A repeat order: the purchase copied under a number of its own.

    The number is required -- a repeat order has one, and a clone is told
    apart from its original by it. The date is the caller's today, sent
    rather than taken from the server's clock, whose day can be a day ahead.
    """

    model_config = ConfigDict(extra="forbid")

    order_number: str = Field(min_length=1, max_length=128)
    ordered_on: date | None = None

    @field_validator("order_number")
    @classmethod
    def _required(cls, value: str) -> str:
        """Surrounding space is not part of it, and spaces alone are none."""
        value = value.strip()
        if not value:
            raise ValueError("an order number is required")
        return value


class StorageLocationCreate(BaseModel):
    """A place items are kept, added from an entry form's location picker.

    `kind` is a `storage_location_kind` code. `consigned` and `sold` are not
    made by hand: the auction code makes a consigned location, and `sold` is
    reserved -- nothing creates one. A location is identified by its kind,
    institution and identifier together.
    """

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(max_length=64)
    #: The bank, depository or building; blank is none.
    institution: str | None = Field(default=None, max_length=255)
    #: Box or container number; blank is none.
    identifier: str | None = Field(default=None, max_length=128)
    notes: str | None = None

    @field_validator("institution", "identifier", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        """Surrounding space is not part of it; nothing left is None."""
        return _strip_or_none(value)


class StorageLocationOut(BaseModel):
    """Where an item physically sits. Admin-only: never customer-visible."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    #: A `storage_location_kind` code: safe_deposit_box, safe, home, ...
    kind: str
    institution: str | None = None
    identifier: str | None = None
    notes: str | None = None
    #: Items kept there now or recorded there before -- a location with none
    #: may be deleted.
    item_count: int = 0


class StorageLocationUpdate(BaseModel):
    """A correction to a storage location; only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    kind: str | None = Field(default=None, max_length=64)
    institution: str | None = Field(default=None, max_length=255)
    identifier: str | None = Field(default=None, max_length=128)
    notes: str | None = None

    @field_validator("institution", "identifier", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        """Surrounding space is not part of it; nothing left is None."""
        return _strip_or_none(value)


# --------------------------------------------------------------------------
# Friedberg numbers: the owner's own catalog, not a licensed dataset
# --------------------------------------------------------------------------


class FriedbergNumberOut(BaseModel):
    """One row of the owner's Friedberg catalog.

    `verified` mirrors whether `verified_at` is set -- a confirmed row is a
    fact the next lookup can trust, a proposal is not.
    """

    id: int
    fr_number: str
    note_type: str | None
    denomination: str | None
    series_year: int | None
    series_letter: str | None
    seal_color: str | None
    signature_combination: str | None
    district_letter: str | None
    size_class: str | None
    #: Printed on a web press; None when not known.
    web_press: bool | None
    #: `dc` (Washington) or `fw` (Fort Worth); None when not known.
    printing_facility: str | None = None
    description: str | None
    #: A `provenance_source` value: seeded, derived, manual. Every row here is
    #: `manual` today -- there is no licensed dataset to seed from -- but the
    #: field is carried through so a later merge stays distinguishable.
    source: str
    verified: bool
    verified_at: datetime | None


def _checked_fr(value: str) -> str:
    """`value` cleaned (`normalize_fr`), or a 422 saying why it is no number."""
    number = normalize_fr(value)
    problem = fr_problem(number)
    if problem is not None:
        raise ValueError(problem)
    return number


class FriedbergCatalogRow(FriedbergNumberOut):
    """A catalog row on the Lists page, with how many items use it."""

    item_count: int


class FriedbergNumberUpdate(BaseModel):
    """A correction to a catalog row; only the fields sent change.

    The attributes that identify the type are not among them: a type recorded
    with a wrong attribute is deleted, if unused, and recorded again. The
    district is the exception: it follows a number corrected to carry one
    (`9907` or `9907-E` to `9907-L`).
    """

    model_config = ConfigDict(extra="forbid")

    fr_number: str | None = Field(default=None, min_length=1, max_length=32)
    description: str | None = None
    #: True confirms the row (stamps `verified_at`); false undoes that.
    verified: bool | None = None

    @field_validator("fr_number")
    @classmethod
    def _well_formed_number(cls, value: str | None) -> str | None:
        """A number sent is cleaned, then must be in a Friedberg number's form."""
        return None if value is None else _checked_fr(value)

    @field_validator("description")
    @classmethod
    def _blank_description(cls, value: str | None) -> str | None:
        """A blank description is none."""
        return _strip_or_none(value)


#: Note types printed without a seal: a Demand Note, a Military Payment
#: Certificate, and Fractional Currency, whose first issue had none. A new
#: number of any other type is recorded with its seal. Mirrored by the
#: console's `FriedbergLookup.jsx`.
NOTE_TYPES_WITHOUT_SEAL = frozenset(
    {"demand_note", "military_payment_certificate", "fractional"}
)


class FriedbergNumberCreate(BaseModel):
    """A Friedberg number read off a note or slab in the owner's hands.

    The attribute tuple is the same one `GET /friedberg` filters on, and every
    field but `fr_number` is optional -- a half-known type is a normal state
    for a catalog built by hand as notes arrive.
    """

    model_config = ConfigDict(extra="forbid")

    fr_number: str = Field(min_length=1, max_length=32)
    note_type: str | None = None
    denomination: str | None = None
    series_year: SeriesYear | None = None

    @field_validator("fr_number")
    @classmethod
    def _well_formed_number(cls, value: str) -> str:
        """Cleaned, then in a Friedberg number's form (`app.fr_format`)."""
        return _checked_fr(value)

    series_letter: str | None = Field(default=None, max_length=4)

    @field_validator("series_letter")
    @classmethod
    def _series_letter_in_capitals(cls, value: str | None) -> str | None:
        """Trimmed and upper-cased; blank is none.

        `a` and `A` are one series, and the letter is part of a type's
        identity, so kept as typed one type could be recorded twice.
        """
        letter = _strip_or_none(value)
        return letter.upper() if letter is not None else None

    seal_color: str | None = None
    signature_combination: str | None = None
    #: The Federal Reserve district's letter, A (Boston) to L (San
    #: Francisco), stored in capitals.
    district_letter: str | None = Field(default=None, min_length=1, max_length=1)

    @field_validator("district_letter")
    @classmethod
    def _district_in_capitals(cls, value: str | None) -> str | None:
        """Upper-cased, and one of the twelve districts' letters."""
        if value is None:
            return None
        letter = value.upper()
        if letter not in "ABCDEFGHIJKL":
            raise ValueError("district_letter must be a letter from A to L")
        return letter

    size_class: str | None = Field(default=None, pattern="^(large|small|fractional)$")
    web_press: bool | None = None
    printing_facility: str | None = Field(default=None, pattern=_PRINTING_FACILITY)
    description: str | None = None
    #: Recorded on purpose as a variety of its own (`1613N`, `1613sub18`)
    #: beside a type on file under its plain number: the facts are the same,
    #: and without this the number is refused as a likely slip.
    separate_variety: bool = False

    @model_validator(mode="after")
    def _number_of_the_notes_district(self) -> FriedbergNumberCreate:
        """A number that carries a district carries the note's.

        `9907-E` for a district K note is a slip in one or the other, and
        recorded it would be offered to every later district K note of the
        series.
        """
        carried = fr_district(self.fr_number)
        if carried and self.district_letter and carried != self.district_letter:
            raise ValueError(
                f"{self.fr_number} is a district {carried} number, but this is a "
                f"district {self.district_letter} note. Correct the number, or "
                "the district."
            )
        return self

    @model_validator(mode="after")
    def _seal_of_a_type(self) -> FriedbergNumberCreate:
        """A number sent with its note type is sent with its seal too.

        The seal is part of a type. Recorded without one, the row is offered
        to a note of any seal, and the next note of its type with its seal
        entered records the same number a second time. A number alone, as
        the catalog list adds one, is not a type yet and needs none; nor
        does a note type printed without a seal.
        """
        if (
            self.note_type is not None
            and self.note_type not in NOTE_TYPES_WITHOUT_SEAL
            and self.seal_color is None
        ):
            raise ValueError(
                f"Set the seal color before recording {self.fr_number}: the "
                "seal is part of its type."
            )
        return self


class SignatureChoice(BaseModel):
    """One Treasurer / Secretary pair the lookup may offer."""

    code: str
    label: str


class SignatureChoicesOut(BaseModel):
    """The signature pairs a note of the given series can carry.

    `source` says how sure the list is: `note_issue` is the seeded facts for
    that series, `term` is the fallback for a series with none (every pair
    still in office at or after the series year), and `all` means nothing
    was given to narrow by.
    """

    values: list[SignatureChoice]
    source: str


#: `MuleStatusOut.says`.
MuleSays = Literal["mule", "not_mule", "undecided", "needs_back_plate", "no_rule"]


class MuleStatusOut(BaseModel):
    """What the plate rules (`app.mule_rules`) say of a note's typed facts.

    `mule` and `not_mule` are the rule's answer; `undecided` is a back plate
    the number cannot decide, left to a person; `needs_back_plate` is a
    series a rule covers with no back plate number typed as digits yet;
    `no_rule` is a class, value or series no rule speaks of.
    """

    says: MuleSays


class FriedbergAttachIn(BaseModel):
    """Attach a catalog row to a currency item's `currency_detail`."""

    model_config = ConfigDict(extra="forbid")

    friedberg_id: int
    #: The `friedberg_status` to attach with: proposed, confirmed or
    #: conflicting. `unknown` is a note with no number, so it is refused.
    status: str


class FriedbergAttachOut(BaseModel):
    """The result of attaching a Friedberg number to an item."""

    inventory_item_id: int
    friedberg_id: int
    friedberg_status: str
    fr_number: str
    verified: bool
    verified_at: datetime | None


# --------------------------------------------------------------------------
# Spot prices
# --------------------------------------------------------------------------

#: A spot price per troy ounce, as `metal_price.price_per_ozt` holds it:
#: `NUMERIC(12,4)`, never negative. Four places, because copper is quoted in
#: cents an ounce.
SpotPrice = Annotated[Decimal, Field(ge=Decimal("0"), max_digits=12, decimal_places=4)]


class MetalPriceIn(BaseModel):
    """A spot price to record for a metal, as of now."""

    model_config = ConfigDict(extra="forbid")

    #: A `metal` code.
    metal: str = Field(min_length=1, max_length=64)
    price_per_ozt: SpotPrice


class MetalPriceOut(BaseModel):
    """One metal on the Spot prices page: its newest quote and what is held."""

    #: The `metal` code and its label.
    metal: str
    label: str
    #: The newest quote; null for a metal never quoted.
    price_per_ozt: Decimal | None
    quoted_at: datetime | None
    #: Where the quote came from: `manual` for one typed in.
    source: str | None
    #: Fine troy ounces in hand: live items received and held or listed.
    #: Null when none of them has a weight.
    fine_ozt_held: Decimal | None
    #: The ounces at the newest quote; null without both.
    melt_value: Decimal | None


# --------------------------------------------------------------------------
# Holder labels
# --------------------------------------------------------------------------

#: What a run of labels is drawn from (holder-labels spec, section 4).
LabelSource = Literal["batch", "unlabeled", "stale"]


class LabelSheetOut(BaseModel):
    """One label product (`app.labels.SheetLayout`): its grid, in inches."""

    code: str
    name: str
    columns: int
    rows: int
    width: Decimal
    height: Decimal
    top: Decimal
    left: Decimal
    gap_x: Decimal
    gap_y: Decimal
    rounded: bool
    #: Labels on one sheet.
    cells: int


#: A printer correction's percent, as a test page reads it.
_CorrectionPercent = Annotated[
    Decimal, Field(ge=90, le=110, max_digits=4, decimal_places=1)
]


class LabelCorrectionIn(BaseModel):
    """How large the printer prints a page of labels, percent each way.

    90 to 110, one decimal place; 100 both ways is none.
    """

    model_config = ConfigDict(extra="forbid")

    across: _CorrectionPercent
    down: _CorrectionPercent


class LabelCorrectionOut(BaseModel):
    """The installation's printer correction; 100 both ways when none is set."""

    across: Decimal
    down: Decimal


class LabelLookupUrlOut(BaseModel):
    """The address a scanned label opens (`LABEL_LOOKUP_URL`)."""

    #: With `{item_code}` and `{view}` (`coins` or `currency`) to fill in.
    lookup_url: str


class LabelOut(BaseModel):
    """One item's label: its lines, empty ones left out."""

    item_id: int
    item_code: str
    lines: list[str]


class LabelRunOut(BaseModel):
    """The labels one sheet product prints, in item-number order."""

    #: A `LabelSheetOut.code`.
    sheet: str
    labels: list[LabelOut]


class LabelRunsOut(BaseModel):
    """A run of labels: one `LabelRunOut` per sheet that has any."""

    runs: list[LabelRunOut]
    #: Item codes in the batch that are no longer labelable -- sold, say,
    #: since they joined. Not printed, and left in the batch to be removed.
    #: Always empty for a run not drawn from the batch.
    skipped: list[str]


#: A whole collection's run is a few thousand labels; the cap only stops an
#: unbounded request.
_MOST_LABELS = 20_000


class LabelItemsIn(BaseModel):
    """Items to add to the print batch, or whose waiting labels to settle."""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[int] = Field(min_length=1, max_length=_MOST_LABELS)


class PrintedLabelIn(BaseModel):
    """One label as it printed: the lines its run returned, unchanged."""

    model_config = ConfigDict(extra="forbid")

    item_id: int
    #: Bounded well above any label: none runs past four lines. A line holds
    #: no line break: the lines are stored joined by one.
    lines: Annotated[
        list[Annotated[str, Field(max_length=500, pattern=r"^[^\r\n]*$")]],
        Field(max_length=8),
    ]


class LabelsPrintedIn(BaseModel):
    """Labels that printed correctly, and the run they were printed from."""

    model_config = ConfigDict(extra="forbid")

    #: Printing the batch empties it of what printed.
    source: LabelSource
    #: What each label says on the sheet. Recorded as sent, not as the item
    #: reads now: an edit made between the run and the answer leaves the
    #: printed label needing a new one.
    labels: list[PrintedLabelIn] = Field(min_length=1, max_length=_MOST_LABELS)


class LabelBatchAddedOut(BaseModel):
    """What adding a search's matches to the print batch did."""

    #: Items the search matched, on every page.
    matched: int
    #: Labelable matches newly put in the batch.
    added: int
    #: Labelable matches that were in the batch already.
    already: int
    #: Matches that take no label (sold, graded, a roll...), passed over.
    not_labelable: int


class LabelBatchClearedOut(BaseModel):
    """How many items clearing the print batch took out of it."""

    cleared: int


class LabelsRecordedOut(BaseModel):
    """How many of the items named were labelable, and so are recorded."""

    recorded: int


class LabelWaitingRunOut(BaseModel):
    """Printed labels of one sheet product from one *Yes*, not yet applied."""

    #: When they printed: one *Yes* stamps every label of its run alike.
    printed_at: datetime
    #: A `LabelSheetOut.code`.
    sheet: str
    #: In item-number order, the order they printed on the sheet; the lines
    #: are those printed, not what the item reads now.
    labels: list[LabelOut]


class LabelsAppliedOut(BaseModel):
    """What *Applied* or *Not used* did."""

    #: How many waiting labels were applied, or returned.
    done: int
    #: The items named that had no printed label waiting, by item code:
    #: left as they were.
    not_waiting: list[str]


# --------------------------------------------------------------------------
# Currency sets (docs/specs/currency-set-design.md)
# --------------------------------------------------------------------------


class ItemSetIn(BaseModel):
    """Make a currency set of two or more notes."""

    model_config = ConfigDict(extra="forbid")

    #: A `set_form` code whose `for_kind` is `currency`.
    set_form: str
    name: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    #: The notes, by id or by item code (as a person types them); two or
    #: more between the two lists.
    item_ids: list[int] = Field(default_factory=list)
    item_codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _two_or_more(self) -> ItemSetIn:
        if len(self.item_ids) + len(self.item_codes) < 2:
            raise ValueError("a set needs two or more notes")
        return self


class ItemSetUpdate(BaseModel):
    """A change to a set's form, name or notes; a field left out is kept."""

    model_config = ConfigDict(extra="forbid")

    set_form: str | None = None
    name: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class ItemSetMembersIn(BaseModel):
    """Notes to add to a set, by id or by item code."""

    model_config = ConfigDict(extra="forbid")

    item_ids: list[int] = Field(default_factory=list)
    item_codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_or_more(self) -> ItemSetMembersIn:
        if not self.item_ids and not self.item_codes:
            raise ValueError("name a note to add")
        return self


class ItemSetJoinIn(BaseModel):
    """Join the set another note is in, named by its item code."""

    model_config = ConfigDict(extra="forbid")

    item_code: str = Field(min_length=1)


class ItemSetPriceIn(BaseModel):
    """One note's new item cost, in a price shared across a set."""

    model_config = ConfigDict(extra="forbid")

    item_id: int
    item_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class ItemSetPricesIn(BaseModel):
    """Share a price across notes of one set that are on one purchase.

    `equal` divides the notes' combined item cost evenly; otherwise `prices`
    gives every one of them its new cost, which must add up to that combined
    cost to the cent. Either way shipping is re-divided in proportion.
    """

    model_config = ConfigDict(extra="forbid")

    item_ids: list[int] = Field(min_length=2)
    equal: bool = False
    prices: list[ItemSetPriceIn] = Field(default_factory=list)


class ItemSetMemberOut(BaseModel):
    """One note in a set, as its panel lists it."""

    id: int
    item_code: str
    serial_number: str | None
    #: The Federal Reserve district's code, A through L, where the note has one.
    fed_district: str | None
    #: `dc` or `fw`, where recorded.
    printing_facility: str | None
    purchase_order_id: int | None
    order_number: str | None
    item_cost: Decimal
    shipping_cost: Decimal


class ItemSetOut(BaseModel):
    """A currency set and the notes in it, by item code."""

    id: int
    set_form: str
    set_form_label: str
    name: str | None
    notes: str | None
    members: list[ItemSetMemberOut]


class MessageIn(BaseModel):
    """A message a buyer sends; `messaging.clean_body` applies the real rule."""

    model_config = ConfigDict(extra="forbid")

    #: The edge limit only keeps a huge body cheap to refuse.
    body: str = Field(max_length=8000)
    listing_id: int | None = None
    sales_order_id: int | None = None
    buyer_offer_id: int | None = None


class MessageOut(BaseModel):
    """One message as either side reads it; never who, only which side, wrote it."""

    id: int
    from_owner: bool
    body: str
    created_at: datetime
    listing_id: int | None
    #: The catalog's title for the listing; null when there is no listing or it
    #: has no public title.
    listing_title: str | None
    sales_order_id: int | None
    buyer_offer_id: int | None


class ThreadOut(BaseModel):
    """The buyer's conversation: the newest messages, oldest first."""

    messages: list[MessageOut]
    #: More messages lie before the first one returned.
    older: bool
    can_send: bool
    cannot_send_reason: Literal["email_unverified", "blocked"] | None
    unread: int


class ReadIn(BaseModel):
    """Mark messages read up to and including this message id."""

    through: int = Field(ge=1)


class UnreadOut(BaseModel):
    """How many of the other side's messages are unread."""

    unread: int


class ConversationSummaryOut(BaseModel):
    """One conversation as the owner's list shows it."""

    id: int
    customer_id: int
    customer_name: str
    customer_email: str | None
    last_message_at: datetime | None
    #: The newest message's first 120 characters; empty before any message.
    preview: str
    #: The buyer's messages the owner has not read.
    unread: int
    blocked: bool


class ConversationOut(ConversationSummaryOut):
    """A conversation with its newest messages, oldest first."""

    messages: list[MessageOut]
    #: More messages lie before the first one returned.
    older: bool


class ConversationRefOut(BaseModel):
    """The id of a customer's conversation."""

    id: int


class BlockedIn(BaseModel):
    """Turn a buyer's messages to the shop off or on."""

    model_config = ConfigDict(extra="forbid")

    blocked: bool


# --------------------------------------------------------------------------
# Buyers' offers
# --------------------------------------------------------------------------


class OfferQuoteIn(BaseModel):
    """An amount a buyer is thinking of offering on a listing."""

    model_config = ConfigDict(extra="forbid")

    listing_id: int
    amount: Money


class OfferQuoteOut(BaseModel):
    """What a step at that amount would carry, to the cent."""

    subtotal: Decimal
    shipping: Decimal
    #: How much of `shipping` is insurance; already in it.
    insurance: Decimal
    tax: Decimal
    total: Decimal


class BuyerOfferIn(BaseModel):
    """A buyer's offer, with the total they were shown (`OfferQuoteOut`)."""

    model_config = ConfigDict(extra="forbid")

    listing_id: int
    amount: Money
    expected_total: Money


class BuyerCounterIn(BaseModel):
    """A buyer's counter, with the total they were shown."""

    model_config = ConfigDict(extra="forbid")

    amount: Money
    expected_total: Money


class OwnerCounterIn(BaseModel):
    """The owner's counter to a buyer's step."""

    model_config = ConfigDict(extra="forbid")

    amount: Money


class BuyerOfferStepOut(BaseModel):
    """One amount put forward, with everything the buyer would pay for it."""

    amount: Decimal
    subtotal: Decimal
    shipping: Decimal
    #: How much of `shipping` is insurance; already in it.
    insurance: Decimal
    tax: Decimal
    total: Decimal
    from_owner: bool
    created_at: datetime


class BuyerOfferOut(BaseModel):
    """One negotiation as the buyer sees it.

    Read by `now`: an open offer whose last step has run out shows as
    `expired`, with nobody to answer, even before the sweep ends it.
    """

    id: int
    listing_id: int
    #: The catalog's title (`messaging.public_listing_title`).
    listing_title: str
    #: The item's primary photograph, its thumbnail; null without one.
    item_photo_url: str | None
    status: Literal["open", "accepted", "declined", "expired", "withdrawn"]
    ended_reason: str | None
    #: Who must answer next; null once the offer has ended.
    waiting_on: Literal["owner", "buyer"] | None
    #: When the last step runs out; null once the offer has ended otherwise
    #: than by running out.
    expires_at: datetime | None
    #: The order an accepted offer became.
    sales_order_id: int | None
    #: That order's status code; null without one.
    order_status: str | None = None
    #: As on the order (`OrderOut.pay_by`): when the buyer must pay it by,
    #: while they may pay it now; else null.
    pay_by: datetime | None = None
    #: As on the order (`OrderOut.charge_pending`): the shop's charge of
    #: the saved method awaits PayPal.
    charge_pending: bool = False
    #: Oldest first.
    steps: list[BuyerOfferStepOut]


class OfferCustomerOut(BaseModel):
    """Who made an offer, for the owner."""

    id: int
    name: str


class ConsoleBuyerOfferOut(BuyerOfferOut):
    """One negotiation as the owner sees it: the buyer's too."""

    customer: OfferCustomerOut
    #: The item offered on, which the console links to; null only for a
    #: listing with no item, which never takes offers.
    item_code: str | None
    #: That item's kind code, which says whether the link is to Coins or
    #: Currency.
    item_kind: str | None


# --- marketplaces (routers/marketplaces.py) ---------------------------------

#: An id a marketplace gives a profile, policy or category: a positive whole
#: number of at most twenty digits.
MarketplaceChoiceId = Annotated[int, Field(gt=0, lt=10**20)]


class MarketplaceCreate(BaseModel):
    """Connect a platform to a marketplace account; it starts signed out."""

    model_config = ConfigDict(extra="forbid")

    sales_venue_id: int
    provider: Literal["etsy", "ebay"]


class MarketplaceSettings(BaseModel):
    """The shop's own choices a listing needs; null is not chosen yet.

    Etsy needs a shipping profile, a return policy and a processing profile
    (`readiness_state_id`); eBay the business policies for shipping
    (`fulfillment_policy_id`), returns and payment, and the ZIP code items
    ship from. Both need a category per item kind code (`categories`, kind
    code to category id; in an update a null clears one), and take one for a
    group in a kind, keyed `coin/morgan_dollar`, and for sales lots, keyed
    `sales_lot` (`marketplaces.categories`).
    """

    model_config = ConfigDict(extra="forbid")

    shipping_profile_id: MarketplaceChoiceId | None = None
    return_policy_id: MarketplaceChoiceId | None = None
    readiness_state_id: MarketplaceChoiceId | None = None
    fulfillment_policy_id: MarketplaceChoiceId | None = None
    payment_policy_id: MarketplaceChoiceId | None = None
    postal_code: Annotated[str, Field(pattern=r"^[0-9]{5}$")] | None = None
    categories: dict[str, MarketplaceChoiceId | None] | None = None


class MarketplaceUpdate(BaseModel):
    """Turn a connection on or off, or change its choices.

    Omitted fields are left alone; in `settings`, an omitted choice is left
    alone and an explicit null clears it.
    """

    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    settings: MarketplaceSettings | None = None
    #: Turn it off even though ccweb's listings are still for sale there,
    #: whose sales ccweb then stops finding. Without it that is a 409
    #: (`MarketplaceStillForSaleOut`).
    confirm_active: bool = False
    #: The version the page loaded; a mismatch is a 409.
    version: int


class MarketplaceStillForSaleOut(BaseModel):
    """The 409 body when turning a connection off would leave listings unwatched."""

    detail: str
    #: ccweb's listings still for sale on the marketplace.
    still_for_sale: int


class MarketplaceOrderOut(BaseModel):
    """An order a marketplace reported that the owner should look at."""

    id: int
    connection_id: int
    external_order_id: str
    external_status: str
    listing_id: int | None
    sales_order_id: int | None
    tax_amount: Decimal | None
    note: str | None
    created_at: datetime


class MarketplaceOut(BaseModel):
    """One platform's marketplace connection; never a token."""

    id: int
    sales_venue_id: int
    venue_code: str
    venue_name: str
    provider: str
    shop_id: str | None
    shop_name: str | None
    is_enabled: bool
    signed_out: bool
    last_checked_at: datetime | None
    last_error: str | None
    settings: MarketplaceSettings
    #: Orders that need a look and are not dismissed, oldest first.
    attention: list[MarketplaceOrderOut]
    #: Moves only when Enabled or a choice does, not with an order check.
    version: int


class MarketplaceCheckOut(BaseModel):
    """How one order check of a connection went (Check now)."""

    #: Sales recorded from the marketplace's orders.
    recorded: int
    #: Orders newly sent to Needs attention.
    attention: int
    #: Pending or failed listings sent again.
    retried: int
    #: Why the check stopped short, safe to show; None when it ran through.
    error: str | None


class AuthorizeOut(BaseModel):
    """Where the browser goes to approve ccweb on the marketplace."""

    authorize_url: str


class MarketplaceChoice(BaseModel):
    """One of the shop's own settings: its id on the marketplace and a label."""

    id: str
    label: str


class MarketplaceCategoryOut(BaseModel):
    """A marketplace category: its id and its full path of names."""

    id: int
    path: str


class MarketplaceChoicesOut(BaseModel):
    """What the shop has to choose from; a list its marketplace lacks is empty."""

    #: Etsy's shipping profiles, or eBay's shipping policies.
    shipping_profiles: list[MarketplaceChoice]
    return_policies: list[MarketplaceChoice]
    readiness_states: list[MarketplaceChoice]
    payment_policies: list[MarketplaceChoice]
    #: The categories chosen now, by name; one the marketplace dropped is absent.
    categories: list[MarketplaceCategoryOut]
