# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Signing a sales venue in to its marketplace: OAuth 2, with PKCE for Etsy.

`start` makes the address of the marketplace's consent page for one
connection and keeps its `state` and PKCE verifier in this process's memory
for ten minutes, bound to the administrator who asked. `finish` takes them
back, once, when the marketplace returns the seller to the callback with
that `state`. eBay's flow has no PKCE: the exchange is proved by the app's
own secret, and its `redirect_uri` is the RuName eBay gave the app, whose
accept address in eBay's developer portal is this site's callback.

The return is a plain browser navigation, which carries no bearer token,
so the administrator is named by a cookie `start`'s caller sets
(`binding_token`): signed with the app's JWT key, typed for this use only
(an access token is refused here and this cookie is refused as one), and
lasting as long as the state. A callback whose cookie names someone else,
or none, is refused, so a code obtained in another browser cannot sign the
owner's venue in to a stranger's shop.

The state is held in memory: the API runs as one uvicorn process, and a
restart only means the owner presses Connect again. Nothing here logs a
code, verifier or token; `AccessLogFilter` keeps the callback's query out of
uvicorn's access log.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

import jwt

from ..config import Settings, settings
from . import ebay

__all__ = [
    "AUTHORIZE_URL",
    "COOKIE",
    "LIFETIME",
    "SCOPES",
    "AccessLogFilter",
    "OAuthRefused",
    "binding_token",
    "bound_user",
    "callback_path",
    "clear",
    "finish",
    "redirect_uri",
    "start",
]

#: Etsy's consent page (https://developers.etsy.com/documentation/essentials/authentication).
AUTHORIZE_URL = "https://www.etsy.com/oauth/connect"
#: What ccweb asks of the shop: read and write listings, delete a draft a
#: failed create leaves, read the shop's profiles and its orders.
SCOPES = "listings_r listings_w listings_d shops_r transactions_r"
#: How long a started sign-in may wait for Etsy's return.
LIFETIME = timedelta(minutes=10)
#: The cookie that names the administrator on the marketplace's return.
COOKIE = "ccweb_market_oauth"
_COOKIE_TYPE = "market_oauth"


class OAuthRefused(Exception):
    """A sign-in could not be started or finished; the text holds no secret."""


@dataclass(frozen=True)
class _Pending:
    """One started sign-in, waiting for the marketplace's return."""

    provider: str
    user_id: int
    connection_id: int
    verifier: str
    started_at: datetime


_pending: dict[str, _Pending] = {}
_lock = threading.Lock()


def callback_path(provider: str, config: Settings = settings) -> str:
    """The path on this site a marketplace returns the seller to."""
    return f"{config.api_prefix}/marketplaces/{provider}/callback"


def redirect_uri(provider: str, config: Settings = settings) -> str:
    """The `redirect_uri` a sign-in names: Etsy's callback here, or eBay's RuName."""
    if not config.ccweb_site_domain:
        raise OAuthRefused("CCWEB_SITE_DOMAIN is not set")
    if provider == "ebay":
        if not config.ebay_runame:
            raise OAuthRefused("EBAY_RUNAME is not set")
        return config.ebay_runame
    return f"https://{config.ccweb_site_domain}{callback_path(provider, config)}"


def _challenge(verifier: str) -> str:
    """The S256 code challenge: the verifier's SHA-256, URL-safe base64."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _forget_stale(now: datetime) -> None:
    """Drop sign-ins older than `LIFETIME`; the caller holds the lock."""
    for state in [s for s, p in _pending.items() if now - p.started_at > LIFETIME]:
        del _pending[state]


def start(
    provider: str,
    user_id: int,
    connection_id: int,
    *,
    now: datetime,
    config: Settings = settings,
) -> str:
    """The marketplace's consent page for this connection; good for 10 minutes."""
    client_id = config.ebay_client_id if provider == "ebay" else config.etsy_api_key
    if not client_id:
        key = "EBAY_CLIENT_ID" if provider == "ebay" else "ETSY_API_KEY"
        raise OAuthRefused(f"{key} is not set")
    uri = redirect_uri(provider, config)
    state = secrets.token_urlsafe(32)
    # 32 random bytes are 43 URL-safe characters, Etsy's minimum.
    verifier = secrets.token_urlsafe(48)
    with _lock:
        _forget_stale(now)
        _pending[state] = _Pending(provider, user_id, connection_id, verifier, now)
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": uri,
        "scope": ebay.SCOPES if provider == "ebay" else SCOPES,
        "state": state,
    }
    page = ebay.hosts(config.ebay_env).authorize
    if provider != "ebay":
        page = AUTHORIZE_URL
        query["code_challenge"] = _challenge(verifier)
        query["code_challenge_method"] = "S256"
    # Spaces as %20, as both marketplaces show their scope lists.
    return f"{page}?{urlencode(query, quote_via=quote)}"


def finish(
    provider: str, state: str, user_id: int, *, now: datetime
) -> tuple[int, str]:
    """The connection id and verifier for `state`; `OAuthRefused` otherwise.

    A state is used once: it is forgotten whether it is accepted or not, so
    a refused return cannot be retried with the same state.
    """
    with _lock:
        pending = _pending.pop(state, None)
        _forget_stale(now)
    if pending is None or pending.provider != provider:
        raise OAuthRefused("this sign-in is unknown or already used")
    if now - pending.started_at > LIFETIME:
        raise OAuthRefused("this sign-in took longer than 10 minutes")
    if pending.user_id != user_id:
        raise OAuthRefused("this sign-in was started by someone else")
    return pending.connection_id, pending.verifier


def clear() -> None:
    """Forget every started sign-in (tests)."""
    with _lock:
        _pending.clear()


def binding_token(
    user_id: int, token_version: int, *, now: datetime, config: Settings = settings
) -> str:
    """The cookie value that names this administrator on the return."""
    payload = {
        "sub": str(user_id),
        "type": _COOKIE_TYPE,
        "tv": token_version,
        "iat": now,
        "exp": now + LIFETIME,
    }
    return jwt.encode(payload, config.jwt_secret, algorithm=config.jwt_algorithm)


def bound_user(token: str | None, *, config: Settings = settings) -> tuple[int, int]:
    """The user id and token version the cookie names; `OAuthRefused` if none."""
    if not token:
        raise OAuthRefused("this browser did not start a marketplace sign-in")
    try:
        payload = jwt.decode(
            token, config.jwt_secret, algorithms=[config.jwt_algorithm]
        )
        if payload.get("type") != _COOKIE_TYPE:
            raise jwt.InvalidTokenError("not a marketplace sign-in cookie")
        return int(payload["sub"]), int(payload["tv"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise OAuthRefused("this browser's marketplace sign-in has expired") from None


class AccessLogFilter(logging.Filter):
    """Drops the query from uvicorn's access line for a sign-in callback.

    The query holds the marketplace's one-time code and the state; neither belongs in
    a log.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the logged path; never drops the line itself."""
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, query, _rest = args[2].partition("?")
            if query and path in {callback_path("etsy"), callback_path("ebay")}:
                record.args = (*args[:2], f"{path}?[hidden]", *args[3:])
        return True
