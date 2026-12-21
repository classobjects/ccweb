# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Identification: four concepts that are routinely conflated.

  grading agency     who certified it        -> inventory_item.grading_service_id
  certificate serial unique to one holder    -> item_certification.cert_number
  note serial        printed on the banknote -> currency_detail.serial_number
  type number        shared by all of a type -> friedberg_number / pcgs_type

The last is the subtle one: a Friedberg or PCGS number identifies a *type*, not
an individual object. Two identical notes share a Friedberg number and have
different serial numbers.

Both catalogs are commercial, with no bulk license available, so both are
curated tables that grow with use rather than seeded datasets. Resolution
against them is a **proposal**, never a derivation -- see
`app.routers.friedberg`.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..fr_format import CHARTER_TYPE_SQL, VARIETY_SQL
from .base import Base, ProvenanceSource, TimestampMixin, enum_column, utcnow

__all__ = [
    "FriedbergNumber",
    "ItemAttributeLink",
    "ItemCertification",
    "ItemError",
    "PcgsType",
]

# Foreign-key targets stay strings so SQLAlchemy resolves them at
# mapper-configuration time; a column object would force an import
# between model modules.
_FK_INVENTORY_ITEM = "inventory_item.id"
_FK_USERS = "users.id"

_ON_DELETE_SET_NULL = "SET NULL"


class ItemCatalogNumber(TimestampMixin, Base):
    """A number a catalog gives the item: Criswell NC-125, Pick 123a.

    Several per item, in the order they were recorded; the same number once
    per catalog (`uq_item_catalog_number`). Text, as typed: a catalog's
    numbers carry letters, dashes and state prefixes, and nothing reads a
    meaning out of them. A note's Friedberg number is not one of these.
    """

    __tablename__ = "item_catalog_number"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Not indexed alone: `uq_item_catalog_number` leads with it.
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="CASCADE"), nullable=False
    )
    catalog_id: Mapped[int] = mapped_column(
        ForeignKey("catalog.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint(
            "inventory_item_id", "catalog_id", "number", name="uq_item_catalog_number"
        ),
        CheckConstraint("btrim(number) <> ''", name="ck_item_catalog_number_not_blank"),
    )


class ItemCertification(TimestampMixin, Base):
    """A grading certificate.

    One to many, not one to one: a lot may contain several certified pieces,
    and each certificate number is its own row -- once per item
    (`uq_item_certification_item_number`), since the editor keys an item's
    certificates by number.
    """

    __tablename__ = "item_certification"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Not indexed alone: `uq_item_certification_item_number` leads with it.
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="CASCADE"), nullable=False
    )
    grading_service_id: Mapped[int | None] = mapped_column(
        ForeignKey("grading_service.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    #: Text, always -- certificate serials carry leading zeros and letters.
    cert_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: The grading service's population for this grade -- how many it has
    #: graded at it, and higher -- as the owner read them off the cert page
    #: on `pop_as_of`. Typed, never fetched (docs/reference-data.md).
    pop_at_grade: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pop_higher: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pop_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: The full-size image of the holder's front and of its back, on the
    #: grading service's own image host, as its cert page links them. Kept by
    #: the PMG and NGC certs imports (`routers.pmg_certs`,
    #: `routers.ngc_certs`) and shown as links; never fetched by the server.
    #: PMG's files are named the other way round: the
    #: front is its `_REV.jpg` (`app.pmg_cert.PMG_FILE`).
    image_front_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    image_back_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    #: The grading service's guide value for the piece, in dollars, and the
    #: day it was read: typed by the owner, or filled by an import of the
    #: cert pages the owner's own browser saved (docs/reference-data.md).
    #: Recorded on the owner's piece only; never shipped, never shown to
    #: buyers.
    price_guide: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    price_guide_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "inventory_item_id", "cert_number", name="uq_item_certification_item_number"
        ),
        CheckConstraint(
            "pop_at_grade IS NULL OR pop_at_grade >= 0",
            name="ck_item_certification_pop_at_grade_non_negative",
        ),
        CheckConstraint(
            "pop_higher IS NULL OR pop_higher >= 0",
            name="ck_item_certification_pop_higher_non_negative",
        ),
        CheckConstraint(
            "price_guide IS NULL OR price_guide >= 0",
            name="ck_item_certification_price_guide_non_negative",
        ),
    )


