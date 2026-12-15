# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The negotiation rules of a buyer's offer: who may offer, turns, caps, clocks.

Acceptance itself (the order and the charge) is not exercised here: every
test installs `buyer_offers.mark_accepted` as `accept_hook`, which only marks
the offer accepted. `test_buyer_offer_accept.py` tests the acceptance.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from app import buyer_offers
from app.account_state import add_shipping_address
from app.buyer_offers import OfferRefused
from app.config import settings
from app.models import (
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    Customer,
    InventoryItem,
    Listing,
    ListingFormat,
    OutboundMail,
    PaymentMethodKind,
    SalesVenue,
    SavedPaymentMethod,
    User,
    UserRole,
)
from app.models.base import utcnow
from app.order_writes import customer_for_user
from app.schemas import ShipToIn
from app.security import hash_password
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import build_listing

OWNER_EMAIL = "owner@example.com"
BUYER_EMAIL = "customer@example.com"
D = Decimal


@pytest.fixture(autouse=True)
def _owner_is_mailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner has a mail address, so the owner's notices are queued."""
    monkeypatch.setattr(settings, "shop_owner_email", OWNER_EMAIL)


@pytest.fixture(autouse=True)
def _acceptance_only_marks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Accepting only marks the offer: no order, no charge, no commit."""
    monkeypatch.setattr(buyer_offers, "accept_hook", buyer_offers.mark_accepted)


def _default_method(db: Session, customer: Customer, *, default: bool = True) -> None:
    """Give the customer a saved method, the default one unless told otherwise."""
    db.add(
        SavedPaymentMethod(
            customer_id=customer.id,
            paypal_token_id=f"TOK-{customer.id}-{default}",
            kind=PaymentMethodKind.card,
            display_hint="Visa ending 4242",
            is_default=default,
        )
    )
    db.flush()


@pytest.fixture
def buyer(db: Session, customer_user: User) -> User:
    """A verified, complete buyer with a US address and a default saved method."""
    _default_method(db, customer_for_user(db, customer_user))
    return customer_user


@pytest.fixture
def owner(admin_user: User) -> User:
    """The shop owner's console login."""
    return admin_user


def _offerable(db: Session, **overrides: object) -> Listing:
    """A store listing at 100.00 that takes offers, with a minimum of 80.00."""
    values: dict[str, object] = {
        "price": D("100.00"),
        "minimum_offer": D("80.00"),
        "accepts_offers": True,
        "quantity_available": 1,
        "title": "1881-S Morgan Dollar",
        # Named by its title alone: no description to head it instead.
        "description": "",
    }
    values.update(overrides)
    return build_listing(db, **values)


@pytest.fixture
def listing(db: Session) -> Listing:
    """The listing every test makes its offers on."""
    return _offerable(db)


def _mails(db: Session, to: str) -> list[OutboundMail]:
    """The mail queued to one address, oldest first."""
    return list(
        db.scalars(
            select(OutboundMail)
            .where(OutboundMail.to_address == to)
            .order_by(OutboundMail.id)
        )
    )


def _offer(
    db: Session, buyer: User, listing: Listing, amount: str, now: datetime
) -> BuyerOffer:
    """Make an offer at `amount`, sending the total the quote shows."""
    quoted = buyer_offers.quote(db, buyer, listing.id, D(amount))
    return buyer_offers.make_offer(
        db, buyer, listing.id, D(amount), quoted.total, now=now
    )


def test_offer_below_minimum_waits_for_owner(
    db: Session, buyer: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)

    assert offer.status is BuyerOfferStatus.open
    assert len(offer.steps) == 1
    step = offer.steps[0]
    assert step.from_owner is False
    assert (step.amount, step.subtotal, step.shipping, step.tax, step.total) == (
        D("70.00"),
        D("70.00"),
        D("0.00"),
        D("0.00"),
        D("70.00"),
    )
    assert step.shipping_address_id is not None
    assert step.made_by_id == buyer.id
    assert step.expires_at == now + timedelta(hours=buyer_offers.STEP_HOURS)
    assert buyer_offers.waiting_on_owner(offer)
    [notice] = _mails(db, OWNER_EMAIL)
    assert "1881-S Morgan Dollar" in notice.subject + notice.body
    assert "$70.00" in notice.body
    assert "48 hours" in notice.body
    assert "/management/buyer-offers" in notice.body


