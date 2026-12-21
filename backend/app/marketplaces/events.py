# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Etsy's events (webhooks): checked when they arrive, acted on after.

The spec's *Events* (`docs/specs/marketplace-listings-design.md`). Etsy
posts each event to `{api_prefix}/marketplaces/etsy/events`
(`routers.marketplaces.etsy_events`), signed as Standard Webhooks sign:
base64 of HMAC-SHA256, keyed by the `whsec_` secret `ETSY_WEBHOOK_SECRET`
holds, over `webhook-id.webhook-timestamp.body`. `refusal` says whether a
delivery is Etsy's; the route answers at once and `handle` does the work
after the answer, in sessions of its own.

What an event does:

- `order.paid`, `order.canceled`: the connection's order check runs now
  (`order_check.check_soon`), which reads the receipts changed since the
  last one; the event names a receipt, and the check finds it.
- `listing.deleted` for an active listing ccweb made: that listing ends
  `withdrawn`, noted `DELETED_NOTE`, with nothing left to send. The item's
  other listings stay.
- Anything else is acknowledged and left: ccweb is the source of truth for
  price and quantity, its own sends cause `listing.updated` and
  `inventory.updated`, and shipping is done on Etsy.

Etsy may send an event twice or out of order; both are harmless, since the
check is idempotent and an ended listing is not ended again. An event's
body, its header values and the secret are never logged or stored: a log
line names at most the event's type.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import Session

from .. import offering_writes
from ..models import (
    Listing,
    ListingStatus,
    ListingSyncState,
    MarketplaceConnection,
)
from . import order_check, sync

__all__ = [
    "DELETED_NOTE",
    "MAX_BODY",
    "TOLERANCE_SECONDS",
    "event_type",
    "handle",
    "parse",
    "refusal",
    "signing_key",
]

_log = logging.getLogger(__name__)

#: The largest event body read; a larger one is refused unread.
MAX_BODY = 64 * 1024
#: How far an event's timestamp may be from the server's clock.
TOLERANCE_SECONDS = 300
#: The history note on a listing ended because it was deleted on Etsy.
DELETED_NOTE = "ended: deleted on Etsy"

_SECRET_PREFIX = "whsec_"
_TIMESTAMP = re.compile(r"\d{1,12}")
#: An event type as Etsy writes them; anything else is never logged as sent.
_TYPE = re.compile(r"[a-z_]{1,32}\.[a-z_]{1,32}")
_CHECK_EVENTS = frozenset({"order.paid", "order.canceled"})


def signing_key(secret: str) -> bytes | None:
    """The HMAC key in a `whsec_` secret, or None when it is not one."""
    raw = secret.strip().removeprefix(_SECRET_PREFIX)
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None
    return key or None


def refusal(
    key: bytes,
    *,
    webhook_id: str | None,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    now: float,
) -> str | None:
    """Why the delivery is not Etsy's, or None when its signature holds.

    `signature` may hold several space-separated entries, each `v1,<sig>`
    or a bare `<sig>`; one that matches is enough, each compared in
    constant time. The reason names what failed, never a value.
    """
    if not webhook_id or not timestamp or not signature:
        return "its signature headers are missing"
    if not _TIMESTAMP.fullmatch(timestamp):
        return "its timestamp is not a time"
    # Whole seconds, as the header counts them.
    if abs(int(now) - int(timestamp)) > TOLERANCE_SECONDS:
        return "its timestamp is more than five minutes from the server's clock"
    signed = b".".join(
        (webhook_id.encode("latin-1"), timestamp.encode("latin-1"), body)
    )
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    matched = False
    for entry in signature.split():
        version, comma, sent = entry.partition(",")
        if not comma:
            sent = version
        elif version != "v1":
            continue
        # Every entry is compared, so the time taken says nothing of which.
        matched |= hmac.compare_digest(sent.encode("latin-1"), expected)
    return None if matched else "its signature does not match"


