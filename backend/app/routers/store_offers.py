# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The buyer's side of offers, `/api/my-offers`.

A thin router: every rule lives in `app.buyer_offers`. A refusal there becomes
the same status and sentence here (an incomplete account the 409 checkout
answers, `store_checkout.incomplete_response`).

**The transaction.** On success the router commits. On a refusal it rolls
back -- `make_offer` and `counter` may have added rows before acceptance
refused -- except for a refusal carrying `OfferRefused.keep_writes`: the call
that has just ended the offer as expired and queued both sides' mail, so that
is committed before the refusal is answered. Acceptance commits itself; a
rollback after it is a no-op, so a refusal it raises after its own commit
undoes nothing.

**What is shown** is read by `now` and never written: an open offer whose last
step has run out shows as `expired`, with nobody to answer
(`buyer_offers.lapsed`), until the sweep or the next answer ends it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import buyer_offers
from ..buyer_offers import OfferRefused
from ..config import settings
from ..deps import DbSession
from ..marketplaces import sync
from ..messaging import public_listing_title
from ..models import (
    BuyerOffer,
    BuyerOfferStatus,
    Customer,
    InventoryItem,
    ItemImage,
    Listing,
    SalesOrder,
    SalesOrderStatus,
)
from ..models.base import utcnow
from ..schemas import (
    BuyerCounterIn,
    BuyerOfferIn,
    BuyerOfferOut,
    BuyerOfferStepOut,
    OfferQuoteIn,
    OfferQuoteOut,
)
from ..store_checkout import CheckoutIncomplete, incomplete_response
from .account import Buyer
from .catalog import photograph
from .marketplaces import MarketClients

router = APIRouter(prefix="/my-offers", tags=["offers"])


# --------------------------------------------------------------------------
# Shared with the console's router
# --------------------------------------------------------------------------


def refusal(db: Session, exc: OfferRefused) -> JSONResponse:
    """End the transaction as the refusal needs, and answer it.

    Committed for a refusal with `keep_writes` (an expiry the call wrote),
    so it sticks; rolled back for every other refusal. An incomplete
    account is answered as checkout answers it, with what it lacks.
    """
    if exc.keep_writes:
        db.commit()
    else:
        db.rollback()
    if exc.missing is not None:
        return incomplete_response(CheckoutIncomplete(exc.missing))
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


def _shown(
    offer: BuyerOffer, now: datetime
) -> tuple[str, str | None, str | None, datetime | None]:
    """Status, ending, whose turn and deadline, as shown at `now`.

    A lapsed step shows as expired before anything has ended it; an offer
    that ended otherwise has no deadline.
    """
    last = offer.steps[-1]
    if buyer_offers.lapsed(offer, now):
        return "expired", buyer_offers.EXPIRED_REASON, None, last.expires_at
    if offer.status is BuyerOfferStatus.open:
        turn = "owner" if buyer_offers.waiting_on_owner(offer) else "buyer"
        return "open", None, turn, last.expires_at
    deadline = last.expires_at if offer.status is BuyerOfferStatus.expired else None
    return offer.status.value, offer.ended_reason, None, deadline


def offers_out(
    db: Session, offers: Sequence[BuyerOffer], now: datetime
) -> list[BuyerOfferOut]:
    """The offers as a buyer reads them, in the order given.

    One query for their listings, items and primary photographs, and one
    each for their orders' status, `pay_by` and `charge_pending`, as the
    order JSON carries them; the steps are the caller's to have loaded.
    """
    ids = {offer.listing_id for offer in offers}
    listings = {
        listing.id: listing
        for listing in db.scalars(
            select(Listing)
            .where(Listing.id.in_(ids))
            .options(
                selectinload(Listing.inventory_item)
                .selectinload(InventoryItem.images)
                .selectinload(ItemImage.image)
            )
        )
    }
    order_ids = [o.sales_order_id for o in offers if o.sales_order_id is not None]
    order_status = dict(
        db.execute(
            select(SalesOrder.id, SalesOrderStatus.code)
            .join(
                SalesOrderStatus,
                SalesOrderStatus.id == SalesOrder.sales_order_status_id,
            )
            .where(SalesOrder.id.in_(order_ids))
        )
        .tuples()
        .all()
    )
    pay_by = buyer_offers.pay_by_order(db, order_ids)
    charge_pending = buyer_offers.charge_pending_orders(db, order_ids)
    out = []
    for offer in offers:
        listing = listings[offer.listing_id]
        item = listing.inventory_item
        shown, reason, turn, deadline = _shown(offer, now)
        out.append(
            BuyerOfferOut.model_validate(
                {
                    "id": offer.id,
                    "listing_id": listing.id,
                    "listing_title": public_listing_title(listing)
                    or f"Listing {listing.id}",
                    "item_photo_url": (
                        photograph(item).get("thumbnail_url") if item else None
                    ),
                    "status": shown,
                    "ended_reason": reason,
                    "waiting_on": turn,
                    "expires_at": deadline,
                    "sales_order_id": offer.sales_order_id,
                    "order_status": order_status.get(offer.sales_order_id or 0),
                    "pay_by": pay_by.get(offer.sales_order_id or 0),
                    "charge_pending": offer.sales_order_id in charge_pending,
                    "steps": [
                        BuyerOfferStepOut(
                            amount=step.amount,
                            subtotal=step.subtotal,
                            shipping=step.shipping,
                            insurance=step.insurance,
                            tax=step.tax,
                            total=step.total,
                            from_owner=step.from_owner,
                            created_at=step.created_at,
                        )
                        for step in offer.steps
                    ],
                }
            )
        )
    return out


