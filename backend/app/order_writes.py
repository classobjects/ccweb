# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Writing orders: the one place an order's stock moves.

Checkout, an administrator placing an order for a customer, and an
administrator revising one all come through here, so the row locking that
stops an oversell exists once.

Functions flush and never commit; the caller's request owns the transaction.
The one thing that ends it here is `_refuse`, which rolls back before raising
so the row locks are released rather than held until the request unwinds --
reached from `place_order`, `revise_order`, `_lock_listings` and
`refuse_too_many_pending`. A caller that catches one of those refusals is
holding a rolled-back session, not a live one.

**Known limit: `_refuse`'s rollback is whole-session, even inside a
savepoint.** `db.rollback()` unwinds the outermost transaction, not just the
nearest `db.begin_nested()`, so a `_refuse` reached from inside
`auctions.settle`'s savepoint (`place_order` is called there, through
`sales_writes.record_sale_lines`, always with a `venue`) would discard more
than that one buyer's order -- the whole settlement, not merely its
savepoint. It errs safe, never unsafe: more is rolled back, never less. It is
also unreached today, because `venue` being non-`None` already skips the two
checks (`sellable_in_shop`, `is_active`) that gate on a shop listing, and
settlement always requests exactly the quantity each lot listing offers, so
the one check that still applies with a venue -- `quantity_available <
line.quantity` -- has nothing to find. Recorded rather than fixed: narrowing
`_refuse` to roll back to the active savepoint would need it to know whether
one is open, which is a caller concern this module does not otherwise track.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import NoReturn

from fastapi import HTTPException, status
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased, selectinload
from sqlalchemy.orm.exc import StaleDataError

from . import listing_sets
from .account_state import us_ship_to
from .allocation import allocate
from .clock import local_today
from .listing_prices import price_in_effect
from .models import (
    Address,
    Customer,
    Disposition,
    InventoryItem,
    Listing,
    ListingStatus,
    Payment,
    PaymentStatus,
    SalesOrder,
    SalesOrderChange,
    SalesOrderChangeKind,
    SalesOrderItem,
    SalesOrderItemShare,
    SalesOrderStatus,
    SalesVenue,
    User,
)
from .models.base import utcnow
from .offering_writes import end_offer, lock_for_sale, offered_items, sellable_in_shop
from .order_totals import Totals, TotalsLine, compute, line_taxable
from .references import require_code
from .routers._resolve import found_or_404
from .routers._tx import committing
from .sale_snapshot import take as take_snapshot
from .sales_venues import store_venue_id

_CENTS = Decimal("0.01")


#: How many `pending` orders one customer may hold before the shop refuses
#: another, 409. Each pending order takes stock off sale until it is paid or
#: canceled, so without a ceiling one account could empty the shop by
#: placing orders it never pays for. Asked by the shop's checkout
#: (`routers.orders.create_order`) only: an order a manager places on a
#: customer's behalf comes from the console, where the person placing it is
#: the one who would cancel it. A soft ceiling -- two checkouts by the same
#: account at the same instant may both pass the count -- because it bounds
#: abuse rather than guarding stock, which the row locks already do.
MAX_PENDING_ORDERS = 5


@dataclass(frozen=True)
class Line:
    """One wanted line: a listing, how many, and optionally the price.

    `expected_price` is the price the buyer was shown, for a shop checkout:
    `place_order` refuses the line when the listing's price, read under its
    row lock, is no longer that. None asks nothing.
    """

    listing_id: int
    quantity: int
    unit_price: Decimal | None = None
    expected_price: Decimal | None = None


def money(value: Decimal) -> str:
    """A money value as history stores it: two places, no symbol."""
    return str(value.quantize(_CENTS))


def totals_for(
    db: Session, priced: Iterable[tuple[Listing, Decimal]], ship_to_state: str | None
) -> Totals:
    """What lines cost shipped to a state: each `(listing, line amount)`.

    The one place a listing becomes a `TotalsLine`, so checkout, the quote
    and a revision cannot disagree about which lines are taxable.
    """
    return compute(
        [
            TotalsLine(amount=amount, taxable=line_taxable(db, listing))
            for listing, amount in priced
        ],
        ship_to_state,
    )


def uncharged(subtotal: Decimal) -> Totals:
    """An order with nothing to ship to: the lines alone, no shipping or tax.

    The counterpart of `totals_for` that placement and revision share, so an
    order with no address is priced the same wherever it came from.
    """
    zero = Decimal("0.00")
    return Totals(subtotal, zero, zero, subtotal)


def _refuse(db: Session, code: int, detail: str) -> NoReturn:
    """Roll back, releasing any row locks, and raise."""
    db.rollback()
    raise HTTPException(status_code=code, detail=detail)


def _change(
    order_id: int,
    by: User | None,
    kind: SalesOrderChangeKind,
    *,
    at: datetime | None = None,
    listing_id: int | None = None,
    before: str | None = None,
    after: str | None = None,
) -> SalesOrderChange:
    """One history row for an order: what changed, who changed it, and when.

    `by` None is PayPal or the system. `at` defaults to now; `revise_order`
    passes one stamp for every row a save writes, so they read as one change.
    """
    return SalesOrderChange(
        sales_order_id=order_id,
        changed_at=utcnow() if at is None else at,
        changed_by_id=None if by is None else by.id,
        change=kind,
        listing_id=listing_id,
        from_value=before,
        to_value=after,
    )


def _numbered(customer: Customer) -> str:
    """`#12 Ada Lovelace`: how an order's history names a customer.

    The number is what `app.customer_data` finds the name by when the
    customer's data is deleted; two customers may share a name.
    """
    return f"#{customer.id} {customer.display_name}"


def customer_for_user(db: Session, user: User) -> Customer:
    """Find or create the customer record behind a login.

    Two first requests for one account each look before either has written,
    and `uq_customer_user` stops the second insert. The insert sits in a
    savepoint so that losing it costs only the insert: the loser reads the
    row the winner wrote and carries on in the same transaction.
    """
    by_user = select(Customer).where(Customer.user_id == user.id)
    customer = db.scalar(by_user)
    if customer is None:
        customer = Customer(
            user_id=user.id,
            display_name=user.full_name or user.email,
            email=user.email,
        )
        try:
            with db.begin_nested():
                db.add(customer)
                db.flush()
        except IntegrityError:
            customer = db.execute(by_user).scalar_one()
    return customer


def refuse_too_many_pending(db: Session, customer: Customer) -> None:
    """Refuse a shop order from a customer already holding `MAX_PENDING_ORDERS`. 409.

    Rolls back before raising, as `_refuse` does, so nothing the caller
    wrote before asking -- a customer row made for a first order -- is left
    half-done.
    """
    pending = db.scalar(
        select(func.count())
        .select_from(SalesOrder)
        .join(SalesOrderStatus, SalesOrderStatus.id == SalesOrder.sales_order_status_id)
        .where(
            SalesOrder.customer_id == customer.id,
            SalesOrderStatus.code == "pending",
        )
    )
    if pending is not None and pending >= MAX_PENDING_ORDERS:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"You already have {pending} orders waiting for payment, the most "
            "one account may hold. Pay for or cancel one before placing another.",
        )


def _lock_listings(db: Session, ids: set[int]) -> dict[int, Listing]:
    """Take every row these listings reach, and hand back the listings.

    **This function does not decide the lock order, and that is the point.**
    `place_order` is handed listing ids, but `offering_writes` must take
    items before listings -- its listing set is derived from claims, and the
    claim-uniqueness guarantee depends on holding the items before that
    derivation is read. Were the two orders different, a checkout of a lot
    and an `offer` or `end_offer` touching one of its coins could each hold
    what the other waited for, and Postgres would abort one with a 500
    instead of the clean refusal either path gives.

    So the acquisition is `offering_writes.lock_for_sale`: the lot rows these
    listings belong to, then their items, then the listings -- each kind in
    one ascending statement, with a confirming re-read of the member set. It
    is the same function `offer` and `end_offer` call, which is what makes the
    order a single definition rather than call sites that agree by hand.

    What stays this function's own is everything after the lock.
    ``populate_existing`` matters as much as the lock itself -- without it, a
    listing already in the session's identity map (eagerly loaded by the
    caller before the lock was taken) is returned unchanged, locked but still
    holding pre-lock values for `quantity_available`, `is_active` and
    `version` -- and `sales_venue` is eagerly loaded rather than lazy, because
    `sellable_in_shop` reads it for every locked listing and a lazy load would
    emit that SELECT while these rows are held FOR UPDATE. `lock_for_sale`
    does both, for these reasons; see `_lock_listing_rows`.

    The result is narrowed to the ids asked for. `lock_for_sale` also returns
    the listings it reached through the items -- a member's own store listing
    that the lot's offer paused, say -- and those are rows this transaction
    holds but this order knows nothing about.
    """
    locked = lock_for_sale(db, listing_ids=ids).listings
    found = {
        listing_id: locked[listing_id] for listing_id in ids if listing_id in locked
    }
    missing = sorted(ids - set(found))
    if missing:
        _refuse(
            db,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Unknown listing id(s): {missing}",
        )
    return found