def parse(body: bytes) -> dict[str, Any] | None:
    """The event as a JSON object, or None when the body is not one."""
    try:
        event = json.loads(body)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def event_type(event: dict[str, Any]) -> str:
    """The event's type when it looks like one, for logs; else `unrecognized`."""
    kind = event.get("event_type")
    return kind if isinstance(kind, str) and _TYPE.fullmatch(kind) else "unrecognized"


def handle(
    bind: Engine | Connection, event: dict[str, Any], client_for: sync.ClientFor
) -> None:
    """Act on one verified event, after the answer, in sessions of its own.

    Nothing escapes: Etsy has its 200 already, and the order check is the
    safety net for an event that could not be acted on.
    """
    kind = event_type(event)
    try:
        _handle(bind, event, kind, client_for)
    except Exception as exc:
        # The class only: an exception's text or traceback may quote the
        # event's values.
        _log.error("Etsy event %s could not be handled: %s", kind, type(exc).__name__)


def _handle(
    bind: Engine | Connection,
    event: dict[str, Any],
    kind: str,
    client_for: sync.ClientFor,
) -> None:
    """`handle`'s work, its failures left to it."""
    if kind not in _CHECK_EVENTS and kind != "listing.deleted":
        _log.info("Etsy event %s: nothing to do", kind)
        return
    with _session(bind) as db:
        connection = _connection_for(db, _identifier(event.get("shop_id")))
        if connection is None:
            db.commit()
            _log.info("Etsy event %s: no enabled, signed-in shop of it; ignored", kind)
            return
        if kind == "listing.deleted":
            _listing_deleted(db, connection, _identifier(event.get("listing_id")))
            return
        connection_id = connection.id
        db.commit()
    order_check.check_soon(lambda: _session(bind), connection_id, client_for=client_for)


@contextmanager
def _session(bind: Engine | Connection) -> Iterator[Session]:
    """A session of this event's own on the request's database."""
    with Session(
        bind=bind,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    ) as db:
        yield db


def _identifier(value: object) -> str | None:
    """An Etsy id as sent, a quoted string or a number, as text; else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _connection_for(db: Session, shop_id: str | None) -> MarketplaceConnection | None:
    """The enabled, signed-in Etsy connection of this shop, if there is one."""
    if shop_id is None:
        return None
    return db.scalar(
        select(MarketplaceConnection)
        .where(
            MarketplaceConnection.provider == "etsy",
            MarketplaceConnection.shop_id == shop_id,
            MarketplaceConnection.is_enabled.is_(True),
            MarketplaceConnection.signed_out.is_(False),
        )
        .order_by(MarketplaceConnection.id)
        .limit(1)
    )


def _listing_deleted(
    db: Session, connection: MarketplaceConnection, external_id: str | None
) -> None:
    """End the active listing ccweb made that the shop deleted; commits.

    Only that listing: the item's other listings stay for sale. It is
    already gone from Etsy, so nothing is left to send (`sync_state` ok).
    Ended already, paused, or never ccweb's: left alone.
    """
    found = (
        db.scalar(
            select(Listing.id)
            .where(
                Listing.sales_venue_id == connection.sales_venue_id,
                Listing.external_id == external_id,
                Listing.sync_state.is_not(None),
                Listing.status == ListingStatus.active,
            )
            .order_by(Listing.id)
            .limit(1)
        )
        if external_id is not None
        else None
    )
    if found is None:
        db.commit()
        _log.info("Etsy event listing.deleted: not an active ccweb listing; ignored")
        return
    locked = offering_writes.lock_for_sale(
        db, listing_ids=[found], including_paused=True
    )
    listing = locked.listings[found]
    if listing.status is not ListingStatus.active:
        # Ended or paused while this event waited: nothing of ours to end.
        db.commit()
        return
    offering_writes.end_offer(db, listing, note=DELETED_NOTE)
    listing.sync_state = ListingSyncState.ok
    listing.sync_error = None
    db.commit()
    _log.info("Etsy event listing.deleted: listing #%s ended", found)