class ItemError(Base):
    """One mint or printing error recorded on an item.

    Many rows per item, not one FK on `inventory_item`: miscut and overprint
    errors commonly appear on the same bill, and a single `error_type_id`
    column cannot express that. Placed here rather than on the item itself
    because it is an identification of a feature of the object, the same
    role `ItemAttributeLink` and `ItemCertification` play.

    The unique constraint on `(inventory_item_id, error_type_id)` means the
    same error cannot be recorded twice on one item -- it is the same fact,
    not two.
    """

    __tablename__ = "item_error"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: An error is meaningless without its item, so it is deleted with it.
    #: Not indexed alone: `uq_item_error_item_type` leads with it.
    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="CASCADE"), nullable=False
    )
    #: RESTRICT, matching every other classifier FK here: a type in use
    #: cannot be deleted out from under the rows that reference it.
    error_type_id: Mapped[int] = mapped_column(
        ForeignKey("error_type.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    #: Free text, per error -- so miscut and overprint on the same bill each
    #: get their own note rather than sharing one field. Never inferred from
    #: free text: see the note in `backend/data/reference/error_type.json`.
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: A machine guess must never be indistinguishable from a curated fact.
    source: Mapped[ProvenanceSource] = mapped_column(
        enum_column(ProvenanceSource, "provenance_source"),
        default=ProvenanceSource.manual,
        nullable=False,
    )
    #: SET NULL rather than CASCADE: removing an account must not erase the
    #: record that the error was noted.
    noted_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    noted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "inventory_item_id", "error_type_id", name="uq_item_error_item_type"
        ),
    )