def _refuse_unless_on_sale_in_shop(db: Session, listing: Listing) -> None:
    """Refuse a listing a shop order cannot take stock from. 409.

    Two questions in this order, each with its own message: whether the
    listing is this shop's at all, and whether it is on offer this minute.
    `active_only=False` keeps the first from answering the second;
    `offering_writes` owns both halves. `place_order` asks this of every
    shop line, and `revise_order` of every line whose quantity grows.
    """
    if not sellable_in_shop(listing, active_only=False):
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Listing {listing.id} is not sold in this shop",
        )
    if not listing.is_active:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Listing {listing.id} is not currently for sale",
        )


def _after_stock_change(db: Session, listing: Listing, before: int) -> None:
    """Move every offered item's disposition when the stock crosses zero.

    "Every offered item" is `offered_items`: one for an item listing, the
    lot's open members for a lot listing -- whose own `inventory_item_id` is
    NULL, so reading that column would leave every member of a sold lot at
    `listed`. A lot must be asked before `offering_writes.end_offer` releases
    its memberships, which is the order the sale path runs in.

    A store item listing carries the rest of its listing set across zero
    with it (`_carry_set_with_store`).
    """
    after = listing.quantity_available
    if before > 0 and after == 0:
        code = "sold"
    elif before == 0 and after > 0 and listing.is_active:
        code = "listed"
    else:
        return
    disposition_id = require_code(db, Disposition, code, "disposition")
    for item in offered_items(db, listing):
        item.disposition_id = disposition_id
    _carry_set_with_store(db, listing, sold_out=code == "sold")


def _carry_set_with_store(db: Session, listing: Listing, *, sold_out: bool) -> None:
    """Hold or free the item on every platform as its store stock crosses zero.

    The store half of the spec's *Sold everywhere, pages kept*
    (`docs/specs/marketplace-listings-design.md`): a store checkout takes the
    item's last unit before payment, and at that moment every other listing
    in its set (`listing_sets.set_of`) drops to quantity 0, staying
    `active` as the store listing does; when `return_stock` hands the unit
    back, they return to 1 together. Each one ccweb sends to a marketplace
    is marked pending (`listing_sets.mark_pending`), asked before the
    quantity is written; the send runs after the commit. Nothing here calls
    a marketplace.

    Only a store **item** listing: a lot is offered on one platform, so its
    set is itself, and a sale on a marketplace listing ends the rest of the
    set through `offering_writes.end_offer(sold=True)` instead. A
    hand-managed platform's listing is never in a set with an active store
    listing -- offering there pauses the store listing -- so it is not
    reached.

    **No lock is taken here, because every row written is already held.**
    Every caller took its rows through `_lock_listings`, and so through
    `offering_writes.lock_for_sale`, entering from this listing: that pass
    derives the listing's item, locks it, then locks every live offer
    holding it -- which is the whole set -- in one ascending statement,
    re-read. Nothing can join the set meanwhile: a listing comes to hold an
    item only through a claim, written under that item's row lock, which
    this transaction holds.
    """
    if listing.inventory_item_id is None or not listing.sales_venue.is_own_store:
        return
    quantity = 0 if sold_out else 1
    for row in listing_sets.set_of(db, listing):
        if row.id == listing.id or row.quantity_available == quantity:
            continue
        listing_sets.mark_pending(db, row)
        row.quantity_available = quantity


def _lot_sold_out(listing: Listing, before: int) -> bool:
    """Whether this stock change is a lot listing's only unit being bought.

    `ck_listing_lot_quantity_one` caps a lot listing at one unit, so a lot is
    either wholly sold or not sold at all -- there is no partly-sold lot to
    reason about, and this is a question with a yes/no answer rather than a
    proportion.
    """
    return (
        listing.sales_lot_id is not None
        and before > 0
        and listing.quantity_available == 0
    )


def _settle_sold_lots(db: Session, listings: Sequence[Listing]) -> None:
    """End each lot listing this order has just bought outright, as sold.

    **Why the sale path ends a lot listing when it leaves an item listing
    alone.** A sold-out item listing is left `active` at zero stock, which is
    odd but harmless: the item is `sold`, and nothing else in the database
    claims otherwise. A lot cannot be left that way. Its lifecycle is
    `assembling -> offered -> sold | dissolved` and `sales_lot_item.
    released_at` is set when the lot is sold or dissolved (spec, *`sales_lot`
    and `sales_lot_item`*), so a lot left `offered` after its coins have been
    bought is a false statement about the lot *and* leaves every membership
    row open -- each one blocking an already-sold coin under
    `uq_sales_lot_item_open`, so those coins could never join another lot.

    Ended through `offering_writes.end_offer(sold=True)` rather than by
    writing the lot here: that module is the only writer of
    `sales_lot.status`, `sales_lot_item.released_at` and `listing.status`,
    and it is what also ends the members' own store listings this lot's offer
    paused -- which must end, not resume, now that the coins are sold. Ending
    the listing is also what keeps the lot's `sold` from being overwritten:
    `_end` decides `sold` or `dissolved` from how the listing ends, so a lot
    marked sold under a listing still standing would be rewritten to
    `dissolved` the day anyone withdrew it.

    Called **after** the line's shares exist, never before: `_sync_shares`
    divides the money among `offered_items`, and `end_offer` releases exactly
    those memberships, so a lot ended first would leave the sale with no
    shares at all.

    **The lock order.** `_lock_listings` has already taken these rows
    through `offering_writes.lock_for_sale` -- lot, then items, then
    listings, the one canonical order -- so `end_offer` below re-locks rows
    this transaction already holds. A checkout that took them any other way
    could deadlock against a concurrent `offer` or `end_offer` of one of the
    lot's coins; `test_buying_a_lot_races_offering_one_of_its_coins`
    (`tests/test_offer_races.py`) is what stops that inversion.
    """
    for listing in listings:
        end_offer(db, listing, sold=True)


def _line(
    db: Session, listing: Listing, quantity: int, price: Decimal
) -> SalesOrderItem:
    """A new order line, with the item as it is being sold."""
    return SalesOrderItem(
        listing_id=listing.id,
        quantity=quantity,
        unit_price=price,
        item_snapshot=take_snapshot(db, listing),
        snapshot_at=utcnow(),
    )


def _items_by_id(db: Session, ids: Sequence[int]) -> list[InventoryItem]:
    """The named items, in id order -- the one order every lot reader uses.

    One statement rather than a `db.get` per id, and returning rows rather
    than `InventoryItem | None`, so a caller zipping this against a list of
    the same ids fails loudly (`strict=True`) if one has gone missing rather
    than quietly weighting it as nothing.
    """
    return list(
        db.scalars(
            select(InventoryItem)
            .where(InventoryItem.id.in_(ids))
            .order_by(InventoryItem.id)
        ).all()
    )