def one_out(db: Session, offer: BuyerOffer) -> BuyerOfferOut:
    """One offer after a write: re-read, so acceptance's own commits show."""
    db.expire(offer)
    return offers_out(db, [offer], utcnow())[0]


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


def refuse_payments_off() -> None:
    """503 before an offer is made, countered or accepted with payments off.

    Acceptance charges the buyer, so a negotiation that could never be paid
    for is not started or carried on, by the buyer or (the console's
    counter) the owner. Declining and withdrawing still work.
    """
    if not settings.payments_on:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payments are not set up",
        )


@router.get("", response_model=list[BuyerOfferOut])
def list_my_offers(db: DbSession, user: Buyer) -> list[BuyerOfferOut]:
    """The buyer's offers: open ones first, then the newest first."""
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    if customer is None:
        return []
    offers = db.scalars(
        select(BuyerOffer)
        .where(BuyerOffer.customer_id == customer.id)
        .options(selectinload(BuyerOffer.steps))
    ).all()
    shown = offers_out(db, offers, utcnow())
    return sorted(shown, key=lambda offer: (offer.status != "open", -offer.id))


@router.post("/quote", response_model=OfferQuoteOut)
def quote_offer(
    body: OfferQuoteIn, db: DbSession, user: Buyer
) -> OfferQuoteOut | JSONResponse:
    """What an offer of `amount` would carry: subtotal, shipping, tax, total."""
    try:
        totals = buyer_offers.quote(db, user, body.listing_id, body.amount)
    except OfferRefused as exc:
        return refusal(db, exc)
    return OfferQuoteOut(
        subtotal=totals.subtotal,
        shipping=totals.shipping,
        insurance=totals.insurance,
        tax=totals.tax,
        total=totals.total,
    )


@router.post("", response_model=BuyerOfferOut, status_code=status.HTTP_201_CREATED)
def make_offer(
    body: BuyerOfferIn, db: DbSession, user: Buyer
) -> BuyerOfferOut | JSONResponse:
    """Offer `amount` on a listing, sending the total the quote showed."""
    refuse_payments_off()
    try:
        offer = buyer_offers.make_offer(
            db, user, body.listing_id, body.amount, body.expected_total, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return one_out(db, offer)


@router.post("/{offer_id}/counter", response_model=BuyerOfferOut)
def counter_offer(
    offer_id: int, body: BuyerCounterIn, db: DbSession, user: Buyer
) -> BuyerOfferOut | JSONResponse:
    """Answer the seller's counter with a new amount, and the total shown."""
    refuse_payments_off()
    try:
        offer = buyer_offers.counter(
            db,
            offer_id,
            body.amount,
            by_owner=False,
            user=user,
            now=utcnow(),
            expected_total=body.expected_total,
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return one_out(db, offer)


@router.post("/{offer_id}/accept", response_model=BuyerOfferOut)
def accept_offer(
    offer_id: int,
    db: DbSession,
    user: Buyer,
    clients: MarketClients,
    background: BackgroundTasks,
) -> BuyerOfferOut | JSONResponse:
    """Accept the seller's counter: the order is placed and the buyer charged.

    The item's other listings drop to quantity 0 with the store's and are
    sent to their marketplaces once the answer has gone
    (`sync.push_for_orders_later`): the buyer never waits on one.
    """
    refuse_payments_off()
    try:
        offer = buyer_offers.accept(
            db, offer_id, by_owner=False, user=user, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    if offer.sales_order_id is not None:
        sync.push_for_orders_later(
            background, db, [offer.sales_order_id], client_for=clients
        )
    return one_out(db, offer)


@router.post("/{offer_id}/decline", response_model=BuyerOfferOut)
def decline_offer(
    offer_id: int, db: DbSession, user: Buyer
) -> BuyerOfferOut | JSONResponse:
    """Decline the seller's counter, ending the offer."""
    try:
        offer = buyer_offers.decline(
            db, offer_id, by_owner=False, user=user, now=utcnow()
        )
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return one_out(db, offer)


@router.post("/{offer_id}/withdraw", response_model=BuyerOfferOut)
def withdraw_offer(
    offer_id: int, db: DbSession, user: Buyer
) -> BuyerOfferOut | JSONResponse:
    """Take back an offer the seller has not answered yet."""
    try:
        offer = buyer_offers.withdraw(db, offer_id, user=user, now=utcnow())
    except OfferRefused as exc:
        return refusal(db, exc)
    db.commit()
    return one_out(db, offer)