def test_step_figures_carry_shipping_and_tax(
    db: Session, buyer: User, listing: Listing, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "shop_shipping_flat", D("5.00"))
    monkeypatch.setattr(settings, "shop_tax_state", "NY")
    monkeypatch.setattr(settings, "shop_tax_rate", D("0.10"))

    quoted = buyer_offers.quote(db, buyer, listing.id, D("70.00"))
    offer = buyer_offers.make_offer(
        db, buyer, listing.id, D("70.00"), quoted.total, now=utcnow()
    )

    step = offer.steps[0]
    assert (step.subtotal, step.shipping, step.tax, step.total) == (
        quoted.subtotal,
        quoted.shipping,
        quoted.tax,
        quoted.total,
    )
    assert step.shipping > 0
    assert step.total > step.amount


def test_expected_total_must_match(db: Session, buyer: User, listing: Listing) -> None:
    with pytest.raises(OfferRefused) as refused:
        buyer_offers.make_offer(
            db, buyer, listing.id, D("70.00"), D("71.00"), now=utcnow()
        )
    assert refused.value.status == 409
    assert refused.value.detail == "The total has changed to 70.00; review your offer"


def test_offer_at_minimum_is_accepted_at_once(
    db: Session, buyer: User, listing: Listing, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, User | None]] = []
    default_hook = buyer_offers.accept_hook

    def recording(
        session: Session, offer: BuyerOffer, by: User | None, now: datetime
    ) -> None:
        """Record the call, then do what the default does."""
        calls.append((offer.id, by))
        default_hook(session, offer, by, now)

    monkeypatch.setattr(buyer_offers, "accept_hook", recording)

    offer = _offer(db, buyer, listing, "80.00", utcnow())

    assert calls == [(offer.id, None)]
    assert offer.status is BuyerOfferStatus.accepted
    assert offer.ended_at is not None


def test_offer_at_price_in_effect_is_refused(db: Session, buyer: User) -> None:
    on_sale = _offerable(db, discount_price=D("90.00"))

    with pytest.raises(OfferRefused) as refused:
        _offer(db, buyer, on_sale, "90.00", utcnow())
    assert refused.value.status == 422
    assert refused.value.detail == "Offer less than the price, or buy it now"

    offer = _offer(db, buyer, on_sale, "89.99", utcnow())
    assert offer.steps[0].amount == D("89.99")


def test_caps(db: Session, buyer: User, owner: User, listing: Listing) -> None:
    now = utcnow()
    first = _offer(db, buyer, listing, "50.00", now)
    with pytest.raises(OfferRefused) as second_open:
        _offer(db, buyer, listing, "51.00", now)
    assert (second_open.value.status, second_open.value.detail) == (
        409,
        "You already have an open offer on this item",
    )

    buyer_offers.decline(db, first.id, by_owner=True, user=owner, now=now)
    second = _offer(db, buyer, listing, "52.00", now)
    buyer_offers.withdraw(db, second.id, user=buyer, now=now)
    third = _offer(db, buyer, listing, "53.00", now)
    buyer_offers.decline(db, third.id, by_owner=True, user=owner, now=now)
    with pytest.raises(OfferRefused) as fourth:
        _offer(db, buyer, listing, "54.00", now)
    assert (fourth.value.status, fourth.value.detail) == (
        409,
        "You have made 3 offers on this item",
    )