def _sync_shares(
    db: Session,
    line: SalesOrderItem,
    listing: Listing,
    amount: Decimal,
    *,
    new_line: bool = False,
) -> None:
    """Make a line's shares match its money, whether they are new or old.

    `place_order` calls this for a line it created in this same call, and
    `revise_order` for both that case and a line whose quantity or price just
    changed, where a share already exists and only `amount` need move --
    two writers, one place the rule "a share's amount equals its line's
    money" is enforced, so it cannot drift between them.

    `new_line=True` says the caller created this line in this call, so it
    provably has no shares yet and the lookup below must be skipped. Reading
    `line.shares` for such a line would emit a SELECT that can only come back
    empty -- one per line, inside the `FOR UPDATE` window
    `offering_writes._lock_listing_rows`' docstring says not to lengthen --
    and, worse, would leave the collection **cached empty** for the rest of
    the session: adding the share
    with `db.add` does not invalidate a relationship collection an earlier
    read already populated. With the flag, a checkout line's shares are
    never consulted and never poisoned.

    **Where the member list comes from differs by branch, and that is the
    whole of this function's lot handling.**

    The *insert* branch asks `offering_writes.offered_items` -- one item for
    an item listing, the lot's open members for a lot listing, in item id
    order -- and divides `amount` among them with `allocation.allocate`,
    weighted by `total_cost`, the same weighting `sales_writes._weights`
    gives the fees. It cannot ask `line.shares`: `new_line=True` says there
    are none, and reading the collection is what the flag exists to prevent.

    The *update* branch asks the **shares that already exist**, never
    `offered_items`. By the time a revision arrives, a sold lot's
    memberships have been released by `offering_writes._end`, so
    `offered_items` answers "none" for exactly the line a revision is most
    likely to touch. The shares are the line's own record of which items it
    covers; the new `amount` is redistributed across all of them, by the
    same cost weighting, rather than moved into one row.

    An update branch that finds no shares at all -- a line written before
    shares existed -- falls through to the insert branch.

    Fees are not known at checkout or a plain revision -- neither prices
    them -- so a new share's `fee_amount` keeps its zero default, and an
    existing share's is left as `sales_writes` last set it. An outside sale
    fills fees in there, not here.
    """
    existing: dict[int, SalesOrderItemShare] = {}
    if not new_line:
        existing = {share.inventory_item_id: share for share in line.shares}

    if existing:
        held = _items_by_id(db, sorted(existing))
        for item, share_amount in zip(
            held, allocate(amount, [item.total_cost for item in held]), strict=True
        ):
            existing[item.id].amount = share_amount
        return

    offered = offered_items(db, listing)
    for item, share_amount in zip(
        offered, allocate(amount, [item.total_cost for item in offered]), strict=True
    ):
        db.add(
            SalesOrderItemShare(
                sales_order_item_id=line.id,
                inventory_item_id=item.id,
                amount=share_amount,
                fee_amount=Decimal("0.00"),
            )
        )


def _refuse_line_not_placeable(
    db: Session, listing: Listing, line: Line, *, in_shop: bool, today: date
) -> None:
    """Refuse a line its listing, already locked, cannot fill: `place_order`'s checks.

    Being on sale and at the price shown are only asked of a shop line. The
    price shown is held against the price in effect on `today`
    (`listing_prices.price_in_effect`), so a sale that began or ended after
    the buyer's page loaded is refused rather than charged unseen.
    """
    if in_shop:
        _refuse_unless_on_sale_in_shop(db, listing)
        # Read under the row lock: a price changed after the buyer's page
        # loaded would otherwise be charged without their having seen it.
        now_asked = price_in_effect(listing, today)
        if line.expected_price is not None and now_asked != line.expected_price:
            _refuse(
                db,
                status.HTTP_409_CONFLICT,
                f"The price of listing {listing.id} is now "
                f"{money(now_asked)}, not the {money(line.expected_price)} "
                "you were shown. Review your cart and order again.",
            )
    if listing.quantity_available < line.quantity:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Only {listing.quantity_available} of listing {listing.id} remain "
            f"(requested {line.quantity})",
        )


def refuse_unplaceable_in_shop(
    db: Session, listing: Listing, line: Line, *, today: date
) -> None:
    """Refuse a shop line `place_order` would refuse. 409.

    That is a listing not sold here or not on sale, a price other than the one
    in effect on `today`, or too little stock. The quote asks this too, so it
    cannot be used to read what checkout would not sell. Rolls back before
    raising, as `_refuse` does.
    """
    _refuse_line_not_placeable(db, listing, line, in_shop=True, today=today)


def place_order(
    db: Session,
    customer: Customer,
    lines: Sequence[Line],
    placed_by: User | None,
    notes: str | None = None,
    *,
    venue: SalesVenue | None = None,
    status_code: str = "pending",
    external_order_id: str | None = None,
    ship_to: Address | None = None,
    end_buyer_offers: bool = True,
    shipping: Decimal = Decimal("0.00"),
) -> SalesOrder:
    """Create an order, taking its stock under row locks.

    A listing this order leaves with no stock can no longer be sold by
    offer: its open buyers' offers are declined, each side mailed, in this
    transaction (`buyer_offers.end_open_offers_on`). `end_buyer_offers`
    False leaves them to the caller -- the acceptance of an offer, which
    declines the others in its own words and spares its own.

    `ship_to` is the address a shop order ships to; its state decides the
    tax. A shop order priced from lines and an address carries its shipping
    and sales tax; without one, or for a sale recorded from elsewhere
    (`venue`), shipping and tax are zero. The address must already have its
    id (a committed or flushed row). `shipping` is what another platform
    charged its buyer for shipping, for a sale recorded from there (`venue`);
    it is added to the total. A shop order ignores it.

    `placed_by` None is the system: a sale the marketplace order check
    recorded (`app.marketplaces.order_check`).

    `venue` is None for a shop checkout: the order is the store's and the
    shop's rules apply -- the listing must be this shop's, active, and hold
    the stock asked for. Passing a venue means the sale happened somewhere
    else and is being recorded after the fact, so those first two checks do
    not apply: an eBay listing is not meant to be sellable in the shop, and by
    the time a sale is recorded the offer is over. What still applies to both
    is the row lock and the stock check.

    `status_code` is `pending` for checkout, which the buyer has not paid
    yet. An outside platform has already collected the money (`paid`), and an
    auction house may already have shipped (`delivered`).

    A line that buys a **lot** listing outright ends that listing as sold and
    ends the lot with it, which a sold-out item listing does not get
    (`_settle_sold_lots` has the whole of why). Only for a shop order: a sale
    recorded from elsewhere passes a `venue`, and
    `sales_writes.record_sale_lines` ends its own listings.

    `external_order_id` is the platform's own order number, for a sale
    recorded from elsewhere; None for a shop checkout. It is a constructor
    argument, not a later assignment, for the same reason `total_amount` is
    priced before the order exists: assigning it after the row has already
    been inserted would be a second statement against that row, bumping
    `version` to 2 on a brand-new order.

    Raises `HTTPException`: 422 for a listing that does not exist, and 409
    for one no longer sellable in the shop, one currently paused or ended,
    one without the stock asked for, or -- on a shop line that names an
    `expected_price` -- one whose price is no longer that. Every one goes
    through `_refuse`, which rolls the transaction back before raising -- so
    a caller that catches one holds a rolled-back session. There is no
    version check here: `place_order` takes no version from its caller, and
    the `FOR UPDATE` lock this function
    takes before any of the above makes a stale read impossible rather than
    merely detecting one after the fact -- that is `revise_order`'s job, on an
    order a caller already holds and may have read stale.
    """
    listings = _lock_listings(db, {line.listing_id for line in lines})
    # One day for the whole order, read once: the price each line is held to
    # and the price it is charged cannot fall either side of midnight.
    today = local_today()
    for line in sorted(lines, key=lambda line: line.listing_id):
        _refuse_line_not_placeable(
            db, listings[line.listing_id], line, in_shop=venue is None, today=today
        )

    # Priced in its own pass, before the order exists: `SalesOrder` is
    # version-tracked (`version_id_col`), and a share needs a later flush to
    # get its line's id. If `total_amount` were assigned after that flush had
    # already inserted the order row, the assignment would be a second
    # statement against that row -- an UPDATE the version column counts,
    # bumping `version` to 2 on a brand-new order. Pricing everything first
    # means the single INSERT below already carries the right total.
    #
    # A line with no price of its own sells at the price in effect: a store
    # discount on its days, else the listing's price.
    prices = {
        line.listing_id: (
            price_in_effect(listings[line.listing_id], today)
            if line.unit_price is None
            else line.unit_price
        )
        for line in lines
    }
    subtotal = sum(
        (prices[line.listing_id] * line.quantity for line in lines), Decimal("0.00")
    )
    # Only a shop order with an address to ship to is charged shipping and
    # tax: a sale recorded from elsewhere was priced by that platform, and a
    # console order with no address has nothing to work either out from.
    charged_to = ship_to if venue is None else None
    if charged_to is not None:
        totals = totals_for(
            db,
            [
                (listings[line.listing_id], prices[line.listing_id] * line.quantity)
                for line in lines
            ],
            charged_to.region,
        )
    else:
        totals = uncharged(subtotal)
        if venue is not None and shipping:
            totals = Totals(subtotal, shipping, totals.tax, subtotal + shipping)
    order = SalesOrder(
        customer_id=customer.id,
        sales_venue_id=store_venue_id(db) if venue is None else venue.id,
        sales_order_status_id=require_code(db, SalesOrderStatus, status_code, "status"),
        placed_by_id=None if placed_by is None else placed_by.id,
        notes=notes,
        total_amount=totals.total,
        subtotal_amount=totals.subtotal,
        shipping_amount=totals.shipping,
        insurance_amount=totals.insurance,
        tax_amount=totals.tax,
        shipping_address_id=None if charged_to is None else charged_to.id,
        external_order_id=external_order_id,
    )
    # Added now, not after the loop: a share needs its line's id, which does
    # not exist until both the order and the line have been flushed. Adding
    # the (still-empty) order here lets each `order.items.append` below
    # cascade the new line into the session, so the per-line flush actually
    # assigns it one.
    db.add(order)
    # Lines to give shares once this loop's inserts are flushed, exactly as
    # `revise_order` does it: a share needs its line's id, which does not
    # exist until the line has been flushed, so the sync is collected here and
    # run after one flush rather than a flush per line inside the loop.
    to_sync: list[tuple[SalesOrderItem, Listing, Decimal]] = []
    # Lot listings this order buys outright, to be ended as sold once the
    # shares below exist -- see `_settle_sold_lots` for both halves of why.
    # Only for a shop order: a sale recorded from somewhere else passes a
    # `venue`, and `sales_writes.record_sale_lines` ends that listing itself.
    sold_lots: list[Listing] = []
    for line in sorted(lines, key=lambda line: line.listing_id):
        listing = listings[line.listing_id]
        before = listing.quantity_available
        listing.quantity_available -= line.quantity
        price = prices[line.listing_id]
        # The snapshot before the stock change: the item as it was offered.
        new_item = _line(db, listing, line.quantity, price)
        order.items.append(new_item)
        to_sync.append((new_item, listing, price * line.quantity))
        _after_stock_change(db, listing, before)
        if venue is None and _lot_sold_out(listing, before):
            sold_lots.append(listing)
    # Explicit -- production runs with autoflush disabled, so nothing here can
    # rely on an implicit one -- and after every `_after_stock_change` above,
    # which reads `InventoryItem` rows this flush would otherwise touch first.
    db.flush()
    # Every line gets shares, a single item included: `sale_state` and
    # realized gain both ask that table "which items did this order carry",
    # and a line with no shares would silently answer "none". A lot listing's
    # line is divided among its members; an item listing's line is
    # one share carrying the whole amount. `new_line=True` because every line
    # here was created just above: `_sync_shares` must not read a collection
    # it would only find empty and then leave cached that way.
    for synced_line, synced_listing, amount in to_sync:
        _sync_shares(db, synced_line, synced_listing, amount, new_line=True)
    db.flush()
    # After that flush, not before: `end_offer` re-reads the listing with
    # `populate_existing`, which would otherwise discard the stock change
    # made above rather than read it back.
    _settle_sold_lots(db, sold_lots)
    if end_buyer_offers:
        _end_offers_on_sold_out(
            db,
            [
                listing
                for listing in listings.values()
                if listing.quantity_available == 0
            ],
        )
    db.add(
        _change(
            order.id,
            placed_by,
            SalesOrderChangeKind.placed,
            after="ccweb" if placed_by is None else placed_by.email,
        )
    )
    db.flush()
    return order


