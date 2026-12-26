# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Buyers' offers on store listings: every negotiation rule, in one place.

A buyer offers less than a listing's price; the owner and the buyer then
take turns to accept, decline or counter, each step open for `STEP_HOURS`.
The store's routes and the console's are thin routers over this module, so
the two sides cannot disagree about whose turn it is, which way a counter
may move, or how many steps are left.

Each step stores the whole price the buyer would pay -- amount, shipping,
tax and total -- and the address they were worked out for, so acceptance
charges exactly what the other side saw. Acceptance itself is
`accept_hook`, a module variable: `complete_acceptance`, which places the
order and charges the buyer's default saved method. `mark_accepted` only
marks the offer accepted, for a test of the negotiation alone.

Every transition takes the offer's row lock and judges under it: a step
past its time is ended as expired before anything else is decided, so a
late sweep never lets one be accepted, and of two answers at once the
second sees what the first did. One that may accept takes the listing's
lock before the offer's (`_lock_listing_of`), the order a checkout or an
ending takes them in when it declines the open offers on a listing.

Nothing here commits but the charge and its aftermath: the stock must be
committed before PayPal is asked to charge, and no row lock may be held
across that call, so `complete_acceptance` commits (through it,
`make_offer`, `counter` and `accept` may), as do the sweeps' own
`retry_unconfirmed_charge` and `cancel_unpaid_order`. Everything else
leaves the transaction, the queued mail included, to the caller. A refusal
is an `OfferRefused`, which a router turns into an HTTP answer with the
same status and detail.

A charge's answer is read in one place, `_settle_charge`, for acceptance
and for the payment sweep's second try of a charge PayPal never confirmed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import account_state, offering_writes, paypal
from .clock import to_local
from .config import settings
from .listing_prices import price_in_effect
from .mail import queue_mail, shop_link
from .messaging import public_listing_title
from .models import (
    Address,
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Customer,
    Listing,
    Payment,
    PaymentStatus,
    SalesOrder,
    SalesOrderChangeKind,
    SalesOrderStatus,
    SavedPaymentMethod,
    User,
)
from .models.base import utcnow
from .order_totals import Totals, too_large_to_cover
from .order_writes import (
    Line,
    _change,
    change_status,
    customer_for_user,
    flag_attention,
    money,
    place_order,
    totals_for,
)
from .paypal import PayPalError
from .store_checkout import (
    DECLINED_STATUSES,
    MONEY_TAKEN_STATUSES,
    PAYPAL_ID_PLACEHOLDER,
    capture_status,
    lock_order_and_payment,
    lock_order_and_payments,
    mark_capture_pending,
    note_payment,
    placeholder_paypal_id,
    record_capture,
    status_code_of,
    unconfirmed_charge_attention,
)

_log = logging.getLogger(__name__)

__all__ = [
    "EXPIRED_REASON",
    "MAX_OFFERS_PER_LISTING",
    "MAX_STEPS_PER_SIDE",
    "NO_LONGER_FOR_SALE",
    "OFFER_EXPIRED",
    "PAY_HOURS",
    "REFUSED_ISSUES",
    "RESEND_HOURS",
    "SOLD_TO_ANOTHER",
    "STEP_HOURS",
    "OfferRefused",
    "SavedMethodCharger",
    "accept",
    "accept_hook",
    "accepted_offer_for_order",
    "buyer_offer_for",
    "cancel_unpaid_order",
    "charge_pending_orders",
    "complete_acceptance",
    "counter",
    "decline",
    "end_open_offers_on",
    "expire_if_due",
    "lapsed",
    "lock_offer_of_order",
    "make_offer",
    "mark_accepted",
    "note_denied_capture",
    "pay_by",
    "pay_by_order",
    "quote",
    "retry_unconfirmed_charge",
    "waiting_on_owner",
    "withdraw",
]

#: How long a step stays open for the other side to answer.
STEP_HOURS = 48
#: How long a buyer has to pay an accepted offer whose charge was refused.
PAY_HOURS = 48
#: How long after the charge was first sent the payment sweep may send it
#: again (`retry_unconfirmed_charge`). Well inside the time PayPal keeps a
#: request id, so a replay never becomes a new charge; past it the charge
#: is left, still unconfirmed, for the owner to settle with PayPal.
RESEND_HOURS = 3
#: The most offers one buyer may make on one listing, ended ones included.
MAX_OFFERS_PER_LISTING = 3
#: The most steps either side may put into one offer.
MAX_STEPS_PER_SIDE = 5

_NOT_FOUND = "Not found"
#: Why a listing's open offers end when a sale or an ending takes it off sale.
NO_LONGER_FOR_SALE = "The item is no longer for sale"
_CENT = Decimal("0.01")
#: Why an offer whose step lapsed ended, in words both sides see.
EXPIRED_REASON = f"No answer within {STEP_HOURS} hours"
#: The refusal of an answer to a lapsed step. The call that says it may
#: have just ended the offer as expired, with its mails; that refusal carries
#: `OfferRefused.keep_writes`, and the router commits before answering, so
#: the ending sticks.
OFFER_EXPIRED = "This offer has expired"
_BLOCKED = "Offers to the seller are turned off for this account"


class OfferRefused(Exception):
    """An offer rule said no; `status` and `detail` are for the HTTP answer.

    `missing` is set only for an incomplete account, with what it lacks
    (`account_state.missing_for_purchase`), so the router can answer as
    checkout does (`store_checkout.incomplete_response`).

    `keep_writes` is set only by the refusal that has just written
    something that must stand -- an offer ended as expired, with both
    sides' mail -- so the router commits before answering; every other
    refusal is rolled back.
    """

    def __init__(
        self,
        status: int,
        detail: str,
        *,
        missing: list[str] | None = None,
        keep_writes: bool = False,
    ) -> None:
        """Keep the status, the sentence a person is shown, gaps, and the flag."""
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.missing = missing
        self.keep_writes = keep_writes


def mark_accepted(
    db: Session, offer: BuyerOffer, by: User | None, now: datetime
) -> None:
    """Mark the offer accepted, and nothing more; never commits.

    The first step of `complete_acceptance`, and an `accept_hook` a test
    installs to run the negotiation with no order and no charge behind it.
    `by` is the login that accepted; None is the system, accepting a buyer's
    step at or above the minimum.
    """
    offer.status = BuyerOfferStatus.accepted
    offer.ended_at = now
    db.flush()


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def waiting_on_owner(offer: BuyerOffer) -> bool:
    """Whether the owner must answer next: the last step is the buyer's."""
    return not offer.steps[-1].from_owner


def lapsed(offer: BuyerOffer, now: datetime) -> bool:
    """Whether an open offer's last step has run out by `now`, swept or not.

    What every read shows as expired: the sweep may not have ended it yet,
    but no one can answer it any more (`expire_if_due`). Writes nothing.
    """
    return offer.status is BuyerOfferStatus.open and offer.steps[-1].expires_at <= now


def _customer_of(db: Session, user: User) -> Customer | None:
    """The customer behind a login, or None; never creates one."""
    return db.scalar(select(Customer).where(Customer.user_id == user.id))


