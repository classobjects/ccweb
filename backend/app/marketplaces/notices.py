# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What the owner is told when ccweb stops watching a marketplace.

ccweb learns of a sale on a marketplace only through the order check, and a
connection that is off or signed out is not checked. Its listings there stay
buyable all the same, so the owner hears of it:

- **Turning a connection off** while it holds listings still for sale is
  refused unless the owner confirms (`routers/marketplaces.py`), naming how
  many (`still_for_sale`).
- **Becoming signed out** -- the marketplace refused the stored sign-in, on
  whichever path asked: the order check, a send, a page's call -- mails
  `SHOP_OWNER_EMAIL` once (`_mail_on_sign_out`), with the number still for
  sale. Once per signed-out spell: a connection already signed out is not
  mailed again until it has been signed in again (the sign-in clears
  `signed_out`).

The mail is queued in the transaction that writes `signed_out`, from a
`before_flush` hook on every session, so whichever path signs a connection
out mails, and only the write that commits does: `MarketplaceConnection`
is versioned, so of two passes signing it out at once one commits and the
other's flush (and its mail) is rolled back as stale. The mail holds the
platform's name, a count and the page's link; never a token or an error
text.
"""

from __future__ import annotations

from sqlalchemy import event, func, inspect, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..mail import queue_mail, shop_link
from ..models import (
    Listing,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
    SalesVenue,
)

__all__ = ["still_for_sale", "still_for_sale_text"]

_TO_SEND = (ListingSyncState.pending, ListingSyncState.failed)


def still_for_sale(db: Session, venue_id: int) -> int:
    """How many of ccweb's listings are still for sale on this marketplace.

    Those on the marketplace (an `external_id`) that are active in ccweb,
    or whose ending or pause has not yet been sent there.
    """
    count = db.scalar(
        select(func.count())
        .select_from(Listing)
        .where(
            Listing.sales_venue_id == venue_id,
            Listing.sync_state.is_not(None),
            Listing.external_id.is_not(None),
            or_(
                Listing.status == ListingStatus.active,
                Listing.sync_state.in_(_TO_SEND),
            ),
        )
    )
    return int(count or 0)


def still_for_sale_text(count: int, venue_name: str) -> str:
    """'12 listings are still for sale on Etsy', in words that fit the count."""
    if count == 1:
        return f"1 listing is still for sale on {venue_name}"
    return f"{count} listings are still for sale on {venue_name}"


def _became_signed_out(connection: MarketplaceConnection) -> bool:
    """Whether this flush writes the connection from signed in to signed out."""
    history = inspect(connection).attrs.signed_out.history
    return True in (history.added or ()) and False in (history.deleted or ())


def _mail(db: Session, owner: str, connection: MarketplaceConnection) -> None:
    """Queue the owner's mail: the platform needs connecting again."""
    venue = db.get(SalesVenue, connection.sales_venue_id)
    name = venue.name if venue is not None else connection.provider
    live = still_for_sale(db, connection.sales_venue_id)
    queue_mail(
        db,
        owner,
        f"{name} needs connecting again",
        f"{name} refused ccweb's stored sign-in, so ccweb has stopped "
        f"checking {name} for sales and sending listings there.\n\n"
        f"{still_for_sale_text(live, name)}. A sale there is not recorded "
        f"in ccweb, and the item stays on sale everywhere else, until {name} "
        "is connected again.\n\n"
        f"Connect {name} again on the Marketplaces page:\n"
        f"{shop_link('/management/marketplaces')}\n",
    )


@event.listens_for(Session, "before_flush")
def _mail_on_sign_out(db: Session, _context: object, _instances: object) -> None:
    """Mail the owner for each connection this flush signs out."""
    owner = settings.shop_owner_email
    if not owner:
        return
    leaving = [
        each
        for each in db.dirty
        if isinstance(each, MarketplaceConnection) and _became_signed_out(each)
    ]
    if not leaving:
        return
    with db.no_autoflush:
        for connection in leaving:
            _mail(db, owner, connection)