def _end_offers_on_sold_out(db: Session, listings: Sequence[Listing]) -> None:
    """Decline the open buyers' offers on each listing left with no stock.

    The one call for a sale that takes a listing's last unit: `place_order`
    and `revise_order` both come here. Imported here, not at the top:
    `buyer_offers` builds on this module.
    """
    from .buyer_offers import NO_LONGER_FOR_SALE, end_open_offers_on

    now = utcnow()
    for listing in listings:
        end_open_offers_on(db, listing.id, NO_LONGER_FOR_SALE, now=now)


EDITABLE_STATUSES = frozenset({"pending", "paid"})

#: History kinds that mean an order's lines changed, which is what makes
#: `revise_order` price shipping and tax again.
_LINE_CHANGES = frozenset(
    {
        SalesOrderChangeKind.quantity,
        SalesOrderChangeKind.unit_price,
        SalesOrderChangeKind.line_added,
        SalesOrderChangeKind.line_removed,
    }
)

#: Statuses after which stock has left the building. An order that ever
#: reached one must not hand its stock back -- by cancellation or refund
#: (`routers.orders`) or by a revision here -- since those coins are posted.
SHIPPED_STATUSES = frozenset({"packed", "shipped", "delivered"})


def _shipped_history(order_id: int | InstrumentedAttribute[int]) -> Select[tuple[int]]:
    """The history rows recording that an order reached a `SHIPPED_STATUSES` status.

    `order_id` is one order's id, or `SalesOrder.id` to correlate the rows
    with an outer query's order.
    """
    return select(SalesOrderChange.id).where(
        SalesOrderChange.sales_order_id == order_id,
        SalesOrderChange.change == SalesOrderChangeKind.status,
        SalesOrderChange.to_value.in_(sorted(SHIPPED_STATUSES)),
    )


def ever_shipped(db: Session, order_id: int, *, before: int | None = None) -> bool:
    """Whether this order has ever been packed, shipped or delivered.

    Read from its history, not its status: whether the coins left is a fact
    about the order's past, and a status set back to `pending` or `paid`
    afterwards does not bring the parcel home. `before` is a history row's
    id, and asks the question as of that row.
    """
    shipped = _shipped_history(order_id)
    if before is not None:
        shipped = shipped.where(SalesOrderChange.id < before)
    return db.scalar(shipped.limit(1)) is not None


#: The attention a refund that kept the order's stock leaves on it, and the
#: history row that says so (`change_status` with `keep_stock`): a refund
#: made on PayPal's own site cannot be refused, so the owner decides.
STOCK_KEPT_ATTENTION = "Refunded on PayPal: decide about the stock"


def _kept_stock_history(
    order_id: int | InstrumentedAttribute[int],
) -> Select[tuple[int]]:
    """The history rows recording that an order's newest refund kept its stock.

    `change_status` writes the `STOCK_KEPT_ATTENTION` row right after the
    status row of a refund whose stock it kept, in the same flush, so such a
    row with a later id than the newest `refunded` status row belongs to
    that refund. `order_id` is one order's id, or `SalesOrder.id` to
    correlate with an outer query's order, as `_shipped_history` takes it.
    The one definition `refund_kept_stock` and `orders_holding_stock` share.
    """
    # Its own alias: the plain class would correlate with the outer rows.
    refund_row = aliased(SalesOrderChange)
    newest_refund = (
        select(func.max(refund_row.id))
        .where(
            refund_row.sales_order_id == order_id,
            refund_row.change == SalesOrderChangeKind.status,
            refund_row.to_value == "refunded",
        )
        .scalar_subquery()
    )
    return select(SalesOrderChange.id).where(
        SalesOrderChange.sales_order_id == order_id,
        SalesOrderChange.change == SalesOrderChangeKind.attention,
        SalesOrderChange.to_value == STOCK_KEPT_ATTENTION,
        SalesOrderChange.id > newest_refund,
    )


def refund_kept_stock(db: Session, order_id: int) -> bool:
    """Whether the order's newest refund kept its stock (`_kept_stock_history`)."""
    return db.scalar(_kept_stock_history(order_id).limit(1)) is not None


#: Statuses that end an order and so return its stock when it has not
#: shipped. A refund before shipping is a cancellation with the money gone
#: back: its stock returns too, or the order would hold it for ever.
STOCK_RETURNING_STATUSES = frozenset({"canceled", "refunded"})

# The same 404 whether the order does not exist or belongs to another
# customer, so order ids cannot be probed.
ORDER_NOT_FOUND = "Order not found"

#: Statuses a cancellation must not return stock from: the stock has left
#: (`SHIPPED_STATUSES`), was already returned (`canceled`), or the money went
#: back (`refunded`) -- a status that does not say whether the coins came
#: back, and whose ordinary case is a refund after shipping.
NO_STOCK_RETURN_STATUSES = SHIPPED_STATUSES | {"canceled", "refunded"}


def orders_holding_stock(db: Session, listing_id: int) -> list[int]:
    """The ids of orders whose stock on this listing a cancellation would return.

    The orders `change_status` would hand stock back from
    (`stock_would_return`): a line on this listing, a history that never
    reached a shipped status (`ever_shipped`), and a status outside
    `NO_STOCK_RETURN_STATUSES` -- or `refunded` by a refund that kept the
    stock (`_kept_stock_history`, the query `refund_kept_stock` asks),
    which a cancellation returns. Ending the listing under such an order
    would leave the stock nowhere to go back to, so
    `routers.offers.end_listing` asks this first.
    """
    shipped = _shipped_history(SalesOrder.id)
    kept = _kept_stock_history(SalesOrder.id)
    return list(
        db.scalars(
            select(SalesOrder.id)
            .join(SalesOrderItem, SalesOrderItem.sales_order_id == SalesOrder.id)
            .join(
                SalesOrderStatus,
                SalesOrderStatus.id == SalesOrder.sales_order_status_id,
            )
            .where(
                SalesOrderItem.listing_id == listing_id,
                or_(
                    SalesOrderStatus.code.not_in(sorted(NO_STOCK_RETURN_STATUSES)),
                    and_(SalesOrderStatus.code == "refunded", kept.exists()),
                ),
                ~shipped.exists(),
            )
            .distinct()
            .order_by(SalesOrder.id)
        ).all()
    )