def buyer_offer_for(db: Session, user: User, offer_id: int) -> BuyerOffer:
    """The buyer's own offer; 404 for a missing one and for anyone else's."""
    customer = _customer_of(db, user)
    offer = db.get(BuyerOffer, offer_id)
    if offer is None or customer is None or offer.customer_id != customer.id:
        raise OfferRefused(404, _NOT_FOUND)
    return offer


def _offerable_listing(db: Session, listing_id: int) -> Listing:
    """A listing the store takes offers on now, or 404 as messages answer.

    The store's own, fixed price, active (`offering_writes.shop_listing_filters`,
    what the catalog serves), with `accepts_offers`, a single item rather than
    a lot, and a unit left. Anything else is the same 404 as a missing id.
    """
    listing = db.scalar(
        select(Listing).where(
            Listing.id == listing_id,
            *offering_writes.shop_listing_filters(),
            Listing.accepts_offers.is_(True),
            Listing.sales_lot_id.is_(None),
            Listing.quantity_available > 0,
        )
    )
    if listing is None:
        raise OfferRefused(404, _NOT_FOUND)
    return listing


def _ship_to(db: Session, customer: Customer) -> Address:
    """The buyer's US shipping address now, or the incomplete-account 409."""
    address = account_state.us_ship_to(db, customer)
    if address is None:
        raise OfferRefused(
            409, "Complete your account first", missing=["shipping_address"]
        )
    return address


def _totals(db: Session, listing: Listing, amount: Decimal, address: Address) -> Totals:
    """What one unit at `amount` costs the buyer shipped to `address`.

    An amount too large to insure by mail is refused, 409, as checkout does.
    """
    if too_large := too_large_to_cover(amount):
        raise OfferRefused(409, too_large)
    return totals_for(db, [(listing, amount)], address.region)


def _refuse_changed_total(
    db: Session,
    listing: Listing,
    amount: Decimal,
    address: Address,
    expected_total: Decimal,
) -> None:
    """Refuse a step whose total is not the one the buyer was shown. 409."""
    now_total = _totals(db, listing, amount, address).total
    if now_total != expected_total:
        raise OfferRefused(
            409, f"The total has changed to {money(now_total)}; review your offer"
        )


def _refuse_bad_amount(amount: Decimal) -> None:
    """Refuse an amount no step can carry: not above zero, or not whole cents."""
    if amount <= 0:
        raise OfferRefused(422, "An offer must be above 0")
    if amount != amount.quantize(_CENT):
        raise OfferRefused(422, "An offer is in dollars and cents")


def quote(db: Session, user: User, listing_id: int, amount: Decimal) -> Totals:
    """The figures a step at `amount` would carry, for the store to show first.

    Worked out exactly as the step will be, from the buyer's current
    address. The listing must take offers now, or be one the buyer already
    has an open offer on (a counter still runs after offers are turned off).
    """
    _refuse_bad_amount(amount)
    customer = _customer_of(db, user)
    if customer is None:
        raise OfferRefused(
            409,
            "Complete your account first",
            missing=account_state.missing_for_purchase(db, user),
        )
    open_on_it = db.scalar(
        select(BuyerOffer.id).where(
            BuyerOffer.listing_id == listing_id,
            BuyerOffer.customer_id == customer.id,
            BuyerOffer.status == BuyerOfferStatus.open,
        )
    )
    if open_on_it is None:
        listing = _offerable_listing(db, listing_id)
    else:
        listing = db.get_one(Listing, listing_id)
    return _totals(db, listing, amount, _ship_to(db, customer))


# --------------------------------------------------------------------------
# Mail
# --------------------------------------------------------------------------


def _one_line(text: str) -> str:
    """The text with each carriage return and line feed made a space."""
    return text.replace("\r", " ").replace("\n", " ")


def _item_name(listing: Listing) -> str:
    """What a mail calls the item: the catalog's title, on one line."""
    return _one_line(public_listing_title(listing)) or f"Listing {listing.id}"


def _subject(text: str, name: str) -> str:
    """A subject line naming the item, short enough for its column."""
    return f"{text}: {name[:150]}"


def _mail_buyer(
    db: Session, offer: BuyerOffer, subject: str, body: str, *, path: str = "/offers"
) -> None:
    """Queue a notice to the buyer's login email, only when it is verified.

    It ends with a link to the store page at `path`: the Offers page unless
    the notice is about paying, which is done from Orders.
    """
    customer = db.get_one(Customer, offer.customer_id)
    user = db.get(User, customer.user_id) if customer.user_id is not None else None
    if user is not None and user.email_verified:
        queue_mail(db, user.email, subject, f"{body}\n\n{shop_link(path)}\n")


def _mail_owner(db: Session, offer: BuyerOffer, subject: str, body: str) -> None:
    """Queue a notice to `SHOP_OWNER_EMAIL`; none when it is unset."""
    if settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            subject,
            f"{body}\n\n{shop_link('/management/buyer-offers')}\n",
            about_customer_id=offer.customer_id,
        )


def _answer_by(step: BuyerOfferStep) -> str:
    """The time left to answer a step, in words, with its local deadline."""
    deadline = to_local(step.expires_at).strftime("%Y-%m-%d %H:%M %Z").strip()
    return f"Answer within {STEP_HOURS} hours, by {deadline}."


def _mail_step(db: Session, offer: BuyerOffer, step: BuyerOfferStep) -> None:
    """Tell the side that must answer a new step what it says, with a link."""
    listing = db.get_one(Listing, offer.listing_id)
    name = _item_name(listing)
    amount, total = money(step.amount), money(step.total)
    if step.from_owner:
        _mail_buyer(
            db,
            offer,
            _subject("The seller countered your offer", name),
            f"The seller countered your offer on {name} with ${amount}. With "
            f"shipping and tax you would pay ${total}.\n{_answer_by(step)}",
        )
    else:
        customer = db.get_one(Customer, offer.customer_id)
        _mail_owner(
            db,
            offer,
            _subject("An offer to answer", name),
            f"{_one_line(customer.display_name)} offered ${amount} for {name}. "
            f"With shipping and tax they would pay ${total}.\n{_answer_by(step)}",
        )


def _mail_ending(db: Session, offer: BuyerOffer) -> None:
    """Tell both sides that the offer has ended, and why.

    The reason is a sentence a caller may end with a period or not; one is
    added here, never two.
    """
    listing = db.get_one(Listing, offer.listing_id)
    name = _item_name(listing)
    reason = (offer.ended_reason or "").rstrip().rstrip(".")
    body = (
        f"The offer on {name} has ended. {reason}.\n"
        f"Last amount: ${money(offer.steps[-1].amount)}."
    )
    subject = _subject(f"Offer {offer.status.value}", name)
    _mail_buyer(db, offer, subject, body)
    _mail_owner(db, offer, subject, body)


# --------------------------------------------------------------------------
# Locking, expiry and turns
# --------------------------------------------------------------------------