def test_five_steps_from_each_side(db: Session, buyer: User, owner: User) -> None:
    roomy = _offerable(db, minimum_offer=None)
    now = utcnow()
    offer = _offer(db, buyer, roomy, "50.00", now)
    for turn in range(4):
        buyer_offers.counter(
            db, offer.id, D(99 - turn), by_owner=True, user=owner, now=now
        )
        buyer_offers.counter(
            db, offer.id, D(51 + turn), by_owner=False, user=buyer, now=now
        )
    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)
    assert sum(not step.from_owner for step in offer.steps) == 5

    with pytest.raises(OfferRefused) as sixth:
        buyer_offers.counter(
            db, offer.id, D("60.00"), by_owner=False, user=buyer, now=now
        )
    assert (sixth.value.status, sixth.value.detail) == (
        409,
        "No more counters on this offer",
    )


def test_counter_must_move_toward(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)

    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)
    assert offer.steps[-1].amount == D("95.00")
    assert not buyer_offers.waiting_on_owner(offer)
    # The buyer was mailed the counter, with the store's link.
    [counter_mail] = _mails(db, BUYER_EMAIL)
    assert "$95.00" in counter_mail.body
    assert "/offers" in counter_mail.body

    for amount in ("69.00", "96.00", "95.00", "70.00"):
        with pytest.raises(OfferRefused) as buyer_refused:
            buyer_offers.counter(
                db, offer.id, D(amount), by_owner=False, user=buyer, now=now
            )
        assert buyer_refused.value.status == 422
        assert amount in buyer_refused.value.detail
    assert "70.00" in _refusal(db, offer, "69.00", buyer, by_owner=False).detail
    assert "95.00" in _refusal(db, offer, "96.00", buyer, by_owner=False).detail

    buyer_offers.counter(db, offer.id, D("75.00"), by_owner=False, user=buyer, now=now)
    for amount in ("96.00", "95.00", "75.00", "74.00"):
        with pytest.raises(OfferRefused) as owner_refused:
            buyer_offers.counter(
                db, offer.id, D(amount), by_owner=True, user=owner, now=now
            )
        assert owner_refused.value.status == 422
        assert amount in owner_refused.value.detail
    assert "95.00" in _refusal(db, offer, "96.00", owner, by_owner=True).detail
    assert "75.00" in _refusal(db, offer, "74.00", owner, by_owner=True).detail

    buyer_offers.counter(db, offer.id, D("90.00"), by_owner=True, user=owner, now=now)
    assert [step.amount for step in offer.steps] == [
        D("70.00"),
        D("95.00"),
        D("75.00"),
        D("90.00"),
    ]


def _refusal(
    db: Session, offer: BuyerOffer, amount: str, user: User, *, by_owner: bool
) -> OfferRefused:
    """The refusal a counter at `amount` meets."""
    with pytest.raises(OfferRefused) as refused:
        buyer_offers.counter(
            db, offer.id, D(amount), by_owner=by_owner, user=user, now=utcnow()
        )
    return refused.value


def test_buyer_counter_at_minimum_is_accepted(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)

    buyer_offers.counter(db, offer.id, D("85.00"), by_owner=False, user=buyer, now=now)

    assert offer.status is BuyerOfferStatus.accepted
    assert offer.steps[-1].amount == D("85.00")