def _order_status_code(db: Session, order: SalesOrder) -> str:
    """The order's status code, read fresh from its (possibly just-locked) row.

    `get_one`: a status id that names no row is a broken database, and
    reading it as `pending` would let an order in any state be revised.
    """
    return db.get_one(SalesOrderStatus, order.sales_order_status_id).code


def _revision_deltas(
    db: Session,
    listings: Mapping[int, Listing],
    current: Mapping[int, SalesOrderItem],
    desired: Mapping[int, Line],
) -> dict[int, int]:
    """Each listing's change in quantity, refusing one the shop cannot make. 409.

    Keyed by listing id over every listing the order has or wants, and asked
    in ascending id order, so the first refusal is the same on every run. A
    line that grows must be on sale in the shop and have the stock; a line
    that shrinks or goes cannot hand stock back to an ended listing.
    """
    deltas: dict[int, int] = {}
    for listing_id in sorted(set(current) | set(desired)):
        have = current[listing_id].quantity if listing_id in current else 0
        want = desired[listing_id].quantity if listing_id in desired else 0
        deltas[listing_id] = want - have
        listing = listings[listing_id]
        if deltas[listing_id] > 0:
            _refuse_unless_on_sale_in_shop(db, listing)
            if listing.quantity_available < deltas[listing_id]:
                _refuse(
                    db,
                    status.HTTP_409_CONFLICT,
                    f"Only {listing.quantity_available} more of listing "
                    f"{listing_id} are available (this change needs "
                    f"{deltas[listing_id]})",
                )
        # Giving stock back to an ended listing strands what it sold, and
        # this is the same refusal `order_writes._no_stock_to_return` makes
        # for a cancellation -- the other way to hand a line's stock back.
        # `_after_stock_change` moves items off `sold` only while the listing
        # is active, so the quantity would return to a listing nobody can see
        # while the coins stayed `sold` and un-offerable. Reached by removing
        # a **lot** line, whose listing this module ended when the lot was
        # bought, and by removing or shrinking a line of a sale recorded from
        # an outside platform.
        elif deltas[listing_id] < 0 and listing.status is ListingStatus.ended:
            _refuse(
                db,
                status.HTTP_409_CONFLICT,
                f"Listing {listing_id} has ended, so the stock this order "
                "holds cannot be put back on sale."
                + (
                    " A lot is sold as one group and its listing ends with the sale."
                    if listing.sales_lot_id is not None
                    else ""
                ),
            )
    return deltas


def _refuse_stock_for_an_outside_sale(
    db: Session,
    order: SalesOrder,
    order_id: int,
    current: Mapping[int, SalesOrderItem],
    desired: Mapping[int, Line],
) -> None:
    """Refuse a line added or grown on an order that is not the store's. 409.

    An order that records a sale made on another platform takes no stock
    here. The only listing a line could grow from is the shop's
    (`_refuse_unless_on_sale_in_shop`), and such an order can never be
    canceled (`order_writes._no_stock_to_return`), so shop stock added
    to it would be held with no way to release it. Its prices, customer
    and notes may still be corrected.
    """
    if order.sales_venue_id == store_venue_id(db):
        return
    growing = sorted(
        listing_id
        for listing_id, line in desired.items()
        if line.quantity
        > (current[listing_id].quantity if listing_id in current else 0)
    )
    if growing:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Order #{order_id} records a sale on {order.sales_venue.name}, "
            "so it cannot take stock from the web store "
            f"(listing {', '.join(f'#{listing_id}' for listing_id in growing)}).",
        )


#: `revise_order`'s `record`: queues one history row for the save in hand,
#: given the kind of change, then the listing, the old value and the new.
_Record = Callable[..., None]

#: A line whose shares `revise_order` must bring into agreement with its
#: money once the save's inserts are flushed: the line, its listing, the
#: line's money, and `_sync_shares`' `new_line`.
_ToSync = list[tuple[SalesOrderItem, Listing, Decimal, bool]]


def _requantify_and_reprice(
    existing: SalesOrderItem,
    line: Line,
    listing: Listing,
    delta: int,
    *,
    record: _Record,
    to_sync: _ToSync,
) -> None:
    """Give a line the order keeps its wanted quantity and price.

    Each difference is recorded and written, and a line whose money moved is
    queued for its shares to follow. A line with no `unit_price` keeps the
    price it was bought at.
    """
    money_changed = False
    if delta:
        record(
            SalesOrderChangeKind.quantity,
            listing.id,
            str(existing.quantity),
            str(line.quantity),
        )
        existing.quantity = line.quantity
        money_changed = True
    if line.unit_price is not None and line.unit_price != existing.unit_price:
        record(
            SalesOrderChangeKind.unit_price,
            listing.id,
            money(existing.unit_price),
            money(line.unit_price),
        )
        existing.unit_price = line.unit_price
        money_changed = True
    if money_changed:
        to_sync.append(
            (existing, listing, existing.unit_price * existing.quantity, False)
        )


def _revise_line(
    db: Session,
    order: SalesOrder,
    listing: Listing,
    delta: int,
    existing: SalesOrderItem | None,
    line: Line | None,
    *,
    record: _Record,
    to_sync: _ToSync,
    sold_lots: list[Listing],
) -> None:
    """Bring one listing's line on the order to what is wanted of it.

    `existing` is the line the order has for this listing and `line` the one
    it should have; either may be None, for a line being added or removed.
    Moves the listing's stock by `delta`, then adds, removes or changes the
    line, recording each difference. A lot listing bought outright by the
    move is noted in `sold_lots`.
    """
    added: tuple[SalesOrderItem, Decimal] | None = None
    if existing is None and line is not None:
        price = listing.price if line.unit_price is None else line.unit_price
        # The snapshot before the stock change, as in `place_order`:
        # the item as it was offered, not as this line's sale left it.
        added = (_line(db, listing, line.quantity, price), price)
    if delta:
        before = listing.quantity_available
        listing.quantity_available -= delta
        _after_stock_change(db, listing, before)
        if _lot_sold_out(listing, before):
            sold_lots.append(listing)
    if added is not None and line is not None:
        new_item, price = added
        order.items.append(new_item)
        to_sync.append((new_item, listing, price * line.quantity, True))
        record(
            SalesOrderChangeKind.line_added,
            listing.id,
            after=f"{line.quantity} @ {money(price)}",
        )
    elif existing is not None and line is None:
        order.items.remove(existing)
        record(
            SalesOrderChangeKind.line_removed,
            listing.id,
            before=f"{existing.quantity} @ {money(existing.unit_price)}",
        )
    elif existing is not None and line is not None:
        _requantify_and_reprice(
            existing, line, listing, delta, record=record, to_sync=to_sync
        )