class ItemAttributeLink(Base):
    """Many-to-many: what an item is, beyond its grade.

    Star Note and No Motto describe the object; they do not describe its
    condition, and putting them in the grade column is what makes condition
    unqueryable.

    **A removed attribute stays removed.** A rule that reads the serial or
    the facts would put a deleted link straight back, so a person removing
    one sets `removed_at` and the row stays; every reader skips it and every
    rule leaves it alone (app.item_attributes).
    docs/specs/item-attributes-design.md, section 2.
    """

    __tablename__ = "item_attribute_link"

    inventory_item_id: Mapped[int] = mapped_column(
        ForeignKey(_FK_INVENTORY_ITEM, ondelete="CASCADE"), primary_key=True
    )
    item_attribute_id: Mapped[int] = mapped_column(
        ForeignKey("item_attribute.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )
    #: `derived` for a rule's reading, `manual` for a person's.
    source: Mapped[ProvenanceSource] = mapped_column(
        enum_column(ProvenanceSource, "provenance_source"),
        default=ProvenanceSource.manual,
        nullable=False,
    )
    #: Which rule derived it (`serial_pattern`, `attribute_rule`, `no_cost`);
    #: None for a person's, and for a derived link that names no rule.
    derived_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    noted_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    noted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    #: Set when a person removed the attribute, a rule's or their own; the
    #: row is kept so no rule adds it back.
    removed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FriedbergNumber(TimestampMixin, Base):
    """US currency type catalog.

    ``fr_number`` is unconditionally unique so that a licensed dataset could
    later be merged in on the catalog number without creating duplicates.

    The identifying *tuple* is only partially unique: a plain unique index over
    it would reject two differently half-known types, which is a normal state
    for a catalog built by hand as notes arrive.
    """

    __tablename__ = "friedberg_number"

    id: Mapped[int] = mapped_column(primary_key=True)
    fr_number: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Unused scaffolding: nothing writes or reads it.
    base_number: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    district_letter: Mapped[str | None] = mapped_column(String(1), nullable=True)

    note_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("note_type.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    denomination_id: Mapped[int | None] = mapped_column(
        ForeignKey("denomination.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    series_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    series_letter: Mapped[str | None] = mapped_column(String(4), nullable=True)
    seal_color_id: Mapped[int | None] = mapped_column(
        ForeignKey("seal_color.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    signature_combination_id: Mapped[int | None] = mapped_column(
        ForeignKey("signature_combination.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    size_class: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Printed on a web press rather than sheet-fed; None when not known. The
    #: two printings of one series, district and denomination are different
    #: types with different numbers, so this is part of the identity below.
    web_press: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: Where it was printed, `dc` or `fw`; None when not known. Washington's
    #: and Fort Worth's printings of one series carry different numbers, so
    #: this is part of the identity below, as `web_press` is.
    printing_facility: Mapped[str | None] = mapped_column(String(2), nullable=True)
    #: A star note's number (`9906-A*`) and a mule's (`9907-Em`), read from
    #: `fr_number`, past any seal shade (`9906-A* LGS`) -- the same rule as
    #: `app.fr_format.fr_traits`. Generated, so they can never disagree with
    #: the number. Part of the identity below: a mule differs from its plain
    #: type only by its plates and a star note only by its serial, neither a
    #: catalog fact, so without these the index would hold all three to be
    #: one type.
    is_star: Mapped[bool] = mapped_column(
        Boolean,
        Computed("fr_number ~ '[*]( (LGS|DGS))?$'", persisted=True),
        nullable=False,
    )
    is_mule: Mapped[bool] = mapped_column(
        Boolean,
        Computed("fr_number ~ 'm[*]?( (LGS|DGS))?$'", persisted=True),
        nullable=False,
    )
    #: The variety the number names after its digits (`N` of `1613N`,
    #: `sub18` of `1613sub18`, empty for `1613`) -- `app.fr_format.fr_variety`.
    #: Generated, and part of the identity below, so a variety recorded on
    #: purpose (`separate_variety`) can stand beside its plain type.
    variety: Mapped[str] = mapped_column(
        String(8), Computed(VARIETY_SQL, persisted=True), nullable=False
    )
    #: A 1929 National Bank Note's Type 1 or Type 2, read from the number
    #: (`1801-1`, `1801-2`) -- `app.fr_format.fr_charter_type` -- else None.
    #: Generated, and part of the identity below: the two types share every
    #: other catalog fact.
    charter_type: Mapped[int | None] = mapped_column(
        Integer, Computed(CHARTER_TYPE_SQL, persisted=True), nullable=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    source: Mapped[ProvenanceSource] = mapped_column(
        enum_column(ProvenanceSource, "provenance_source"),
        default=ProvenanceSource.manual,
        nullable=False,
    )
    #: Set when a person confirms the row, which is what turns a proposal into
    #: a fact the next lookup can trust.
    verified_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("fr_number", name="uq_friedberg_number_fr_number"),
        # NULLS NOT DISTINCT: most series have no letter, and with NULLs
        # distinct the index would not fire for them, so the same type could
        # be recorded twice under two numbers. For the same reason every
        # column that tells two types apart is a member: the signatures (many
        # series differ by nothing else) and the seal (a wartime brown or
        # yellow seal beside the regular blue) among them.
        Index(
            "uq_friedberg_number_identity",
            "denomination_id",
            "series_year",
            "series_letter",
            "note_type_id",
            "district_letter",
            "web_press",
            "signature_combination_id",
            "seal_color_id",
            "printing_facility",
            "is_star",
            "is_mule",
            "variety",
            "charter_type",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text(
                "denomination_id IS NOT NULL AND series_year IS NOT NULL "
                "AND note_type_id IS NOT NULL"
            ),
        ),
        CheckConstraint(
            "size_class IS NULL OR size_class IN ('large', 'small', 'fractional')",
            name="ck_friedberg_number_size_class",
        ),
        CheckConstraint(
            "printing_facility IS NULL OR printing_facility IN ('dc', 'fw')",
            name="ck_friedberg_number_printing_facility",
        ),
    )


class PcgsType(TimestampMixin, Base):
    """Coin type catalog.

    The coin-side complement to a Friedberg number: it identifies the type, so
    every 1881-S Morgan shares one PCGS number regardless of grade.

    Unused scaffolding: the table exists and `coin_detail.pcgs_type_id`
    points at it, but nothing writes a row or reads one.
    """

    __tablename__ = "pcgs_type"

    id: Mapped[int] = mapped_column(primary_key=True)
    pcgs_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    denomination_id: Mapped[int | None] = mapped_column(
        ForeignKey("denomination.id", ondelete="RESTRICT"), index=True, nullable=True
    )
    series: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    variety: Mapped[str | None] = mapped_column(String(128), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    mint_id: Mapped[int | None] = mapped_column(
        ForeignKey("mint.id", ondelete="RESTRICT"), index=True, nullable=True
    )

    source: Mapped[ProvenanceSource] = mapped_column(
        enum_column(ProvenanceSource, "provenance_source"),
        default=ProvenanceSource.manual,
        nullable=False,
    )
    verified_by_id: Mapped[int | None] = mapped_column(
        ForeignKey(_FK_USERS, ondelete=_ON_DELETE_SET_NULL), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("pcgs_number", name="uq_pcgs_type_number"),
        Index(
            "uq_pcgs_type_identity",
            "denomination_id",
            "year",
            "mint_id",
            "variety",
            unique=True,
            postgresql_where=text(
                "denomination_id IS NOT NULL AND year IS NOT NULL "
                "AND mint_id IS NOT NULL"
            ),
        ),
    )