def test_expired_step_cannot_be_answered(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    made = utcnow()
    offer = _offer(db, buyer, listing, "70.00", made)
    before = len(_mails(db, OWNER_EMAIL))
    late = made + timedelta(hours=buyer_offers.STEP_HOURS)

    with pytest.raises(OfferRefused) as refused:
        buyer_offers.accept(db, offer.id, by_owner=True, user=owner, now=late)

    assert (refused.value.status, refused.value.detail) == (
        409,
        "This offer has expired",
    )
    assert offer.status is BuyerOfferStatus.expired
    assert offer.ended_at is not None
    assert len(_mails(db, OWNER_EMAIL)) == before + 1
    assert len(_mails(db, BUYER_EMAIL)) == 1
    # Asked again, it stays expired and mails no one twice.
    assert buyer_offers.expire_if_due(db, offer, now=late) is False
    assert len(_mails(db, BUYER_EMAIL)) == 1


def test_only_the_refusal_that_wrote_an_expiry_keeps_its_writes(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    """`keep_writes` says which refusal the router commits: the one that expired it."""
    made = utcnow()
    offer = _offer(db, buyer, listing, "70.00", made)
    late = made + timedelta(hours=buyer_offers.STEP_HOURS)

    with pytest.raises(OfferRefused) as ended_now:
        buyer_offers.decline(db, offer.id, by_owner=True, user=owner, now=late)
    with pytest.raises(OfferRefused) as ended_before:
        buyer_offers.decline(db, offer.id, by_owner=True, user=owner, now=late)
    with pytest.raises(OfferRefused) as withdrawn_late:
        buyer_offers.withdraw(db, offer.id, user=buyer, now=late)
    other = _offer(db, buyer, _offerable(db), "70.00", made)
    with pytest.raises(OfferRefused) as not_your_turn:
        buyer_offers.accept(db, other.id, by_owner=False, user=buyer, now=made)

    assert ended_now.value.detail == buyer_offers.OFFER_EXPIRED
    assert ended_now.value.keep_writes is True
    assert ended_before.value.detail == buyer_offers.OFFER_EXPIRED
    assert ended_before.value.keep_writes is False
    assert withdrawn_late.value.keep_writes is False
    assert not_your_turn.value.keep_writes is False


def test_a_step_is_live_until_its_last_moment(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    made = utcnow()
    offer = _offer(db, buyer, listing, "70.00", made)
    just_in_time = made + timedelta(hours=buyer_offers.STEP_HOURS, microseconds=-1)

    assert buyer_offers.expire_if_due(db, offer, now=just_in_time) is False
    buyer_offers.accept(db, offer.id, by_owner=True, user=owner, now=just_in_time)
    assert offer.status is BuyerOfferStatus.accepted


def test_turns(db: Session, buyer: User, owner: User, listing: Listing) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)

    with pytest.raises(OfferRefused) as own_step:
        buyer_offers.accept(db, offer.id, by_owner=False, user=buyer, now=now)
    assert (own_step.value.status, own_step.value.detail) == (
        409,
        "This offer is waiting for the other side",
    )

    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)
    for answer in (buyer_offers.accept, buyer_offers.decline):
        with pytest.raises(OfferRefused) as owner_step:
            answer(db, offer.id, by_owner=True, user=owner, now=now)
        assert owner_step.value.detail == "This offer is waiting for the other side"
    with pytest.raises(OfferRefused) as owner_counter:
        buyer_offers.counter(
            db, offer.id, D("94.00"), by_owner=True, user=owner, now=now
        )
    assert owner_counter.value.detail == "This offer is waiting for the other side"

    buyer_offers.accept(db, offer.id, by_owner=False, user=buyer, now=now)
    assert offer.status is BuyerOfferStatus.accepted
    with pytest.raises(OfferRefused) as ended:
        buyer_offers.decline(db, offer.id, by_owner=True, user=owner, now=now)
    assert (ended.value.status, ended.value.detail) == (
        409,
        "This offer has already ended",
    )


def test_decline_ends_and_mails_both(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    before = len(_mails(db, OWNER_EMAIL))

    buyer_offers.decline(db, offer.id, by_owner=True, user=owner, now=now)

    assert offer.status is BuyerOfferStatus.declined
    assert offer.ended_at == now
    assert offer.ended_reason
    assert len(_mails(db, OWNER_EMAIL)) == before + 1
    [to_buyer] = _mails(db, BUYER_EMAIL)
    assert "1881-S Morgan Dollar" in to_buyer.subject + to_buyer.body


def test_withdraw_only_own_unanswered_step(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)

    with pytest.raises(OfferRefused) as answered:
        buyer_offers.withdraw(db, offer.id, user=buyer, now=now)
    assert answered.value.status == 409

    buyer_offers.counter(db, offer.id, D("75.00"), by_owner=False, user=buyer, now=now)
    buyer_offers.withdraw(db, offer.id, user=buyer, now=now)
    assert offer.status is BuyerOfferStatus.withdrawn
    assert offer.ended_at == now

    with pytest.raises(OfferRefused) as again:
        buyer_offers.withdraw(db, offer.id, user=buyer, now=now)
    assert again.value.detail == "This offer has already ended"


def test_another_buyers_offer_is_not_found(
    db: Session, buyer: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    stranger = User(
        email="stranger@example.com",
        full_name="Stranger",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
        email_verified_at=now,
    )
    db.add(stranger)
    db.flush()

    for attempt in (
        lambda: buyer_offers.buyer_offer_for(db, stranger, offer.id),
        lambda: buyer_offers.withdraw(db, offer.id, user=stranger, now=now),
        lambda: buyer_offers.decline(
            db, offer.id, by_owner=False, user=stranger, now=now
        ),
    ):
        with pytest.raises(OfferRefused) as refused:
            attempt()
        assert (refused.value.status, refused.value.detail) == (404, "Not found")
    assert buyer_offers.buyer_offer_for(db, buyer, offer.id) is offer


def test_incomplete_account_refused_with_the_gaps(
    db: Session, listing: Listing
) -> None:
    user = User(
        email="new@example.com",
        full_name="New Buyer",
        hashed_password=hash_password("x" * 12),
        role=UserRole.customer,
    )
    db.add(user)
    db.flush()

    with pytest.raises(OfferRefused) as refused:
        buyer_offers.make_offer(
            db, user, listing.id, D("70.00"), D("70.00"), now=utcnow()
        )

    assert refused.value.status == 409
    assert refused.value.missing == ["email_verified", "phone", "shipping_address"]


def test_blocked_buyer_refused(db: Session, buyer: User, listing: Listing) -> None:
    customer_for_user(db, buyer).blocked_at = utcnow()
    db.flush()

    with pytest.raises(OfferRefused) as refused:
        _offer(db, buyer, listing, "70.00", utcnow())

    assert (refused.value.status, refused.value.detail) == (
        403,
        "Offers to the seller are turned off for this account",
    )


def test_blocked_buyer_may_end_but_not_continue_an_offer(
    db: Session, buyer: User, owner: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    buyer_offers.counter(db, offer.id, D("95.00"), by_owner=True, user=owner, now=now)
    customer_for_user(db, buyer).blocked_at = now
    db.flush()

    for move in (
        lambda: buyer_offers.counter(
            db, offer.id, D("75.00"), by_owner=False, user=buyer, now=now
        ),
        lambda: buyer_offers.accept(db, offer.id, by_owner=False, user=buyer, now=now),
    ):
        with pytest.raises(OfferRefused) as refused:
            move()
        assert (refused.value.status, refused.value.detail) == (
            403,
            "Offers to the seller are turned off for this account",
        )
    assert offer.status is BuyerOfferStatus.open

    buyer_offers.decline(db, offer.id, by_owner=False, user=buyer, now=now)
    assert db.get_one(BuyerOffer, offer.id).status is BuyerOfferStatus.declined


def test_blocked_buyer_may_withdraw(db: Session, buyer: User, listing: Listing) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    customer_for_user(db, buyer).blocked_at = now
    db.flush()

    buyer_offers.withdraw(db, offer.id, user=buyer, now=now)

    assert offer.status is BuyerOfferStatus.withdrawn


def test_other_integrity_errors_are_not_called_a_duplicate(
    db: Session, buyer: User, listing: Listing
) -> None:
    """Only `uq_buyer_offer_open` means "already open"; any other error stays itself."""

    def no_such_customer(_mapper: object, _connection: object, row: BuyerOffer) -> None:
        """Make the insert name a customer that does not exist."""
        row.customer_id = 0

    event.listen(BuyerOffer, "before_insert", no_such_customer)
    try:
        with pytest.raises(IntegrityError, match="buyer_offer_customer_id_fkey"):
            _offer(db, buyer, listing, "70.00", utcnow())
    finally:
        event.remove(BuyerOffer, "before_insert", no_such_customer)


def test_no_default_method_refused(
    db: Session, customer_user: User, listing: Listing
) -> None:
    _default_method(db, customer_for_user(db, customer_user), default=False)

    with pytest.raises(OfferRefused) as refused:
        buyer_offers.make_offer(
            db, customer_user, listing.id, D("70.00"), D("70.00"), now=utcnow()
        )

    assert (refused.value.status, refused.value.detail) == (
        409,
        "Choose a default payment method on your Account page",
    )


def test_not_offerable_listing_is_404(
    db: Session,
    buyer: User,
    ebay_venue: SalesVenue,
    store_lot_listing: Listing,
) -> None:
    store_lot_listing.accepts_offers = True
    db.flush()
    not_offerable = [
        build_listing(
            db,
            price=D("100.00"),
            format=ListingFormat.auction,
            quantity_available=1,
        ),
        _offerable(db, sales_venue_id=ebay_venue.id),
        _offerable(db, accepts_offers=False),
        store_lot_listing,
        _offerable(db, is_active=False),
    ]

    for listing in not_offerable:
        with pytest.raises(OfferRefused) as refused:
            buyer_offers.make_offer(
                db, buyer, listing.id, D("70.00"), D("70.00"), now=utcnow()
            )
        assert (refused.value.status, refused.value.detail) == (404, "Not found")
    with pytest.raises(OfferRefused) as missing:
        buyer_offers.make_offer(db, buyer, 0, D("70.00"), D("70.00"), now=utcnow())
    assert missing.value.status == 404


def test_end_open_offers_on_declines_and_mails_both(
    db: Session, buyer: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)
    owner_before = len(_mails(db, OWNER_EMAIL))

    ended = buyer_offers.end_open_offers_on(
        db, listing.id, "The item is no longer for sale.", now=now
    )

    assert ended == 1
    assert offer.status is BuyerOfferStatus.declined
    assert offer.ended_reason == "The item is no longer for sale."
    [to_buyer] = _mails(db, BUYER_EMAIL)
    assert "The item is no longer for sale.\n" in to_buyer.body
    assert ".." not in to_buyer.body
    to_owner = _mails(db, OWNER_EMAIL)[owner_before:]
    assert [mail.body for mail in to_owner] == [
        to_buyer.body.replace("/offers", "/management/buyer-offers")
    ]
    assert buyer_offers.end_open_offers_on(db, listing.id, "again", now=now) == 0


def test_end_open_offers_on_spares_the_one_named(
    db: Session, buyer: User, listing: Listing
) -> None:
    now = utcnow()
    offer = _offer(db, buyer, listing, "70.00", now)

    ended = buyer_offers.end_open_offers_on(
        db, listing.id, "Sold", now=now, except_offer_id=offer.id
    )

    assert ended == 0
    assert offer.status is BuyerOfferStatus.open


# ---------------------------------------------------------------------------
# Two answers at once
# ---------------------------------------------------------------------------

RACE_EMAIL = "race-offer@example.com"
RACE_TITLE = "RACE offer listing"


@pytest.fixture
def race_sessions(engine: Engine) -> Iterator[sessionmaker[Session]]:
    """Real, committing sessions; removes the rows the race creates."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    with factory() as cleanup:
        customers = select(Customer.id).where(Customer.email == RACE_EMAIL)
        # `build_listing` gives the title to the item (`source_title`).
        items = select(InventoryItem.id).where(InventoryItem.source_title == RACE_TITLE)
        cleanup.query(OutboundMail).filter(
            OutboundMail.to_address.in_([OWNER_EMAIL, RACE_EMAIL])
        ).delete(synchronize_session=False)
        offers = select(BuyerOffer.id).where(BuyerOffer.customer_id.in_(customers))
        cleanup.query(BuyerOfferStep).filter(
            BuyerOfferStep.buyer_offer_id.in_(offers)
        ).delete(synchronize_session=False)
        cleanup.query(BuyerOffer).filter(BuyerOffer.customer_id.in_(customers)).delete(
            synchronize_session=False
        )
        cleanup.query(SavedPaymentMethod).filter(
            SavedPaymentMethod.customer_id.in_(customers)
        ).delete(synchronize_session=False)
        cleanup.execute(
            text(
                "DELETE FROM address WHERE customer_id IN "
                "(SELECT id FROM customer WHERE email = :email)"
            ),
            {"email": RACE_EMAIL},
        )
        cleanup.query(Customer).filter(Customer.email == RACE_EMAIL).delete(
            synchronize_session=False
        )
        cleanup.query(Listing).filter(Listing.inventory_item_id.in_(items)).delete(
            synchronize_session=False
        )
        cleanup.query(InventoryItem).filter(
            InventoryItem.source_title == RACE_TITLE
        ).delete(synchronize_session=False)
        cleanup.query(User).filter(
            User.email.in_([RACE_EMAIL, "race-owner@example.com"])
        ).delete(synchronize_session=False)
        cleanup.commit()


def _seed_race(factory: sessionmaker[Session]) -> tuple[int, int, int]:
    """Commit a buyer, an owner, a listing and an open offer: their ids."""
    with factory() as seed:
        user = User(
            email=RACE_EMAIL,
            full_name="Race Buyer",
            hashed_password=hash_password("x" * 12),
            role=UserRole.customer,
            email_verified_at=utcnow(),
        )
        manager = User(
            email="race-owner@example.com",
            full_name="Race Owner",
            hashed_password=hash_password("x" * 12),
            role=UserRole.manager,
        )
        seed.add_all([user, manager])
        seed.flush()
        customer = customer_for_user(seed, user)
        customer.phone = "+1 860 555 0100"
        seed.flush()
        add_shipping_address(
            seed,
            customer,
            ShipToIn(line1="1 Main St", city="Albany", state="NY", postal_code="12207"),
        )
        _default_method(seed, customer)
        listing = _offerable(seed, title=RACE_TITLE)
        offer = _offer(seed, user, listing, "70.00", utcnow())
        seed.commit()
        return user.id, manager.id, offer.id


def _wait_for_a_lock_wait(factory: sessionmaker[Session]) -> None:
    """Return once some session is waiting on a row lock; fail after 10 s."""
    deadline = time.monotonic() + 10
    with factory() as watcher:
        while time.monotonic() < deadline:
            waiting = watcher.scalar(
                text("SELECT count(*) FROM pg_locks WHERE NOT granted")
            )
            watcher.rollback()
            if waiting:
                return
            time.sleep(0.05)
    pytest.fail("the second answer never waited on the offer's row lock")


def test_concurrent_answers_one_wins(race_sessions: sessionmaker[Session]) -> None:
    """The owner accepts while the buyer declines: the accept wins, the decline is 409.

    The owner's session holds the offer's row lock, uncommitted, while the
    buyer's decline starts; the decline must wait for it and then see the
    offer accepted. Without the lock it would read the offer still open and
    overwrite the acceptance.
    """
    buyer_id, owner_id, offer_id = _seed_race(race_sessions)
    first = race_sessions()
    try:
        # Both sides have the offer loaded, open, before either answers.
        second_view = race_sessions()
        assert second_view.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.open
        buyer_offers.accept(
            first,
            offer_id,
            by_owner=True,
            user=first.get_one(User, owner_id),
            now=utcnow(),
        )

        def decline() -> str:
            """The buyer's decline in its own session; how it ended."""
            try:
                buyer_offers.decline(
                    second_view,
                    offer_id,
                    by_owner=False,
                    user=second_view.get_one(User, buyer_id),
                    now=utcnow(),
                )
                second_view.commit()
                return "declined"
            except OfferRefused as refused:
                second_view.rollback()
                return f"{refused.status} {refused.detail}"
            finally:
                second_view.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            outcome = pool.submit(decline)
            _wait_for_a_lock_wait(race_sessions)
            first.commit()
            result = outcome.result(timeout=30)
    finally:
        first.close()

    assert result == "409 This offer has already ended"
    with race_sessions() as check:
        assert check.get_one(BuyerOffer, offer_id).status is BuyerOfferStatus.accepted
        steps = check.scalar(
            select(func.count())
            .select_from(BuyerOfferStep)
            .where(BuyerOfferStep.buyer_offer_id == offer_id)
        )
    assert steps == 1