def revise_order(
    db: Session,
    order: SalesOrder,
    *,
    customer: Customer,
    lines: Sequence[Line],
    notes: str | None,
    version: int,
    by: User,
) -> bool:
    """Make an order's contents match `lines`, moving stock by the difference.

    Locks the order row first -- always before `_lock_listings` takes any of
    the sale's own rows, so every writer that takes both takes them in the
    same order -- and re-reads it with `populate_existing`, including its
    items: a concurrent
    checkout or another revision may have changed the order or the stock a
    caller read before this call. The status actually checked is read from
    that freshly locked row, never from what a caller may have read earlier.
    An order whose history ever reached packed, shipped or delivered
    (`ever_shipped`) is refused, 409, whatever its status now: its coins
    have left, and a line given back would put them on sale again.

    Every check runs before anything changes, so a refused save changes no
    line and no stock. Returns whether anything changed.

    Shipping and sales tax are priced again, from the order's stored address
    and the shop's current settings, only when the revision changes a line
    (an item, a quantity or a unit price). A revision of notes or customer
    alone keeps the stored shipping and tax, so an agreed total never moves
    because the settings did.

    An order that records a sale made on another platform takes no stock:
    adding or growing a line on it is refused, 409. So is any revision of an
    order with a PayPal payment still `created`, "Checkout in progress":
    PayPal holds the total the buyer approved.

    A line added here that buys a lot listing outright ends it as sold, the
    same as a checkout does (`_settle_sold_lots`). A line **removed** whose
    listing has already ended is refused instead, because its stock has
    nowhere to go back to -- the same refusal, for the same reason, that
    `routers.orders` makes when such an order is canceled.
    """
    order = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order.id)
        .options(selectinload(SalesOrder.items))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    # Captured once, up front: after a flush fails below, every instance in
    # the session is expired, and reading an ORM attribute -- even a plain
    # id -- issues a SELECT that raises `PendingRollbackError` instead of
    # returning the cached value, because the transaction is awaiting
    # rollback. Every message built after mutations begin uses this plain
    # int, never `order.id`.
    order_id = order.id

    locked_status = _order_status_code(db, order)
    if locked_status not in EDITABLE_STATUSES:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Order #{order_id} is {locked_status}; only pending or paid orders "
            "can be changed.",
        )
    # Asked of the history, not the status: an order set back to `pending`
    # or `paid` after it went out still has its coins in the post, and a
    # shrunk or removed line would put them back on sale.
    if ever_shipped(db, order_id):
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Order #{order_id} has been packed or sent, so it can no longer be "
            "revised: its coins have left.",
        )
    if version != order.version:
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Order #{order_id} was changed by someone else (you have version "
            f"{version}, current is {order.version}). Reload and reapply your changes.",
        )
    # PayPal was asked for the total as it stood at checkout; a new total now
    # would be charged the old one.
    in_checkout = db.scalar(
        select(Payment.id)
        .where(
            Payment.sales_order_id == order_id,
            Payment.status == PaymentStatus.created,
        )
        .limit(1)
    )
    if in_checkout is not None:
        _refuse(db, status.HTTP_409_CONFLICT, "Checkout in progress")

    current = {item.listing_id: item for item in order.items}
    desired = {line.listing_id: line for line in lines}
    ids = set(current) | set(desired)

    _refuse_stock_for_an_outside_sale(db, order, order_id, current, desired)

    changes: list[SalesOrderChange] = []
    try:
        listings = _lock_listings(db, ids)
        deltas = _revision_deltas(db, listings, current, desired)

        stamp = utcnow()

        def record(
            kind: SalesOrderChangeKind,
            listing_id: int | None = None,
            before: str | None = None,
            after: str | None = None,
        ) -> None:
            """Queue one history row for this save."""
            changes.append(
                _change(
                    order_id,
                    by,
                    kind,
                    at=stamp,
                    listing_id=listing_id,
                    before=before,
                    after=after,
                )
            )

        old_total = order.total_amount
        # Lines to bring into money-agreement with their shares, once this
        # loop's mutations are flushed: a new line has no share yet, and a
        # modified one's existing share now disagrees with its new
        # quantity or price. Deferred rather than synced inline, because a
        # new line's id -- which its share needs -- does not exist until it
        # is flushed, and one flush after the loop serves every line.
        # The fourth element is `_sync_shares`' `new_line`: true for a line
        # this save created, which provably has no share yet, false for one
        # whose existing share has to be found and moved.
        to_sync: list[tuple[SalesOrderItem, Listing, Decimal, bool]] = []
        # As in `place_order`: a revision that adds a lot line buys that lot
        # outright, and the lot has to end sold rather than stay offered
        # (`_settle_sold_lots`). No venue test here, because the checks above
        # already refuse to add stock from a listing that is not the shop's.
        sold_lots: list[Listing] = []
        for listing_id in sorted(ids):
            _revise_line(
                db,
                order,
                listings[listing_id],
                deltas[listing_id],
                current.get(listing_id),
                desired.get(listing_id),
                record=record,
                to_sync=to_sync,
                sold_lots=sold_lots,
            )

        address_changed = False
        if customer.id != order.customer_id:
            record(
                SalesOrderChangeKind.customer,
                None,
                _numbered(order.customer),
                _numbered(customer),
            )
            order.customer = customer
            # The address belongs to the customer it was entered for: the
            # new customer's own replaces it, and the previous customer's is
            # never left on an order someone else can read. Only a store
            # order is shipped; an outside sale carries none.
            if order.sales_venue_id == store_venue_id(db):
                new_address = us_ship_to(db, customer)
                new_address_id = None if new_address is None else new_address.id
                address_changed = new_address_id != order.shipping_address_id
                order.shipping_address_id = new_address_id
        if (notes or None) != (order.notes or None):
            record(SalesOrderChangeKind.notes, None, order.notes, notes)
            order.notes = notes

        new_subtotal = sum(
            (item.unit_price * item.quantity for item in order.items), Decimal("0.00")
        )
        # The total is the lines plus shipping and tax
        # (`ck_sales_order_total_is_sum`). An order shipped to an address is
        # priced again from its new lines -- the insurance follows
        # their value and the tax the taxable ones. One with no address
        # (an old order, an outside sale, a console order) keeps what it was
        # charged, and an edit moves only the lines. Agreed figures never move
        # when the shop's settings change, so a revision that changes no line
        # (notes, customer) keeps the stored shipping and tax exactly.
        # A different shipping address (the new customer's) reprices too.
        reprice = address_changed or any(c.change in _LINE_CHANGES for c in changes)
        ship_to = (
            db.get(Address, order.shipping_address_id)
            if order.shipping_address_id is not None and reprice
            else None
        )
        if ship_to is None and address_changed:
            # Reassigned to someone with nothing to ship to: the previous
            # customer's shipping and tax go with their address.
            unshipped = uncharged(new_subtotal)
            new_shipping, new_tax = unshipped.shipping, unshipped.tax
            new_insurance = unshipped.insurance
        elif ship_to is None:
            new_shipping, new_tax = order.shipping_amount, order.tax_amount
            new_insurance = order.insurance_amount
        else:
            repriced = totals_for(
                db,
                [
                    (listings[item.listing_id], item.unit_price * item.quantity)
                    for item in order.items
                ],
                ship_to.region,
            )
            new_subtotal = repriced.subtotal
            new_shipping, new_tax = repriced.shipping, repriced.tax
            new_insurance = repriced.insurance
        new_total = new_subtotal + new_shipping + new_tax
        if new_total != old_total:
            record(SalesOrderChangeKind.total, None, money(old_total), money(new_total))
            order.subtotal_amount = new_subtotal
            order.shipping_amount = new_shipping
            order.insurance_amount = new_insurance
            order.tax_amount = new_tax
            order.total_amount = new_total

        if changes:
            # A line-only edit leaves the order row untouched, and the version
            # only moves when that row is updated -- so touch it.
            order.updated_at = stamp
            db.add_all(changes)
            # Flushed before `_sync_shares`: a new line in `to_sync` has no
            # id until this INSERT runs, and `SalesOrderItemShare.
            # sales_order_item_id` is NOT NULL. Explicit, matching
            # `place_order` -- production runs with autoflush disabled.
            db.flush()
            for synced_line, synced_listing, amount, is_new in to_sync:
                _sync_shares(db, synced_line, synced_listing, amount, new_line=is_new)
            # After the shares, and after a flush, for the two reasons
            # `place_order` gives at the same point.
            db.flush()
            _settle_sold_lots(db, sold_lots)
            # A revision that takes a listing's last unit ends its offers,
            # as a sale does (`place_order`).
            _end_offers_on_sold_out(
                db,
                [
                    listings[listing_id]
                    for listing_id in sorted(ids)
                    if deltas[listing_id] > 0
                    and listings[listing_id].quantity_available == 0
                ],
            )
    except StaleDataError:
        # **Defense in depth, not a live path.** Every version-tracked row
        # this function writes -- `sales_order`, `listing`, `inventory_item`,
        # `sales_lot` -- was locked and re-read first: the order row above,
        # and the rest through `_lock_listings` and so
        # `offering_writes.lock_for_sale`, which locks and re-reads every
        # item `_after_stock_change` writes. So a concurrent edit to a coin
        # does not refuse a revision
        # (`test_a_concurrently_edited_item_no_longer_refuses_a_revision`,
        # `tests/test_order_revision_race.py`).
        # `test_a_stale_data_error_inside_revise_order_is_a_409_not_a_500`,
        # in the same file, covers the clause itself by forcing the failure
        # from a patched flush -- so "defense in depth" does not mean
        # "unexercised": make this clause re-raise and that test goes red.
        #
        # If it is ever reached, it must surface the way the version check
        # above does rather than as an unhandled 500 -- using `order_id`, not
        # `order.id`: every instance in the session is expired once the flush
        # has failed, and reading an attribute off one issues a SELECT that
        # raises `PendingRollbackError` instead of the value.
        _refuse(
            db,
            status.HTTP_409_CONFLICT,
            f"Order #{order_id} or one of its items was changed while saving. "
            "Reload and retry.",
        )
    return bool(changes)