def _lock(db: Session, offer_id: int) -> BuyerOffer:
    """The offer re-read under its row lock, its steps read afresh; 404 if none.

    `populate_existing` so an offer already in the session shows what the
    lock's holder before us committed, not what this session read earlier;
    the steps are expired for the same reason -- a counter adds one.
    """
    offer = db.execute(
        select(BuyerOffer)
        .where(BuyerOffer.id == offer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if offer is None:
        raise OfferRefused(404, _NOT_FOUND)
    db.expire(offer, ["steps"])
    return offer


def _end(
    offer: BuyerOffer, status: BuyerOfferStatus, reason: str, at: datetime
) -> None:
    """Close the offer with a final status and the words both sides see."""
    offer.status = status
    offer.ended_at = at
    offer.ended_reason = reason


def expire_if_due(db: Session, offer: BuyerOffer, *, now: datetime) -> bool:
    """End an open offer whose last step has lapsed by `now`; True if it did.

    Takes the offer's row lock itself (a no-op for a caller already holding
    it), so the sweep can call it on an offer it merely read. A step expires
    at its `expires_at`: at that instant it can no longer be answered. Both
    sides are mailed.
    """
    locked = _lock(db, offer.id)
    if locked.status is not BuyerOfferStatus.open:
        return False
    last = locked.steps[-1]
    if last.expires_at > now:
        return False
    _end(locked, BuyerOfferStatus.expired, EXPIRED_REASON, last.expires_at)
    db.flush()
    _mail_ending(db, locked)
    return True


def _refuse_expired(db: Session, offer: BuyerOffer, now: datetime) -> None:
    """Refuse an offer that has run out, ending it first if it is due. 409.

    The refusal that has just ended it carries `keep_writes`, so the router
    commits the ending and its mail; one already expired wrote nothing.
    """
    if expire_if_due(db, offer, now=now):
        raise OfferRefused(409, OFFER_EXPIRED, keep_writes=True)
    if offer.status is BuyerOfferStatus.expired:
        raise OfferRefused(409, OFFER_EXPIRED)


def _open_for_answer(
    db: Session, offer_id: int, *, by_owner: bool, user: User, now: datetime
) -> BuyerOffer:
    """Lock the offer, expire it if due, and refuse it unless it is `by_owner`'s turn.

    A buyer may only touch their own offer (404 otherwise, as for a missing
    one). Then, in this order: lapsed (409 expired, ending it), already ended
    (409), or waiting on the other side (409).
    """
    offer = _lock(db, offer_id)
    if not by_owner:
        customer = _customer_of(db, user)
        if customer is None or offer.customer_id != customer.id:
            raise OfferRefused(404, _NOT_FOUND)
    _refuse_expired(db, offer, now)
    if offer.status is not BuyerOfferStatus.open:
        raise OfferRefused(409, "This offer has already ended")
    if waiting_on_owner(offer) is not by_owner:
        raise OfferRefused(409, "This offer is waiting for the other side")
    return offer


def _lock_listing_of(db: Session, offer_id: int) -> None:
    """Lock the offer's listing, before the offer: the house lock order.

    For a transition that may accept. Acceptance takes the listing's stock,
    and a checkout or an ending holds the listing and then declines the open
    offers on it; were acceptance to hold the offer and then wait on the
    listing, the two would deadlock. So the listing (and what it reaches:
    `offering_writes.lock_for_sale`, lot, items, listing) is taken first,
    from the offer's `listing_id` read without a lock -- it never changes --
    and the offer is locked and judged after. A missing offer is 404.
    """
    listing_id = db.scalar(
        select(BuyerOffer.listing_id).where(BuyerOffer.id == offer_id)
    )
    if listing_id is None:
        raise OfferRefused(404, _NOT_FOUND)
    offering_writes.lock_for_sale(db, listing_ids=[listing_id])


def _refuse_blocked_buyer(db: Session, offer: BuyerOffer) -> None:
    """Refuse a blocked buyer's counter or acceptance. 403.

    Blocking stops offers: a blocked buyer may still withdraw or decline,
    which only ends one, but cannot keep one going or buy by it. The
    customer row is read afresh, so a block made meanwhile counts.
    """
    customer = db.get_one(Customer, offer.customer_id, populate_existing=True)
    if customer.blocked_at is not None:
        raise OfferRefused(403, _BLOCKED)


def _last_amount(offer: BuyerOffer, *, from_owner: bool) -> Decimal | None:
    """The latest amount one side has put forward, or None if it has none yet."""
    for step in reversed(offer.steps):
        if step.from_owner is from_owner:
            return step.amount
    return None


def _refuse_wrong_direction(
    offer: BuyerOffer, amount: Decimal, *, by_owner: bool
) -> None:
    """Refuse a counter that does not move toward the other side. 422.

    The owner's must be below their own last counter and above the buyer's
    last step; the buyer's above their own last step and below the owner's
    last counter. The refusal names both amounts.
    """
    own = _last_amount(offer, from_owner=by_owner)
    other = _last_amount(offer, from_owner=not by_owner)
    if by_owner:
        if other is not None and amount <= other:
            raise OfferRefused(
                422,
                f"A counter of {money(amount)} must be above the buyer's "
                f"offer of {money(other)}",
            )
        if own is not None and amount >= own:
            raise OfferRefused(
                422,
                f"A counter of {money(amount)} must be below your last "
                f"counter of {money(own)}",
            )
        return
    if own is not None and amount <= own:
        raise OfferRefused(
            422,
            f"An offer of {money(amount)} must be above your last offer "
            f"of {money(own)}",
        )
    if other is not None and amount >= other:
        raise OfferRefused(
            422,
            f"An offer of {money(amount)} must be below the seller's counter "
            f"of {money(other)}",
        )


def _add_step(
    db: Session,
    offer: BuyerOffer,
    listing: Listing,
    amount: Decimal,
    address: Address,
    *,
    from_owner: bool,
    user: User,
    now: datetime,
) -> BuyerOfferStep:
    """Write one step with its figures for `address`, open for `STEP_HOURS`."""
    figures = _totals(db, listing, amount, address)
    step = BuyerOfferStep(
        from_owner=from_owner,
        amount=amount,
        subtotal=figures.subtotal,
        shipping=figures.shipping,
        insurance=figures.insurance,
        tax=figures.tax,
        total=figures.total,
        shipping_address_id=address.id,
        created_at=now,
        expires_at=now + timedelta(hours=STEP_HOURS),
        made_by_id=user.id,
    )
    offer.steps.append(step)
    db.flush()
    return step


def _accepted_at_once(listing: Listing, amount: Decimal) -> bool:
    """Whether a buyer's step meets the listing's minimum, which accepts it."""
    return listing.minimum_offer is not None and amount >= listing.minimum_offer


# --------------------------------------------------------------------------
# Transitions
# --------------------------------------------------------------------------


def make_offer(
    db: Session,
    user: User,
    listing_id: int,
    amount: Decimal,
    expected_total: Decimal,
    *,
    now: datetime,
) -> BuyerOffer:
    """Open a buyer's offer of `amount` on a listing; may commit, through acceptance.

    Refused, in this order: an incomplete account (409 with `missing`), a
    blocked buyer (403), no default saved method (409), a listing that does
    not take offers (404), an amount not below today's price (422), an open
    offer already (409), `MAX_OFFERS_PER_LISTING` made (409), and a total
    other than the one the buyer was shown (409). A step at or above the
    listing's minimum is accepted at once, by the system (`accept_hook`).
    Otherwise the owner is mailed.
    """
    missing = account_state.missing_for_purchase(db, user)
    if missing:
        raise OfferRefused(409, "Complete your account first", missing=missing)
    customer = customer_for_user(db, user)
    if customer.blocked_at is not None:
        raise OfferRefused(403, _BLOCKED)
    has_default = db.scalar(
        select(SavedPaymentMethod.id).where(
            SavedPaymentMethod.customer_id == customer.id,
            SavedPaymentMethod.is_default.is_(True),
        )
    )
    if has_default is None:
        raise OfferRefused(409, "Choose a default payment method on your Account page")
    listing = _offerable_listing(db, listing_id)
    _refuse_bad_amount(amount)
    if amount >= price_in_effect(listing, to_local(now).date()):
        raise OfferRefused(422, "Offer less than the price, or buy it now")
    mine = (
        BuyerOffer.listing_id == listing.id,
        BuyerOffer.customer_id == customer.id,
    )
    if db.scalar(
        select(BuyerOffer.id).where(*mine, BuyerOffer.status == BuyerOfferStatus.open)
    ):
        raise OfferRefused(409, "You already have an open offer on this item")
    made = db.scalar(select(func.count()).select_from(BuyerOffer).where(*mine)) or 0
    if made >= MAX_OFFERS_PER_LISTING:
        raise OfferRefused(
            409, f"You have made {MAX_OFFERS_PER_LISTING} offers on this item"
        )
    address = _ship_to(db, customer)
    _refuse_changed_total(db, listing, amount, address, expected_total)
    offer = BuyerOffer(listing_id=listing.id, customer_id=customer.id, created_at=now)
    try:
        # Two offers at once both pass the look above; `uq_buyer_offer_open`
        # stops the second, inside a savepoint so the caller's session lives.
        with db.begin_nested():
            db.add(offer)
            db.flush()
    except IntegrityError as exc:
        if "uq_buyer_offer_open" not in str(exc.orig):
            raise
        raise OfferRefused(409, "You already have an open offer on this item") from None
    step = _add_step(
        db, offer, listing, amount, address, from_owner=False, user=user, now=now
    )
    if _accepted_at_once(listing, amount):
        accept_hook(db, offer, None, now)
    else:
        _mail_step(db, offer, step)
    return offer


def counter(
    db: Session,
    offer_id: int,
    amount: Decimal,
    *,
    by_owner: bool,
    user: User,
    now: datetime,
    expected_total: Decimal | None = None,
) -> BuyerOffer:
    """Answer the other side's step with a new amount; may commit, through acceptance.

    Judged under the row lock: turn, then direction (422), then
    `MAX_STEPS_PER_SIDE` (409). The figures are worked out for the buyer's
    address now; a buyer sends the total they were shown
    (`expected_total`), and any other total is refused (409) as for a new
    offer. A buyer's counter at or above the minimum is accepted at once;
    any other counter mails the side that must answer it.
    """
    if not by_owner:
        # A buyer's counter may be accepted at once: the listing first.
        _lock_listing_of(db, offer_id)
    offer = _open_for_answer(db, offer_id, by_owner=by_owner, user=user, now=now)
    if not by_owner:
        _refuse_blocked_buyer(db, offer)
    _refuse_bad_amount(amount)
    _refuse_wrong_direction(offer, amount, by_owner=by_owner)
    if sum(step.from_owner is by_owner for step in offer.steps) >= MAX_STEPS_PER_SIDE:
        raise OfferRefused(409, "No more counters on this offer")
    listing = db.get_one(Listing, offer.listing_id)
    customer = db.get_one(Customer, offer.customer_id)
    if by_owner and account_state.us_ship_to(db, customer) is None:
        # The owner cannot fix the buyer's account; say whose it is.
        raise OfferRefused(409, "The buyer has no US shipping address now")
    address = _ship_to(db, customer)
    if expected_total is not None:
        _refuse_changed_total(db, listing, amount, address, expected_total)
    step = _add_step(
        db, offer, listing, amount, address, from_owner=by_owner, user=user, now=now
    )
    if not by_owner and _accepted_at_once(listing, amount):
        accept_hook(db, offer, None, now)
    else:
        _mail_step(db, offer, step)
    return offer


def accept(
    db: Session, offer_id: int, *, by_owner: bool, user: User, now: datetime
) -> BuyerOffer:
    """Accept the other side's last step; may commit, through acceptance.

    The listing is locked before the offer (`_lock_listing_of`); every rule
    is then judged under the offer's row lock, and `accept_hook` places the
    order and charges the buyer (`complete_acceptance`).
    """
    _lock_listing_of(db, offer_id)
    offer = _open_for_answer(db, offer_id, by_owner=by_owner, user=user, now=now)
    if not by_owner:
        _refuse_blocked_buyer(db, offer)
    accept_hook(db, offer, user, now)
    return offer


def decline(
    db: Session, offer_id: int, *, by_owner: bool, user: User, now: datetime
) -> BuyerOffer:
    """Decline the other side's last step, ending the offer; mails both."""
    offer = _open_for_answer(db, offer_id, by_owner=by_owner, user=user, now=now)
    reason = (
        "The seller declined the offer"
        if by_owner
        else "The buyer declined the seller's counter"
    )
    _end(offer, BuyerOfferStatus.declined, reason, now)
    db.flush()
    _mail_ending(db, offer)
    return offer


def withdraw(db: Session, offer_id: int, *, user: User, now: datetime) -> BuyerOffer:
    """The buyer takes back their own unanswered step, ending the offer; mails both.

    Only while the owner has yet to answer: once the owner has countered,
    the buyer declines instead (409).
    """
    offer = _lock(db, offer_id)
    customer = _customer_of(db, user)
    if customer is None or offer.customer_id != customer.id:
        raise OfferRefused(404, _NOT_FOUND)
    _refuse_expired(db, offer, now)
    if offer.status is not BuyerOfferStatus.open:
        raise OfferRefused(409, "This offer has already ended")
    if not waiting_on_owner(offer):
        raise OfferRefused(
            409, "The seller has answered: accept, decline or counter instead"
        )
    _end(offer, BuyerOfferStatus.withdrawn, "The buyer withdrew the offer", now)
    db.flush()
    _mail_ending(db, offer)
    return offer


def end_open_offers_on(
    db: Session,
    listing_id: int,
    reason: str,
    *,
    now: datetime,
    except_offer_id: int | None = None,
) -> int:
    """Decline every open offer on a listing, mailing both sides; how many.

    For a listing that can no longer be sold by offer -- ended, sold out, or
    sold to the buyer of `except_offer_id`, which is left alone. The rows are
    locked in id order, as every transition locks them, and re-judged under
    the lock, so one answered meanwhile is not ended twice.
    """
    ids = db.scalars(
        select(BuyerOffer.id)
        .where(
            BuyerOffer.listing_id == listing_id,
            BuyerOffer.status == BuyerOfferStatus.open,
        )
        .order_by(BuyerOffer.id)
    ).all()
    ended = 0
    for offer_id in ids:
        if offer_id == except_offer_id:
            continue
        offer = _lock(db, offer_id)
        if offer.status is not BuyerOfferStatus.open:
            continue
        _end(offer, BuyerOfferStatus.declined, reason, now)
        db.flush()
        _mail_ending(db, offer)
        ended += 1
    return ended


# --------------------------------------------------------------------------
# Acceptance: the order and the charge
# --------------------------------------------------------------------------

#: Why the other open offers end when an accepted one takes the last unit.
SOLD_TO_ANOTHER = "The item sold to another buyer"


def _accepted_by(by: User | None, buyer: User) -> str:
    """Who accepted, for the order's history: the owner or the minimum.

    Nothing when the buyer accepted the owner's counter: the order is placed
    by them already.
    """
    if by is None:
        return ", accepted at the minimum offer"
    if by.id == buyer.id:
        return ""
    return f", accepted by {_one_line(by.full_name) or by.email}"


def _place_accepted_order(
    db: Session,
    offer: BuyerOffer,
    customer: Customer,
    buyer: User,
    by: User | None,
) -> SalesOrder:
    """Take the unit at the step's price and give the order the step's figures.

    Placed as the buyer's own order (`placed_by` the buyer) shipping to the
    step's address; whatever shipping or tax settings say now, the order
    carries the step's subtotal, shipping, tax and total, which are what the
    buyer agreed to. A listing `place_order` refuses (paused, ended, sold
    out) is an `OfferRefused` with its status and words, the session rolled
    back by `place_order`.
    """
    step = offer.steps[-1]
    address = db.get_one(Address, step.shipping_address_id)
    try:
        order = place_order(
            db,
            customer,
            [Line(offer.listing_id, 1, unit_price=step.amount)],
            buyer,
            ship_to=address,
            end_buyer_offers=False,
        )
    except HTTPException as refused:
        raise OfferRefused(refused.status_code, str(refused.detail)) from None
    order.subtotal_amount = step.subtotal
    order.shipping_amount = step.shipping
    order.insurance_amount = step.insurance
    order.tax_amount = step.tax
    order.total_amount = step.total
    db.add(
        _change(
            order.id,
            by,
            SalesOrderChangeKind.offer,
            after=f"Placed from offer {offer.id} at {money(step.amount)}"
            f"{_accepted_by(by, buyer)}",
        )
    )
    offer.sales_order_id = order.id
    db.flush()
    return order


def _mail_paid(db: Session, offer: BuyerOffer, order: SalesOrder, hint: str) -> None:
    """Tell both sides the offer was accepted and the buyer charged."""
    name = _item_name(db.get_one(Listing, offer.listing_id))
    subject = _subject("Offer accepted and paid", name)
    body = (
        f"The offer on {name} was accepted at ${money(offer.steps[-1].amount)}. "
        f"${money(order.total_amount)} was charged to {hint} for order "
        f"#{order.id}."
    )
    _mail_buyer(db, offer, subject, body, path="/orders")
    _mail_owner(db, offer, subject, body)


def _mail_refused(
    db: Session, offer: BuyerOffer, order_id: int, why: str, *, owner: bool = True
) -> None:
    """Tell the buyer to fix the method and pay from Orders; tell the owner.

    `owner` False for a refusal the owner has already been told of in other
    words (PayPal's denial of a capture it held, `paypal_events`).
    """
    name = _item_name(db.get_one(Listing, offer.listing_id))
    step = offer.steps[-1]
    amount, total = money(step.amount), money(step.total)
    _mail_buyer(
        db,
        offer,
        _subject("Offer accepted: payment needed", name),
        f"Your offer of ${amount} on {name} was accepted, but the charge of "
        f"${total} was refused: {why}.\nFix or change your payment method on "
        f"your Account page, then pay order #{order_id} from your Orders page "
        f"within {PAY_HOURS} hours, or the order is canceled.",
        path="/orders",
    )
    if not owner:
        return
    _mail_owner(
        db,
        offer,
        _subject("Offer accepted, not paid", name),
        f"The offer on {name} was accepted at ${amount}, but the charge of "
        f"${total} was refused: {why}. Order #{order_id} is pending; the buyer "
        f"has {PAY_HOURS} hours to pay it.",
    )


def _mail_unconfirmed(db: Session, offer: BuyerOffer, order_id: int) -> None:
    """Tell both sides the offer was accepted and its charge awaits PayPal."""
    name = _item_name(db.get_one(Listing, offer.listing_id))
    amount = money(offer.steps[-1].amount)
    _mail_buyer(
        db,
        offer,
        _subject("Offer accepted", name),
        f"Your offer of ${amount} on {name} was accepted. PayPal has not yet "
        f"confirmed the charge for order #{order_id}; you will hear when it does.",
        path="/orders",
    )
    _mail_owner(
        db,
        offer,
        _subject("Offer accepted, charge not confirmed", name),
        f"The offer on {name} was accepted at ${amount}. PayPal did not confirm "
        f"the charge for order #{order_id}: check PayPal.",
    )


def _charge_taken(
    db: Session,
    offer_id: int,
    order_id: int,
    payment_id: int,
    paypal_order: dict[str, Any],
    by: User | None,
    hint: str,
) -> None:
    """Record the money PayPal took: the order paid, both sides mailed. Commits.

    PayPal's order id is put on the payment and committed first. Then
    `store_checkout.record_capture` writes the capture and moves the order to
    paid, committing the offer's mail with it. Each side gets that one mail
    (`_mail_paid`), which says which offer was paid; checkout's receipt and
    owner notice are left out (`mail=False`). An order canceled meanwhile
    is recorded there for a refund and refused, 409.
    """
    named = paypal_order.get("id")
    if isinstance(named, str) and named:
        # Committed on its own first: if the order was canceled meanwhile,
        # `record_capture` rolls its own work back and records the late
        # capture, and the payment must still be findable by PayPal's id.
        _order, payment = lock_order_and_payment(db, order_id, payment_id)
        payment.paypal_order_id = named
        db.commit()
    offer = _lock(db, offer_id)
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    _mail_paid(db, offer, order, hint)
    try:
        record_capture(db, order, payment, paypal_order, by, mail=False)
    except HTTPException as refused:
        raise OfferRefused(refused.status_code, str(refused.detail)) from None
    db.commit()


def _charge_refused(
    db: Session,
    offer_id: int,
    order_id: int,
    payment_id: int | None,
    by: User | None,
    why: str,
    paypal_order_id: str | None = None,
    reason: str | None = None,
) -> None:
    """Record a refused charge; the order stays pending, stock held. Commits.

    The payment (when one was tried) is `denied` and `charge_attempts`
    counts it, so the next try carries a new request id. The order's history
    says `Charge refused: {why}`, with PayPal's `reason` in parentheses when
    there is one (one of `REFUSED_ISSUES`, or a capture's `DECLINED`), so
    the owner sees how PayPal refused. The buyer is
    told to fix the method and pay from Orders within `PAY_HOURS`, and the
    owner is told; neither mail carries PayPal's code.

    A refusal that comes once the time to pay has passed (`pay_by`; the
    payment sweep's replay, at the latest `RESEND_HOURS` after acceptance)
    offers no time to pay: the refusal is committed and the order canceled
    at once (`cancel_unpaid_order`), both sides mailed the cancellation
    with the refusal in it, instead.
    """
    offer = _lock(db, offer_id)
    if payment_id is not None:
        _order, payment = lock_order_and_payment(db, order_id, payment_id)
        if payment.status is PaymentStatus.created:
            payment.status = PaymentStatus.denied
            if paypal_order_id:
                payment.paypal_order_id = paypal_order_id
        offer.charge_attempts += 1
    detail = f" ({reason})" if reason else ""
    note_payment(db, order_id, by, f"Charge refused: {why}{detail}")
    now = utcnow()
    due = pay_by(offer)
    if due is not None and now >= due:
        db.commit()
        cancel_unpaid_order(db, offer_id, now=now, refused=why)
        return
    _mail_refused(db, offer, order_id, why)
    db.commit()


def _charge_unconfirmed(
    db: Session,
    offer_id: int,
    order_id: int,
    payment_id: int,
    by: User | None,
    paypal_order_id: str | None = None,
) -> None:
    """Flag a charge PayPal never answered for certain. Commits.

    The payment stays `created`, so the payment sweep asks PayPal what
    became of it, as for a checkout; the order is flagged for the owner.
    """
    offer = _lock(db, offer_id)
    order, payment = lock_order_and_payment(db, order_id, payment_id)
    if paypal_order_id:
        payment.paypal_order_id = paypal_order_id
    flag_attention(db, order, unconfirmed_charge_attention(offer_id), by)
    _mail_unconfirmed(db, offer, order_id)
    db.commit()


def complete_acceptance(
    db: Session, offer: BuyerOffer, by: User | None, now: datetime
) -> None:
    """Accept the offer: place the order and charge the buyer's default method.

    The default `accept_hook`, reached under the offer's row lock once every
    rule has agreed; `by` is the login that accepted, None the minimum.
    **Commits**, unlike the rest of this module: the stock is committed
    before PayPal is asked, and no row lock is held across that call, as
    checkout's capture does (`routers.payments`).

    1. Payments off: `OfferRefused` 503 before anything is written.
    2. The offer is accepted and the order placed at the step's price and
       figures, to the step's address (`_place_accepted_order`). The listing
       left with no stock declines every other open offer on it
       (`SOLD_TO_ANOTHER`).
    3. A `created` payment is written and all of it committed; then the
       default saved method is charged, request id
       `offer-charge-{offer id}-{charge_attempts}`, so a retry replays.
    4. Charged: recorded by `store_checkout.record_capture` (order paid, its
       mails) and both sides told. Refused -- a PayPal refusal, a declined
       capture, or no default method left -- the order stays pending with
       its stock (`_charge_refused`). PayPal unreachable or its answer
       unclear: the order is flagged (`_charge_unconfirmed`). A capture
       PayPal holds as PENDING is noted as checkout notes one, and both
       sides told it awaits PayPal (`_hold_pending`).
    """
    if not settings.payments_on:
        raise OfferRefused(503, "Payments are not set up")
    customer = db.get_one(Customer, offer.customer_id)
    if customer.user_id is None:
        raise OfferRefused(404, _NOT_FOUND)
    buyer = db.get_one(User, customer.user_id)
    mark_accepted(db, offer, by, now)
    order = _place_accepted_order(db, offer, customer, buyer, by)
    if db.get_one(Listing, offer.listing_id).quantity_available == 0:
        end_open_offers_on(
            db, offer.listing_id, SOLD_TO_ANOTHER, now=now, except_offer_id=offer.id
        )
    offer_id, order_id = offer.id, order.id
    method = db.scalar(
        select(SavedPaymentMethod).where(
            SavedPaymentMethod.customer_id == customer.id,
            SavedPaymentMethod.is_default.is_(True),
        )
    )
    if method is None:
        db.flush()
        _charge_refused(db, offer_id, order_id, None, by, "no default payment method")
        return
    step = offer.steps[-1]
    payment = Payment(
        sales_order_id=order_id,
        paypal_order_id=placeholder_paypal_id(),
        amount=step.total,
        status=PaymentStatus.created,
        # Exactly what was charged, so a charge PayPal never confirmed is
        # sent again with it (`retry_unconfirmed_charge`) whatever the buyer
        # does to their saved methods meanwhile. The token also marks the
        # payment as the shop's charge, which the buyer cannot abandon.
        # `record_capture` overwrites the kind and hint from PayPal's answer.
        paypal_token_id=method.paypal_token_id,
        method=method.kind,
        display_hint=method.display_hint[:64] or None,
    )
    db.add(payment)
    db.flush()
    charge = _Charge(
        offer_id=offer_id,
        order_id=order_id,
        payment_id=payment.id,
        request_id=f"offer-charge-{offer_id}-{offer.charge_attempts}",
        totals=Totals(step.subtotal, step.shipping, step.tax, step.total),
        kind=method.kind.value,
        vault_id=method.paypal_token_id,
        hint=method.display_hint or method.kind.value,
    )
    db.commit()
    answer = _send_charge(paypal.client(), charge)

    def unconfirmed(paypal_order_id: str | None) -> None:
        """Flag the order and tell both sides the charge awaits PayPal."""
        _charge_unconfirmed(
            db, offer_id, order_id, charge.payment_id, by, paypal_order_id
        )

    _settle_charge(db, charge, answer, by, on_unclear=unconfirmed)


class SavedMethodCharger(Protocol):
    """The PayPal call that charges a saved method; `paypal.PayPalClient` has it."""

    def charge_saved_method(
        self,
        *,
        request_id: str,
        total: Totals,
        reference: str,
        kind: str,
        vault_id: str,
    ) -> dict[str, Any]:
        """Charge a saved method by its vault id, with no buyer present."""
        ...


@dataclass(frozen=True)
class _Charge:
    """One charge of an accepted offer: ids, and exactly what PayPal is sent.

    The request id is `offer-charge-{offer id}-{charge_attempts}`: only a
    refused charge counts an attempt, so a charge sent again after an
    unclear answer replays the first at PayPal rather than charging twice.
    """

    offer_id: int
    order_id: int
    payment_id: int
    request_id: str
    totals: Totals
    kind: str
    vault_id: str
    #: What the mails and history call the method.
    hint: str


def _send_charge(
    client: SavedMethodCharger, charge: _Charge
) -> dict[str, Any] | PayPalError:
    """Ask PayPal to charge; its answer, or the error it raised."""
    try:
        return client.charge_saved_method(
            request_id=charge.request_id,
            total=charge.totals,
            reference=f"ccweb-{charge.order_id}",
            kind=charge.kind,
            vault_id=charge.vault_id,
        )
    except PayPalError as error:
        return error


#: The issues with which PayPal refuses the buyer's method itself: the only
#: errors read as a refused charge. A declined or refused card or account,
#: an expired card, one PayPal will not charge without the buyer present
#: (`PAYER_ACTION_REQUIRED`: 3-D Secure, say), or a denied payment. Every
#: other error -- a 401 or 403 (the shop's own PayPal setup), 408, 409, 429,
#: a 5xx, no answer, an already-captured order, an issue not listed here --
#: proves nothing about the buyer's money and is unclear: the charge may
#: still have been made, so it is never written off as refused.
REFUSED_ISSUES = frozenset(
    {
        "INSTRUMENT_DECLINED",
        "TRANSACTION_REFUSED",
        "PAYER_ACTION_REQUIRED",
        "PAYER_CANNOT_PAY",
        "PAYMENT_DENIED",
        "CARD_EXPIRED",
    }
)


def _settle_charge(
    db: Session,
    charge: _Charge,
    answer: dict[str, Any] | PayPalError,
    by: User | None,
    *,
    on_unclear: Callable[[str | None], None],
) -> str:
    """Write down what PayPal answered a charge; which outcome it was. Commits.

    One reading for acceptance and for the payment sweep's second try
    (`retry_unconfirmed_charge`), so the two cannot disagree:

    - money taken: `taken` (`_charge_taken`; an order canceled meanwhile is
      recorded for a refund and refused, `OfferRefused` 409);
    - refused -- an error naming one of `REFUSED_ISSUES`, or a capture
      PayPal declined: `refused` (`_charge_refused`);
    - a capture PayPal holds as PENDING: `pending` (`_hold_pending`);
    - anything else -- any other error, an answer with no capture:
      `unclear`, and `on_unclear` is called with PayPal's order id when it
      named one.
    """
    ids = (charge.offer_id, charge.order_id, charge.payment_id)
    if isinstance(answer, PayPalError):
        if answer.issue not in REFUSED_ISSUES:
            on_unclear(None)
            return "unclear"
        _charge_refused(db, *ids, by, charge.hint, reason=answer.issue)
        return "refused"
    named = answer.get("id")
    paypal_order_id = named if isinstance(named, str) and named else None
    outcome = capture_status(answer)
    if outcome in MONEY_TAKEN_STATUSES:
        _charge_taken(db, *ids, answer, by, charge.hint)
        return "taken"
    if outcome in DECLINED_STATUSES:
        _charge_refused(db, *ids, by, charge.hint, paypal_order_id, reason=outcome)
        return "refused"
    if outcome == "PENDING" and paypal_order_id is not None:
        _hold_pending(db, *ids, paypal_order_id, by)
        return "pending"
    on_unclear(paypal_order_id)
    return "unclear"


def _note_paypal_id(
    db: Session, order_id: int, payment_id: int, paypal_order_id: str | None
) -> None:
    """Keep the id PayPal named for a still-unclear charge, quietly. Commits.

    So the next pass reads that PayPal order rather than charging again. No
    mail and no flag: acceptance flagged the order already.
    """
    if paypal_order_id is None:
        return
    _order, payment = lock_order_and_payment(db, order_id, payment_id)
    if payment.status is PaymentStatus.created and payment.paypal_order_id.startswith(
        PAYPAL_ID_PLACEHOLDER
    ):
        payment.paypal_order_id = paypal_order_id
    db.commit()


#: The payments `retry_unconfirmed_charge` has stopped sending and said so
#: in the log, so a sweep every minute says it once for each.
_resend_stopped: set[int] = set()


def retry_unconfirmed_charge(
    db: Session,
    offer_id: int,
    order_id: int,
    payment_id: int,
    client: SavedMethodCharger,
    *,
    now: datetime,
) -> str | None:
    """Send again a charge acceptance could not confirm; the outcome. Commits.

    For the payment sweep: a payment still `created` under PayPal's
    placeholder id, on the order an accepted offer placed. The charge PayPal
    may or may not have made has no PayPal order to look up, and a 404 would
    prove nothing, so it is sent again under the same request id with the
    same figures and the very vault token (`Payment.paypal_token_id`), and
    PayPal's answer --
    the first charge's, replayed, when it made one -- is read as acceptance
    reads it (`_settle_charge`). Still unclear: nothing changes but PayPal's
    order id, when it named one (`_note_paypal_id`).

    None, with nothing sent, when the payment or offer moved on meanwhile or
    the payment carries no token or kind (left for the owner, whose
    attention acceptance set). `stopped`, with nothing sent and nothing
    changed, once the payment is `RESEND_HOURS` old: a replay that late
    might outlive PayPal's memory of the request id and charge again, so
    the charge is the owner's to settle, as acceptance's "not confirmed:
    check PayPal" says. That is logged once per payment, not every pass.

    No row is locked, before PayPal is asked or after: what is read here
    only builds the request, and two passes that both send it send the same
    request id, which PayPal answers once; each outcome helper then takes
    its own locks and judges the rows afresh (`_settle_charge`).
    Otherwise `taken`, `refused`, `pending` or `unclear`; `taken` may raise
    `OfferRefused` 409 for an order canceled meanwhile, its capture recorded.
    """
    offer = db.get_one(BuyerOffer, offer_id, populate_existing=True)
    payment = db.get_one(Payment, payment_id, populate_existing=True)
    if (
        offer.status is not BuyerOfferStatus.accepted
        or offer.sales_order_id != order_id
        or payment.sales_order_id != order_id
        or payment.status is not PaymentStatus.created
        or not payment.paypal_order_id.startswith(PAYPAL_ID_PLACEHOLDER)
    ):
        db.rollback()
        return None
    if now - payment.created_at >= timedelta(hours=RESEND_HOURS):
        db.rollback()
        if payment_id not in _resend_stopped:
            _resend_stopped.add(payment_id)
            _log.warning(
                "offer %s: charge for order %s not confirmed in %s hours; "
                "no longer sent, left for the owner to settle with PayPal",
                offer_id,
                order_id,
                RESEND_HOURS,
            )
        return "stopped"
    token, kind = payment.paypal_token_id, payment.method
    if token is None or kind is None:
        db.rollback()
        _log.warning(
            "offer %s: its charge names no saved method; order %s left for the owner",
            offer_id,
            order_id,
        )
        return None
    db.expire(offer, ["steps"])
    step = offer.steps[-1]
    charge = _Charge(
        offer_id=offer_id,
        order_id=order_id,
        payment_id=payment_id,
        request_id=f"offer-charge-{offer_id}-{offer.charge_attempts}",
        totals=Totals(step.subtotal, step.shipping, step.tax, step.total),
        kind=kind.value,
        vault_id=token,
        hint=payment.display_hint or kind.value,
    )
    # Nothing held while PayPal is asked (see the docstring on locks).
    db.rollback()
    answer = _send_charge(client, charge)

    def still_unclear(paypal_order_id: str | None) -> None:
        """Leave it for the next pass, keeping any id PayPal named."""
        _note_paypal_id(db, order_id, payment_id, paypal_order_id)

    return _settle_charge(db, charge, answer, None, on_unclear=still_unclear)


# --------------------------------------------------------------------------
# Paying later, and the order left unpaid
# --------------------------------------------------------------------------


def accepted_offer_for_order(db: Session, order_id: int) -> BuyerOffer | None:
    """The accepted offer that placed this order, or None."""
    return db.scalar(
        select(BuyerOffer).where(
            BuyerOffer.sales_order_id == order_id,
            BuyerOffer.status == BuyerOfferStatus.accepted,
        )
    )


def lock_offer_of_order(db: Session, order_id: int) -> BuyerOffer | None:
    """The accepted offer that placed this order, under its row lock; or None.

    For a writer about to lock the order: the offer first, as every path
    here takes them.
    """
    offer = accepted_offer_for_order(db, order_id)
    return None if offer is None else _lock(db, offer.id)


def note_denied_capture(
    db: Session, offer: BuyerOffer, order_id: int, payment: Payment
) -> None:
    """A capture PayPal held, then denied, on an offer's order: a refused charge.

    For `paypal_events`, which holds the offer's lock (`lock_offer_of_order`),
    then the order's and the payment's, has marked the payment `denied` and
    told the owner; never commits. As for a charge refused at acceptance
    (`_charge_refused`): the shop's charge (the payment with a vault token)
    counts an attempt, and the buyer is told to fix the method and pay from
    Orders within `PAY_HOURS`. Once the time to pay has passed the buyer is
    not told to pay: the offer sweep cancels the order, mailing both sides.
    """
    if payment.paypal_token_id is not None:
        offer.charge_attempts += 1
    due = pay_by(offer)
    if due is not None and utcnow() >= due:
        return
    hint = payment.display_hint or (
        payment.method.value if payment.method is not None else "your payment method"
    )
    _mail_refused(db, offer, order_id, hint, owner=False)


def pay_by(offer: BuyerOffer) -> datetime | None:
    """When the buyer must have paid an accepted offer's order by."""
    if offer.ended_at is None:
        return None
    return offer.ended_at + timedelta(hours=PAY_HOURS)


def pay_by_order(db: Session, order_ids: Sequence[int]) -> dict[int, datetime]:
    """When each of these orders must be paid by, if the buyer may pay it now.

    An order an accepted offer placed, still `pending`, with no payment
    `created`: not the shop's charge of the saved method awaiting PayPal
    (`charge_pending_orders`), nor a checkout the buyer has open, so the
    store offers no Pay now that `routers.payments.pay_order` would refuse.
    One query for a page.
    """
    if not order_ids:
        return {}
    under_way = (
        select(Payment.id)
        .where(
            Payment.sales_order_id == BuyerOffer.sales_order_id,
            Payment.status == PaymentStatus.created,
        )
        .exists()
    )
    rows = db.execute(
        select(BuyerOffer.sales_order_id, BuyerOffer.ended_at)
        .join(SalesOrder, SalesOrder.id == BuyerOffer.sales_order_id)
        .join(SalesOrderStatus, SalesOrderStatus.id == SalesOrder.sales_order_status_id)
        .where(
            BuyerOffer.sales_order_id.in_(list(order_ids)),
            BuyerOffer.status == BuyerOfferStatus.accepted,
            BuyerOffer.ended_at.is_not(None),
            SalesOrderStatus.code == "pending",
            ~under_way,
        )
    ).all()
    return {
        order_id: ended_at + timedelta(hours=PAY_HOURS)
        for order_id, ended_at in rows
        if order_id is not None and ended_at is not None
    }


def charge_pending_orders(db: Session, order_ids: Sequence[int]) -> set[int]:
    """Those of these orders whose accepted offer's charge awaits PayPal.

    Still `pending`, placed by an accepted offer, with the shop's charge of
    the saved method `created`: one PayPal has not confirmed, or a capture
    it holds as PENDING. The shop's charge is the payment carrying a vault
    token; the buyer's own checkout carries none. One query for a page.
    """
    if not order_ids:
        return set()
    rows = db.scalars(
        select(BuyerOffer.sales_order_id)
        .join(SalesOrder, SalesOrder.id == BuyerOffer.sales_order_id)
        .join(SalesOrderStatus, SalesOrderStatus.id == SalesOrder.sales_order_status_id)
        .join(Payment, Payment.sales_order_id == SalesOrder.id)
        .where(
            BuyerOffer.sales_order_id.in_(list(order_ids)),
            BuyerOffer.status == BuyerOfferStatus.accepted,
            SalesOrderStatus.code == "pending",
            Payment.status == PaymentStatus.created,
            Payment.paypal_token_id.is_not(None),
        )
    ).all()
    return {order_id for order_id in rows if order_id is not None}


def _mail_unpaid_canceled(
    db: Session, offer: BuyerOffer, order_id: int, refused: str | None = None
) -> None:
    """Tell both sides an accepted offer's order was canceled, unpaid.

    `refused` names the method whose charge was just refused, when that
    refusal is what found the time to pay gone.
    """
    name = _item_name(db.get_one(Listing, offer.listing_id))
    step = offer.steps[-1]
    amount = money(step.amount)
    subject = _subject("Order canceled, not paid", name)
    why = (
        ""
        if refused is None
        else f"The charge of ${money(step.total)} was refused: {refused}. "
    )
    body = (
        f"{why}Order #{order_id} for {name}, from the offer accepted at ${amount}, "
        f"was not paid within {PAY_HOURS} hours and has been canceled."
    )
    _mail_buyer(db, offer, subject, body, path="/orders")
    _mail_owner(db, offer, subject, f"{body} The item is back on sale.")


def cancel_unpaid_order(
    db: Session, offer_id: int, *, now: datetime, refused: str | None = None
) -> bool:
    """Cancel an accepted offer's order left unpaid past `PAY_HOURS`; True if so.

    `refused` is for a charge refused after the time to pay (`_charge_refused`):
    the method, which the mails name.

    Commits, through `order_writes.change_status`, which returns the stock.
    Judged under the offer's lock, then the order's and its payments': only
    an order still `pending` whose payments are none of them `captured` or
    `created`. A `created` one is money PayPal may hold -- a charge never
    confirmed, a capture held as PENDING, a Pay-later checkout under way --
    and is left to the payment sweep and the owner; the order is canceled on
    a later pass, once it is settled. A history line says why, and both
    sides are mailed. A cancel `change_status` refuses is logged, and False.
    """
    offer = _lock(db, offer_id)
    order_id = offer.sales_order_id
    due = pay_by(offer)
    if (
        offer.status is not BuyerOfferStatus.accepted
        or order_id is None
        or due is None
        or now < due
    ):
        db.rollback()
        return False
    order, payments = lock_order_and_payments(db, order_id)
    if status_code_of(db, order) != "pending" or any(
        p.status in (PaymentStatus.captured, PaymentStatus.created) for p in payments
    ):
        db.rollback()
        return False
    db.add(
        _change(
            order_id,
            None,
            SalesOrderChangeKind.offer,
            after=f"Not paid within {PAY_HOURS} hours of accepting offer "
            f"{offer_id}: canceled",
        )
    )
    _mail_unpaid_canceled(db, offer, order_id, refused)
    try:
        change_status(db, order_id, "canceled", None)
    except HTTPException as refusal:
        db.rollback()
        _log.warning(
            "offer %s: order %s not canceled: %s", offer_id, order_id, refusal.detail
        )
        return False
    return True


def _hold_pending(
    db: Session,
    offer_id: int,
    order_id: int,
    payment_id: int,
    paypal_order_id: str,
    by: User | None,
) -> None:
    """Note a capture PayPal holds as PENDING; tell both sides. Commits.

    PayPal's order id goes on the payment and both sides are told the charge
    awaits PayPal (`_mail_unconfirmed`), in one commit; then
    `store_checkout.mark_capture_pending` writes the history line and flags
    the order, as for a checkout.
    """
    offer = _lock(db, offer_id)
    _order, payment = lock_order_and_payment(db, order_id, payment_id)
    payment.paypal_order_id = paypal_order_id
    _mail_unconfirmed(db, offer, order_id)
    db.commit()
    mark_capture_pending(db, order_id, payment_id, by)


#: What accepting an offer does, called under the offer's row lock once every
#: rule has agreed: `(db, offer, by, now)`, positionally.
accept_hook: Callable[[Session, BuyerOffer, User | None, datetime], None] = (
    complete_acceptance
)
