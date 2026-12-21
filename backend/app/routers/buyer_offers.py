# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The owner's side of buyers' offers, `/api/buyer-offers`. A manager only.

A thin router over `app.buyer_offers`, which has no staff check of its own for
`by_owner=True`: the manager dependency here is that check. The transaction
and the read-by-`now` rule are `routers.store_offers`'s, shared.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import ColumnElement, and_, case, func, not_, select
from sqlalchemy.orm import Session, selectinload

from .. import buyer_offers
from ..buyer_offers import OfferRefused
from ..deps import AdminUser, DbSession
from ..marketplaces import sync
from ..models import (
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Customer,
    InventoryItem,
    Listing,
)
from ..models.base import utcnow
from ..schemas import ConsoleBuyerOfferOut, OfferCustomerOut, OwnerCounterIn
from ._paging import DEFAULT_LIMIT, Limit, Offset, page
from .marketplaces import MarketClients
from .store_offers import offers_out, refusal, refuse_payments_off

router = APIRouter(prefix="/buyer-offers", tags=["offers"])


def _console_out(
    db: Session, offers: list[BuyerOffer], now: datetime
) -> list[ConsoleBuyerOfferOut]:
    """The offers as the owner reads them: as the buyer does, with the buyer.

    And with the item's code and kind, so the console can link to it.
    """
    customers = {
        customer.id: customer
        for customer in db.scalars(
            select(Customer).where(
                Customer.id.in_({offer.customer_id for offer in offers})
            )
        )
    }
    items = {
        listing.id: listing.inventory_item
        for listing in db.scalars(
            select(Listing)
            .where(Listing.id.in_({offer.listing_id for offer in offers}))
            .options(
                selectinload(Listing.inventory_item).selectinload(
                    InventoryItem.item_kind
                )
            )
        )
    }
    out = []
    for offer, shown in zip(offers, offers_out(db, offers, now), strict=True):
        item = items[offer.listing_id]
        out.append(
            ConsoleBuyerOfferOut(
                **shown.model_dump(),
                customer=OfferCustomerOut(
                    id=offer.customer_id,
                    name=customers[offer.customer_id].display_name,
                ),
                item_code=item.item_code if item else None,
                item_kind=item.item_kind.code if item else None,
            )
        )
    return out


def _one(db: Session, offer: BuyerOffer) -> ConsoleBuyerOfferOut:
    """One offer after a write: re-read, so acceptance's own commits show."""
    db.expire(offer)
    return _console_out(db, [offer], utcnow())[0]


def _live(now: datetime) -> tuple[ColumnElement[bool], ColumnElement[datetime]]:
    """Whether an offer is open and its last step not run out; that step's end."""
    last_expiry = (
        select(func.max(BuyerOfferStep.expires_at))
        .where(BuyerOfferStep.buyer_offer_id == BuyerOffer.id)
        .correlate(BuyerOffer)
        .scalar_subquery()
    )
    live = and_(BuyerOffer.status == BuyerOfferStatus.open, last_expiry > now)
    return live, last_expiry


@router.get("", response_model=list[ConsoleBuyerOfferOut])
def list_buyer_offers(
    db: DbSession,
    _: AdminUser,
    response: Response,
    wanted: Annotated[Literal["open", "ended"] | None, Query(alias="status")] = None,
    listing_id: int | None = None,
    item_id: int | None = None,
    offer_id: int | None = None,
    limit: Limit = DEFAULT_LIMIT,
    offset: Offset = 0,
) -> list[ConsoleBuyerOfferOut]:
    """Buyers' offers: open ones first, soonest to run out, then the newest.

    `status=open` is those still waiting on an answer; `ended` the rest, a
    step that has run out included. `offer_id` asks for that one offer, as a
    message about it links to. One page at a time, with how many match in
    `X-Total-Count`.
    """
    now = utcnow()
    live, last_expiry = _live(now)
    stmt = select(BuyerOffer)
    if offer_id is not None:
        stmt = stmt.where(BuyerOffer.id == offer_id)
    if wanted == "open":
        stmt = stmt.where(live)
    elif wanted == "ended":
        stmt = stmt.where(not_(live))
    if listing_id is not None:
        stmt = stmt.where(BuyerOffer.listing_id == listing_id)
    if item_id is not None:
        stmt = stmt.where(
            BuyerOffer.listing_id.in_(
                select(Listing.id).where(Listing.inventory_item_id == item_id)
            )
        )
    paged = page(db, stmt, response, limit=limit, offset=offset)
    offers = db.scalars(
        paged.options(selectinload(BuyerOffer.steps)).order_by(
            case((live, 0), else_=1),
            case((live, last_expiry), else_=None).asc().nulls_last(),
            BuyerOffer.id.desc(),
        )
    ).all()
    return _console_out(db, list(offers), now)


@router.post("/{offer_id}/counter", response_model=ConsoleBuyerOfferOut)
def counter_offer(
    offer_id: int, body: OwnerCounterIn, db: DbSession, user: AdminUser
) -> ConsoleBuyerOfferOut | JSONResponse:
    """Answer the buyer's step with a counter, below the owner's last.

    503 with payments off, as the store's counter: one the buyer accepted
    could never be charged.
    """
    refuse_payments_off()
    try:
        offer = buyer_offers.counter(
            db, offer_id, body.amount, by_owner=True, user=user, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return _one(db, offer)


@router.post("/{offer_id}/accept", response_model=ConsoleBuyerOfferOut)
def accept_offer(
    offer_id: int,
    db: DbSession,
    user: AdminUser,
    clients: MarketClients,
    background: BackgroundTasks,
) -> ConsoleBuyerOfferOut | JSONResponse:
    """Accept the buyer's step: the order is placed and the buyer charged.

    The item's other listings drop to quantity 0 with the store's and are
    sent to their marketplaces once the answer has gone
    (`sync.push_for_orders_later`).
    """
    try:
        offer = buyer_offers.accept(
            db, offer_id, by_owner=True, user=user, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    if offer.sales_order_id is not None:
        sync.push_for_orders_later(
            background, db, [offer.sales_order_id], client_for=clients
        )
    return _one(db, offer)


@router.post("/{offer_id}/decline", response_model=ConsoleBuyerOfferOut)
def decline_offer(
    offer_id: int, db: DbSession, user: AdminUser
) -> ConsoleBuyerOfferOut | JSONResponse:
    """Decline the buyer's step, ending the offer."""
    try:
        offer = buyer_offers.decline(
            db, offer_id, by_owner=True, user=user, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return _one(db, offer)