def record_status_change(
    db: Session, order: SalesOrder, before: str, after: str, by: User | None
) -> None:
    """Write a `status` history row when the status actually changed."""
    if before == after:
        return
    db.add(
        _change(order.id, by, SalesOrderChangeKind.status, before=before, after=after)
    )


def return_stock(db: Session, order: SalesOrder) -> None:
    """Add each line's quantity back to its listing.

    Takes the order's rows the same way `place_order` and `revise_order` do,
    through `_lock_listings` and so through `offering_writes.lock_for_sale`
    -- lot rows, then items, then listings, each FOR UPDATE in id order and
    re-read -- so this cannot deadlock against a concurrent checkout, a
    revision, or an offer touching the same coins. The caller locks and
    re-reads `order` itself first, before calling this, the same order-first
    sequence `revise_order` uses.
    """
    listings = _lock_listings(db, {item.listing_id for item in order.items})
    for item in sorted(order.items, key=lambda item: item.listing_id):
        listing = listings[item.listing_id]
        before = listing.quantity_available
        listing.quantity_available += item.quantity
        _after_stock_change(db, listing, before)


def flag_attention(db: Session, order: SalesOrder, text: str, by: User | None) -> None:
    """Set why the owner must look at the order, with an `attention` history row.

    The same text again changes nothing and writes no row.
    """
    if order.attention == text:
        return
    db.add(
        _change(
            order.id,
            by,
            SalesOrderChangeKind.attention,
            before=order.attention,
            after=text,
        )
    )
    order.attention = text


def clear_attention(db: Session, order: SalesOrder, by: User | None) -> None:
    """Mark the order's attention note handled, with a row from the text to none.

    An order with no note changes nothing and writes no row.
    """
    if order.attention is None:
        return
    db.add(
        _change(
            order.id,
            by,
            SalesOrderChangeKind.attention,
            before=order.attention,
            after=None,
        )
    )
    order.attention = None


def _latest_refund_row(db: Session, order_id: int) -> tuple[int, str | None] | None:
    """The id and from-status of the newest history row that made it `refunded`."""
    row = db.execute(
        select(SalesOrderChange.id, SalesOrderChange.from_value)
        .where(
            SalesOrderChange.sales_order_id == order_id,
            SalesOrderChange.change == SalesOrderChangeKind.status,
            SalesOrderChange.to_value == "refunded",
        )
        .order_by(SalesOrderChange.id.desc())
        .limit(1)
    ).one_or_none()
    return None if row is None else (row.id, row.from_value)


def _refund_returned_stock(db: Session, order_id: int) -> bool:
    """Whether this order's refund put its stock back, read from its history.

    The status row that made it `refunded` names what it was refunded from:
    an unshipped status, on an order that had never shipped by then, means
    the stock came back (`change_status`) -- unless that refund kept it. A
    refund that would have returned stock but did not (`keep_stock`, a
    refund made on PayPal's site) is followed in the history by a
    `STOCK_KEPT_ATTENTION` row, which `change_status` writes in the same
    flush as the status row (`refund_kept_stock`). The record is in the
    history rather than inferred from the refunds, so it says what
    `change_status` did, whoever asked it to. Such an order still holds its
    stock and may be moved on: shipped, or canceled, which returns it.
    An order with no such row -- written before the history was, or
    refunded after shipping -- returned nothing.
    """
    refund = _latest_refund_row(db, order_id)
    if refund is None:
        return False
    refund_id, refunded_from = refund
    return (
        refunded_from not in NO_STOCK_RETURN_STATUSES
        and not ever_shipped(db, order_id, before=refund_id)
        and not refund_kept_stock(db, order_id)
    )


def stock_would_return(
    db: Session, order_id: int, previous: str, new_status: str
) -> bool:
    """Whether moving the order from `previous` to `new_status` returns its stock.

    A cancel or a refund of an order that never shipped, from a status still
    holding the stock -- or a cancel of an order whose refund kept the stock
    (`refund_kept_stock`). `change_status` asks this, and `keep_stock` then
    decides whether it happens; `orders_holding_stock` asks the same of
    every order on a listing.
    """
    if new_status not in STOCK_RETURNING_STATUSES or ever_shipped(db, order_id):
        return False
    if previous not in NO_STOCK_RETURN_STATUSES:
        return True
    return (
        previous == "refunded"
        and new_status == "canceled"
        and refund_kept_stock(db, order_id)
    )


def _no_stock_to_return(db: Session, order: SalesOrder) -> str | None:
    """Why this order's stock could not be put back, or None when it can.

    Two shapes, one consequence, and the consequence is what the rule is
    about. `return_stock` adds each line's quantity back to its listing, and
    `order_writes._after_stock_change` moves the items off `sold` only when
    that listing is still active. Add stock back to a listing that has
    **ended** and neither happens: the listing carries phantom stock, the
    items stay `sold`, and `offering_writes._refuse_sold` then refuses to
    offer them ever again. The console has no remedy for either, which is why
    the transition is refused rather than half-performed.

    The first shape is a sale recorded from an outside platform:
    `sales_writes.record_sale` ended its listing when it recorded the sale.
    The second is a **lot** bought in the shop: `order_writes.place_order`
    ends that listing too, because a lot must end `sold` with its members
    released rather than stay `offered` for ever. The second shape is reached
    by the most ordinary path there is -- buy a lot, cancel the order -- so it is asked
    about by listing status rather than left to the venue test, which a store
    order passes. An ended **item** listing is refused the same way, and its
    message leaves the lot explanation out: `routers.offers.end_listing`
    refuses to end one under such an order, so this answers for one ended
    some other way.

    Venue first, so an outside order keeps the message naming its platform:
    its listing is ended too, and the platform is the more useful news.

    Asked only of a cancellation that would really return stock: see the call
    site, which shares `return_stock`'s own `NO_STOCK_RETURN_STATUSES` condition.

    `paused` is deliberately not asked about. A listing whose stock an order
    holds cannot become paused afterwards -- pausing happens when the item is
    offered elsewhere, and `offering_writes._refuse_sold` refuses to offer a
    sold item -- so the only unactive status reachable here is `ended`.
    """
    if order.sales_venue_id != store_venue_id(db):
        venue = db.get(SalesVenue, order.sales_venue_id)
        return (
            f"records a sale on {venue.name if venue else 'another platform'}, "
            "whose listing was ended by the sale"
        )
    ended = db.execute(
        select(Listing.id, Listing.sales_lot_id)
        .where(
            Listing.id.in_([item.listing_id for item in order.items]),
            Listing.status == ListingStatus.ended,
        )
        .order_by(Listing.id)
    ).all()
    if ended:
        listings = ", ".join(f"#{row.id}" for row in ended)
        # The lot explanation only where a lot is among them: an item
        # listing that ended was withdrawn, not sold as a group.
        why = (
            " -- a lot is sold as one group and its listing ends with the sale"
            if any(row.sales_lot_id is not None for row in ended)
            else ""
        )
        return (
            f"holds listing {listings}, which has ended{why}, so its stock "
            "cannot be put back on sale"
        )
    return None


