# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""End lapsed offer steps, and cancel accepted offers' orders left unpaid.

Every `SWEEP_INTERVAL_SECONDS` the API ends each open offer whose last step
has passed its time (`buyer_offers.expire_if_due`, mailing both sides), and
cancels each accepted offer's order still unpaid `PAY_HOURS` after the
acceptance (`buyer_offers.cancel_unpaid_order`: stock returned, both
mailed). An order with money PayPal took or may hold is never canceled
here; the payment sweep settles it first. Every read already treats a step
past its time as expired, so a late sweep never lets one be accepted.

Each offer has its own transaction: one failure is logged and the sweep
goes on.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import buyer_offers
from .media_check import startup_session
from .models import (
    BuyerOffer,
    BuyerOfferStatus,
    BuyerOfferStep,
    SalesOrder,
    SalesOrderStatus,
)
from .models.base import utcnow

_log = logging.getLogger(__name__)

SWEEP_INTERVAL_SECONDS = 60


def _lapsed_offer_ids(db: Session, now: datetime) -> list[int]:
    """Open offers whose latest step expired by `now`, in id order."""
    last_expiry = (
        select(BuyerOfferStep.buyer_offer_id)
        .group_by(BuyerOfferStep.buyer_offer_id)
        .having(func.max(BuyerOfferStep.expires_at) <= now)
    )
    ids = list(
        db.scalars(
            select(BuyerOffer.id)
            .where(
                BuyerOffer.status == BuyerOfferStatus.open,
                BuyerOffer.id.in_(last_expiry),
            )
            .order_by(BuyerOffer.id)
        )
    )
    db.rollback()
    return ids


def _unpaid_offer_ids(db: Session, now: datetime) -> list[int]:
    """Accepted offers past `PAY_HOURS` whose order is still `pending`."""
    cutoff = now - timedelta(hours=buyer_offers.PAY_HOURS)
    ids = list(
        db.scalars(
            select(BuyerOffer.id)
            .join(SalesOrder, SalesOrder.id == BuyerOffer.sales_order_id)
            .join(
                SalesOrderStatus,
                SalesOrderStatus.id == SalesOrder.sales_order_status_id,
            )
            .where(
                BuyerOffer.status == BuyerOfferStatus.accepted,
                BuyerOffer.ended_at <= cutoff,
                SalesOrderStatus.code == "pending",
            )
            .order_by(BuyerOffer.id)
        )
    )
    db.rollback()
    return ids


def sweep_once(db: Session, *, now: datetime) -> tuple[int, int]:
    """One pass; (steps expired, orders canceled). See the module docstring."""
    expired = 0
    for offer_id in _lapsed_offer_ids(db, now):
        try:
            offer = db.get_one(BuyerOffer, offer_id)
            ended = buyer_offers.expire_if_due(db, offer, now=now)
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("offer sweep: offer %s not expired", offer_id)
            continue
        expired += ended
    canceled = 0
    for offer_id in _unpaid_offer_ids(db, now):
        try:
            canceled += buyer_offers.cancel_unpaid_order(db, offer_id, now=now)
        except Exception:
            db.rollback()
            _log.exception("offer sweep: offer %s's order not canceled", offer_id)
    return expired, canceled


def _pass(provide: Callable[[], object]) -> None:
    """One sweep on its own session, at the real time."""
    with startup_session(provide) as db:
        sweep_once(db, now=utcnow())


async def run_sweeper(provide: Callable[[], object]) -> None:
    """Sweep every `SWEEP_INTERVAL_SECONDS` until cancelled.

    A pass that fails (the database down, say) is logged and tried again.
    """
    while True:
        try:
            await asyncio.to_thread(_pass, provide)
        except Exception:
            _log.exception("offer sweep pass failed")
        await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
