# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Refuse to start with a tax-exempt kind the database does not hold.

`SHOP_TAX_EXEMPT_KINDS` names item kinds by code. A misspelt code exempts
nothing, silently, and every buyer of that kind is then charged tax -- found
only by a buyer. So the API checks at start-up and stops, naming the code.

**The database may not be up yet.** As with `app.default_kind_check`, the check
then logs that it could not run and lets the API start.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from .config import settings
from .media_check import startup_session
from .models import ItemKind

__all__ = ["check_at_startup"]

_log = logging.getLogger(__name__)


def _check_paypal() -> None:
    """Refuse half a PayPal login; warn when payments lack their webhook id."""
    has_id = bool(settings.paypal_client_id)
    has_secret = bool(settings.paypal_client_secret)
    if has_id and not has_secret:
        raise RuntimeError(
            "PAYPAL_CLIENT_ID is set but PAYPAL_CLIENT_SECRET is not. Set both "
            "in .env, or neither."
        )
    if has_secret and not has_id:
        raise RuntimeError(
            "PAYPAL_CLIENT_SECRET is set but PAYPAL_CLIENT_ID is not. Set both "
            "in .env, or neither."
        )
    if has_id and not settings.paypal_webhook_id:
        _log.warning(
            "PAYPAL_WEBHOOK_ID is not set: PayPal's notifications cannot be "
            "verified, so a payment is confirmed only when the buyer returns."
        )


def _check_etsy() -> None:
    """Refuse half an Etsy login: the API key and shared secret come as a pair."""
    has_key = bool(settings.etsy_api_key)
    has_secret = bool(settings.etsy_shared_secret)
    if has_key and not has_secret:
        raise RuntimeError(
            "ETSY_API_KEY is set but ETSY_SHARED_SECRET is not. Set both in "
            ".env, or neither."
        )
    if has_secret and not has_key:
        raise RuntimeError(
            "ETSY_SHARED_SECRET is set but ETSY_API_KEY is not. Set both in "
            ".env, or neither."
        )


def _check_ebay() -> None:
    """Refuse part of an eBay login: its three settings come together."""
    values = {
        "EBAY_CLIENT_ID": settings.ebay_client_id,
        "EBAY_CLIENT_SECRET": settings.ebay_client_secret,
        "EBAY_RUNAME": settings.ebay_runame,
    }
    missing = [name for name, value in values.items() if not value]
    if missing and len(missing) < len(values):
        raise RuntimeError(
            f"{', '.join(missing)} not set, while eBay's other settings are. Set "
            "EBAY_CLIENT_ID, EBAY_CLIENT_SECRET and EBAY_RUNAME in .env, or none."
        )


def _check_market_token_key() -> None:
    """Refuse a MARKET_TOKEN_KEY that is not a Fernet key; never quote the key."""
    if not settings.market_token_key:
        return
    try:
        Fernet(settings.market_token_key.encode())
    except ValueError:
        raise RuntimeError(
            "MARKET_TOKEN_KEY is not a valid Fernet key. Make one with: "
            'python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"'
        ) from None


def check_at_startup(provide: Callable[[], object]) -> None:
    """Check the shop's and marketplaces' settings; `RuntimeError` on a bad one.

    PayPal's id and secret come as a pair, as do Etsy's key and secret;
    eBay's three settings come together. An
    exempt kind code no `item_kind` row has is named in the error.
    """
    _check_paypal()
    _check_etsy()
    _check_ebay()
    _check_market_token_key()
    wanted = settings.shop_tax_exempt_kinds
    if not wanted:
        return
    try:
        with startup_session(provide) as db:
            known = set(db.scalars(select(ItemKind.code)))
    except OperationalError as exc:
        _log.warning(
            "tax-exempt kinds not checked: the database is not reachable (%s)",
            exc.orig,
        )
        return
    unknown = [code for code in wanted if code not in known]
    if unknown:
        raise RuntimeError(
            f"SHOP_TAX_EXEMPT_KINDS names {', '.join(map(repr, unknown))}, which "
            f"is not an item kind. Set it in .env to codes among: "
            f"{', '.join(sorted(known))}."
        )