def change_status(
    db: Session,
    order_id: int,
    new_status: str,
    by: User | None,
    *,
    version: int | None = None,
    from_paypal: bool = False,
    keep_stock: bool = False,
) -> SalesOrder:
    """Move an order to `new_status`; an unshipped cancel or refund returns stock.

    Every status move goes through here: the console's dropdown
    (`routers.orders.update_order_status`) and, for a captured payment, the
    PayPal flows. `by` is the user who made the move; None is PayPal or the
    system, and the history row then names nobody.

    An **unshipped** order whose listing has already ended cannot be
    canceled or refunded -- a sale recorded from an outside platform, or a
    lot bought in the shop -- because there is nothing to return the stock to
    (`_no_stock_to_return`). Once it has shipped, either returns no stock and
    so strands nothing -- and "has shipped" is read from its history
    (`ever_shipped`), so setting the status back does not change the
    answer. An order refunded before it shipped, like a canceled
    one, cannot be moved on: its stock is back on sale.

    Locks and re-reads the `sales_order` row -- order first, listings second
    (inside `return_stock`), the same sequence `revise_order` uses -- so the
    two routes can never deadlock waiting on each other's locks. A `version`
    sent must be the locked row's, or the change is a 409; None (a system
    move) skips that check.

    An order with a captured payment is moved to `paid` or `refunded` only
    by PayPal's own flows (`from_paypal`), and canceled only once it is
    refunded in full. One whose capture PayPal holds as PENDING
    (`pending_capture_order_ids`) is not canceled by hand at all, 409.
    `keep_stock` makes a move that would return stock return none: a
    refund made on PayPal's site. That move flags the order
    `STOCK_KEPT_ATTENTION`, with its history row, and the order may then
    be moved on: shipped, or canceled, which returns the stock then.

    Commits on success. A refusal raises HTTPException without rolling
    back, so the caller rolls back.
    """
    order = db.execute(
        select(SalesOrder)
        .where(SalesOrder.id == order_id)
        .options(selectinload(SalesOrder.items))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    order = found_or_404(order, ORDER_NOT_FOUND)
    # Compared on the freshly locked row: a status chosen from a page read
    # before someone else moved the order on would otherwise be applied over
    # a change its chooser never saw -- a shipped order canceled for good.
    # A system move sends no version: it acts on the order as it stands.
    if version is not None and version != order.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order #{order_id} was changed by someone else (you have "
            f"version {version}, current is {order.version}). Reload and "
            "choose again.",
        )

    previous = _order_status_code(db, order)
    # An order PayPal took the money for is moved by PayPal's own word: its
    # capture and its refunds say `paid` and `refunded`, so setting either by
    # hand would make the status disagree with the money. A cancellation
    # sends the buyer's money nowhere, so it waits for the refund -- unless
    # every captured payment has already been refunded in full.
    if not from_paypal:
        captured = _captured_payments(db, order_id)
        if captured and new_status in {"paid", "refunded"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Paid through PayPal: use Refund",
            )
        if (
            captured
            and new_status == "canceled"
            and any(p.refundable > 0 for p in captured)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Paid through PayPal: refund it instead",
            )
        # PayPal may still take money it holds as PENDING: a cancel now
        # would put goods back on sale that the buyer has paid for.
        if new_status == "canceled" and pending_capture_order_ids(db, [order_id]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Payment pending at PayPal; wait for it to clear or fail",
            )

    # Canceling or refunding an order that has not shipped returns its stock
    # to the catalog; a shipped order's goods have left, so either moves no
    # stock. Re-sending `canceled` on an
    # already-canceled order is a no-op. Shipped is asked of the order's
    # history as well as its status: one walked back from `shipped` to
    # `pending` is still an order whose coins have left.
    would_return = stock_would_return(db, order_id, previous, new_status)
    returns_stock = would_return and not keep_stock
    # An order whose stock cannot be put back cannot be canceled here --
    # `_no_stock_to_return` says which shape it is and why, and is where the
    # whole argument lives. Refusing the transition is the only option that
    # leaves nothing stranded; undoing such a sale needs a path that re-offers
    # what it sold, which nothing has yet.
    #
    # Asked only when this cancellation returns stock -- `returns_stock`,
    # the condition `return_stock` is called under below -- because nothing
    # can be stranded by a call that moves no stock: a shipped order is
    # cancelable whatever state its listing is in.
    if returns_stock:
        blocked = _no_stock_to_return(db, order)
        if blocked is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Order #{order_id} {blocked}. It cannot be {new_status} here.",
            )
    # Canceling an unshipped order put its stock back on sale. Moving it on
    # again would leave an order standing on stock already offered to the next
    # buyer -- the same coins sold twice. Re-sending "canceled" stays harmless.
    if previous == "canceled" and new_status != "canceled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order #{order_id} is canceled and its stock has been "
            "returned. Place a new order instead.",
        )
    # The same for a refund that returned the stock. Canceling it after is
    # harmless -- `refunded` returns nothing more -- and a refund recorded
    # after shipping moved no stock, so it may still be moved on.
    if (
        previous == "refunded"
        and new_status not in STOCK_RETURNING_STATUSES
        and _refund_returned_stock(db, order_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Order #{order_id} was refunded before it shipped and its "
            "stock has been returned. Place a new order instead.",
        )

    # The status write, its history row and (on a cancellation) returning
    # stock all sit inside `committing`, whose `StaleDataError` clause turns
    # a moved version into the 409 below. `return_stock` writes
    # `InventoryItem.disposition`, which carries its own version column, and
    # a session that autoflushes sends that write at the next query inside
    # the block rather than at `db.commit()` -- the application's session
    # does not (`app/database.py`), the test suite's does -- so the whole
    # block is covered, not only the commit. `return_stock` takes its rows
    # through `order_writes._lock_listings` and so through
    # `offering_writes.lock_for_sale`, which locks and re-reads every item it
    # will write, so this is defense in depth
    # (`test_a_concurrently_edited_item_no_longer_refuses_a_cancellation`).
    # The clause itself is still covered, by
    # `test_a_stale_data_error_inside_a_cancellation_is_a_409_not_a_500`,
    # which forces the failure from a patched flush inside this block: make
    # that clause re-raise and that test goes red.
    # `order_id` (the path parameter), not `order.id`, appears in every
    # message below: once a flush has failed, every instance in the session
    # is expired, and reading an attribute off one issues a SELECT that
    # raises `PendingRollbackError` instead of the value.
    with committing(
        db,
        f"Order #{order_id} or one of its items was changed while saving. "
        "Reload and retry.",
    ):
        order.sales_order_status_id = require_code(
            db, SalesOrderStatus, new_status, "status"
        )
        record_status_change(db, order, previous, new_status, by)
        if would_return and keep_stock:
            # Written after the status row, unconditionally, even when the
            # attention already reads so: `refund_kept_stock` reads this
            # row as the record that this refund kept the stock.
            db.add(
                _change(
                    order_id,
                    by,
                    SalesOrderChangeKind.attention,
                    before=order.attention,
                    after=STOCK_KEPT_ATTENTION,
                )
            )
            order.attention = STOCK_KEPT_ATTENTION

        if returns_stock:
            return_stock(db, order)
    return order


def _captured_payments(db: Session, order_id: int) -> list[Payment]:
    """The order's payments that PayPal has captured."""
    return list(
        db.scalars(
            select(Payment).where(
                Payment.sales_order_id == order_id,
                Payment.status == PaymentStatus.captured,
            )
        ).all()
    )


def pending_capture_order_ids(db: Session, order_ids: Sequence[int]) -> set[int]:
    """Which of these orders have a capture PayPal holds as PENDING.

    That is a payment still `created` whose `capture_pending_at` is set.
    """
    if not order_ids:
        return set()
    return set(
        db.scalars(
            select(Payment.sales_order_id).where(
                Payment.sales_order_id.in_(list(order_ids)),
                Payment.status == PaymentStatus.created,
                Payment.capture_pending_at.is_not(None),
            )
        )
    )


def captured_order_ids(db: Session, order_ids: Sequence[int]) -> set[int]:
    """Which of these orders have a captured payment."""
    if not order_ids:
        return set()
    return set(
        db.scalars(
            select(Payment.sales_order_id).where(
                Payment.sales_order_id.in_(list(order_ids)),
                Payment.status == PaymentStatus.captured,
            )
        )
    )


_KIND_LABELS = {"paypal": "PayPal", "venmo": "Venmo", "card": "Card"}


def paid_with_by_order(db: Session, order_ids: Sequence[int]) -> dict[int, str]:
    """What each captured order was paid with, by order id.

    The captured payment's display hint ("Visa ending 4242", a PayPal email)
    when PayPal named one, else the kind's name. Orders with no captured
    payment are left out.
    """
    if not order_ids:
        return {}
    rows = db.execute(
        select(Payment.sales_order_id, Payment.method, Payment.display_hint)
        .where(
            Payment.sales_order_id.in_(list(order_ids)),
            Payment.status == PaymentStatus.captured,
        )
        .order_by(Payment.id)
    ).all()
    return {
        order_id: hint or _KIND_LABELS.get(method.value if method else "", "PayPal")
        for order_id, method, hint in rows
    }


def has_capture(db: Session, order_id: int) -> bool:
    """Whether PayPal has captured a payment for this order."""
    return order_id in captured_order_ids(db, [order_id])


def payment_adjustment_due(
    status_code: str, changes: Sequence[SalesOrderChange]
) -> bool:
    """Whether a paid order's total changed after it was marked paid."""
    if status_code != "paid":
        return False
    paid = [
        c.id
        for c in changes
        if c.change is SalesOrderChangeKind.status and c.to_value == "paid"
    ]
    if not paid:
        return False
    return any(
        c.change is SalesOrderChangeKind.total and c.id > max(paid) for c in changes
    )
