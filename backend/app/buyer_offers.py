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
`accept_hook`, a module variable: its default only marks the offer accepted,
and the acceptance that places the order and charges the buyer replaces it.

Every transition takes the offer's row lock first and judges under it: a
step past its time is ended as expired before anything else is decided, so
a late sweep never lets one be accepted, and of two answers at once the
second sees what the first did.

Nothing here commits; the caller's transaction owns every row, the queued
mail included. A refusal is an `OfferRefused`, which a router turns into an
HTTP answer with the same status and detail.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import account_state, offering_writes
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
    SavedPaymentMethod,
    User,
)
from .order_totals import Totals
from .order_writes import customer_for_user, money, totals_for

__all__ = [
    "MAX_OFFERS_PER_LISTING",
    "MAX_STEPS_PER_SIDE",
    "PAY_HOURS",
    "STEP_HOURS",
    "OfferRefused",
    "accept",
    "accept_hook",
    "buyer_offer_for",
    "counter",
    "decline",
    "end_open_offers_on",
    "expire_if_due",
    "make_offer",
    "mark_accepted",
    "quote",
    "waiting_on_owner",
    "withdraw",
]

#: How long a step stays open for the other side to answer.
STEP_HOURS = 48
#: How long a buyer has to pay an accepted offer whose charge was refused.
PAY_HOURS = 48
#: The most offers one buyer may make on one listing, ended ones included.
MAX_OFFERS_PER_LISTING = 3
#: The most steps either side may put into one offer.
MAX_STEPS_PER_SIDE = 5

_NOT_FOUND = "Not found"
_CENT = Decimal("0.01")
_EXPIRED_REASON = f"No answer within {STEP_HOURS} hours"
_BLOCKED = "Offers to the seller are turned off for this account"


class OfferRefused(Exception):
    """An offer rule said no; `status` and `detail` are for the HTTP answer.

    `missing` is set only for an incomplete account, with what it lacks
    (`account_state.missing_for_purchase`), so the router can answer as
    checkout does (`store_checkout.incomplete_response`).
    """

    def __init__(
        self, status: int, detail: str, *, missing: list[str] | None = None
    ) -> None:
        """Keep the HTTP status, the sentence a person is shown, and any gaps."""
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.missing = missing


def mark_accepted(
    db: Session, offer: BuyerOffer, by: User | None, now: datetime
) -> None:
    """Mark the offer accepted, and nothing more; never commits.

    The default `accept_hook`, so the negotiation can run with no order and no
    charge behind it. `by` is the login that accepted; None is the system,
    accepting a buyer's step at or above the minimum.
    """
    offer.status = BuyerOfferStatus.accepted
    offer.ended_at = now
    db.flush()


#: What accepting an offer does, called under the offer's row lock once every
#: rule has agreed: `(db, offer, by, now)`. Replaced by the acceptance that
#: places the order and charges the buyer.
accept_hook: Callable[[Session, BuyerOffer, User | None, datetime], None] = (
    mark_accepted
)


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def waiting_on_owner(offer: BuyerOffer) -> bool:
    """Whether the owner must answer next: the last step is the buyer's."""
    return not offer.steps[-1].from_owner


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
    """What one unit at `amount` costs the buyer shipped to `address`."""
    return totals_for(db, [(listing, amount)], address.region)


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


def _mail_buyer(db: Session, offer: BuyerOffer, subject: str, body: str) -> None:
    """Queue a notice to the buyer's login email, only when it is verified."""
    customer = db.get_one(Customer, offer.customer_id)
    user = db.get(User, customer.user_id) if customer.user_id is not None else None
    if user is not None and user.email_verified:
        queue_mail(db, user.email, subject, f"{body}\n\n{shop_link('/offers')}\n")


def _mail_owner(db: Session, subject: str, body: str) -> None:
    """Queue a notice to `SHOP_OWNER_EMAIL`; none when it is unset."""
    if settings.shop_owner_email:
        queue_mail(
            db,
            settings.shop_owner_email,
            subject,
            f"{body}\n\n{shop_link('/management/buyer-offers')}\n",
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
    _mail_owner(db, subject, body)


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
    _end(locked, BuyerOfferStatus.expired, _EXPIRED_REASON, last.expires_at)
    db.flush()
    _mail_ending(db, locked)
    return True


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
    if expire_if_due(db, offer, now=now):
        raise OfferRefused(409, "This offer has expired")
    if offer.status is BuyerOfferStatus.expired:
        raise OfferRefused(409, "This offer has expired")
    if offer.status is not BuyerOfferStatus.open:
        raise OfferRefused(409, "This offer has already ended")
    if waiting_on_owner(offer) is not by_owner:
        raise OfferRefused(409, "This offer is waiting for the other side")
    return offer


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
    """Open a buyer's offer of `amount` on a listing; never commits.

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
    now_total = _totals(db, listing, amount, address).total
    if now_total != expected_total:
        raise OfferRefused(
            409, f"The total has changed to {money(now_total)}; review your offer"
        )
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
) -> BuyerOffer:
    """Answer the other side's step with a new amount; never commits.

    Judged under the row lock: turn, then direction (422), then
    `MAX_STEPS_PER_SIDE` (409). The figures are worked out for the buyer's
    address now. A buyer's counter at or above the minimum is accepted at
    once; any other counter mails the side that must answer it.
    """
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
    """Accept the other side's last step; never commits (`accept_hook` may)."""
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
    if expire_if_due(db, offer, now=now) or offer.status is BuyerOfferStatus.expired:
        raise OfferRefused(409, "This offer has expired")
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
