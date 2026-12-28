# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Marketplace connections: linking a sales platform to its Etsy or eBay account.

Also Check now (`POST /marketplaces/{id}/check`), one pass of the order
check (`app.marketplaces.order_check`), dismissing an order the check
sent to Needs attention, and Etsy's events (`POST
/marketplaces/etsy/events`, `app.marketplaces.events`). What differs between
the marketplaces is in `app.marketplaces.providers`.

Administrator only, except a marketplace's return to its callback, which is
a plain browser navigation and names its administrator by the cookie
`connect` set (`app.marketplaces.oauth`); Etsy's events, which carry Etsy's
signature instead; and eBay's account-deletion notices, which change
nothing. The spec is `docs/specs/marketplace-listings-design.md`.

A platform is connected only while it holds no listing recorded by hand:
creating a connection, starting a sign-in, finishing one and turning the
connection on are each refused while one is active, so every active listing
on an enabled platform is one ccweb made and whose sale it will see.
Turning one off while ccweb's listings are still for sale there is
refused unless the request confirms it (`confirm_active`): the order
check would stop finding their sales (`app.marketplaces.notices`). No
token, verifier, code or shared secret is ever part of an answer, a log
line or `last_error`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Callable
from contextlib import nullcontext
from typing import Annotated, Any

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..deps import AdminUser, DbSession
from ..marketplaces import events, notices, oauth, order_check, sync
from ..marketplaces.base import MarketplaceError, RateLimited, SignedOut
from ..marketplaces.categories import FINER, SALES_LOT
from ..marketplaces.providers import (
    PROVIDERS,
    AnyClient,
    Provider,
    client_for,
    provider_of,
)
from ..models import (
    ItemKind,
    Listing,
    ListingStatus,
    MarketplaceConnection,
    MarketplaceOrder,
    SalesVenue,
    User,
    UserRole,
    utcnow,
)
from ..schemas import (
    AuthorizeOut,
    MarketplaceCategoryOut,
    MarketplaceCheckOut,
    MarketplaceChoice,
    MarketplaceChoicesOut,
    MarketplaceCreate,
    MarketplaceOrderOut,
    MarketplaceOut,
    MarketplaceSettings,
    MarketplaceStillForSaleOut,
    MarketplaceUpdate,
)
from ._body import capped_body
from ._resolve import found_or_404, refuse_null_required, refuse_stale_version
from ._tx import commit, commit_unique

__all__ = [
    "MarketClients",
    "choices_version",
    "market_clients",
    "market_transport",
    "orders_router",
    "router",
]

router = APIRouter(prefix="/marketplaces", tags=["selling"])
orders_router = APIRouter(prefix="/marketplace-orders", tags=["selling"])

_log = logging.getLogger(__name__)

_STALE = (
    "This marketplace connection was changed after this page was loaded, "
    "perhaps in another window. Reload and reapply your changes."
)
#: The shop choices a listing needs (`MarketplaceConnection.settings`).
#: The categories are a map by item kind and handled apart.
_CHOICES = tuple(
    name for name in MarketplaceSettings.model_fields if name != "categories"
)

#: Where a return lands the browser; `etsy` or `ebay` says how it went.
_PAGE = "/management/marketplaces"
#: The `error` of a declined consent, kept only when it is a plain word.
_ERROR_WORD = re.compile(r"[a-z_]{1,40}")


def market_transport() -> httpx.BaseTransport | None:
    """The transport marketplace calls use: the network (None); tests give a fake."""
    return None


MarketTransport = Annotated[httpx.BaseTransport | None, Depends(market_transport)]


def market_clients(transport: MarketTransport) -> sync.ClientFor:
    """How a route reaches each connected marketplace once it has committed."""
    return sync.clients_over(transport)


#: For a route that sends its listings after its commit (`sync.push`).
MarketClients = Annotated[sync.ClientFor, Depends(market_clients)]


# --- helpers -------------------------------------------------------------------


def _found(db: Session, connection_id: int) -> MarketplaceConnection:
    """The connection, or a 404."""
    return found_or_404(
        db.get(MarketplaceConnection, connection_id),
        "No such marketplace connection",
    )


def choices_version(connection: MarketplaceConnection) -> int:
    """What the page holds as the version: a digest of what it can change.

    The row's own version also moves with every order check and token
    renewal, which would refuse a save nobody else had touched. 48 bits,
    so JavaScript holds it exactly.
    """
    owned = json.dumps(
        [connection.is_enabled, connection.settings or {}], sort_keys=True
    )
    return int.from_bytes(hashlib.sha256(owned.encode()).digest()[:6])


def _hand_listings(db: Session, venue_id: int) -> int:
    """How many listings on the platform are on offer and not ccweb's own.

    A listing ccweb sends has a `sync_state`; one recorded by hand has none.
    Paused counts: it is still an offer.
    """
    count = db.scalar(
        select(func.count(Listing.id)).where(
            Listing.sales_venue_id == venue_id,
            Listing.status != ListingStatus.ended,
            Listing.sync_state.is_(None),
        )
    )
    return int(count or 0)


def _hand_listings_refusal(db: Session, venue_id: int) -> str | None:
    """Why the platform cannot be connected now, or None when it can."""
    count = _hand_listings(db, venue_id)
    if not count:
        return None
    noun = "listing" if count == 1 else "listings"
    return (
        f"This platform has {count} active {noun} recorded by hand; "
        "end its listings first"
    )


def _refuse_hand_listings(db: Session, venue_id: int) -> None:
    """409 while the platform holds a listing recorded by hand."""
    refusal = _hand_listings_refusal(db, venue_id)
    if refusal:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)


def _require_keys(provider: Provider) -> None:
    """409 naming the marketplace and sealing keys `.env` lacks."""
    missing = provider.missing_keys(settings)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{', '.join(missing)} not set on the server",
        )


def _require_signed_in(connection: MarketplaceConnection) -> None:
    """409 until the connection has signed in to a shop."""
    if connection.signed_out or not connection.shop_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Connect {provider_of(connection).name} first: "
            "this platform is signed out",
        )


def _settings_out(chosen: dict[str, Any]) -> MarketplaceSettings:
    """The listing choices as stored; anything else is ignored."""
    return MarketplaceSettings.model_validate(
        {
            **{name: chosen.get(name) for name in _CHOICES},
            "categories": chosen.get("categories") or {},
        }
    )


def _merge_categories(
    db: Session, stored: object, changes: dict[str, int | None] | None
) -> dict[str, int]:
    """The categories by key after `changes`; a null clears one.

    A key is an item kind's code, or a kind and a group in it, as
    `coin/morgan_dollar`, or `sales_lot` (`marketplaces.categories`). Any
    other is a 422.
    """
    merged: dict[str, int] = dict(stored) if isinstance(stored, dict) else {}
    kinds = set(db.scalars(select(ItemKind.code)).all())
    for code, value in (changes or {}).items():
        kind, slash, finer = code.partition("/")
        vocabulary = FINER.get(kind)
        known = (
            vocabulary is not None
            and db.scalar(select(vocabulary.id).where(vocabulary.code == finer))
            is not None
            if slash
            else kind in kinds or kind == SALES_LOT
        )
        if not known:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown item kind or group: {code}",
            )
        if value is None:
            merged.pop(code, None)
        else:
            merged[code] = value
    return merged


def _order_out(order: MarketplaceOrder) -> MarketplaceOrderOut:
    """One marketplace order for the page."""
    return MarketplaceOrderOut(
        id=order.id,
        connection_id=order.connection_id,
        external_order_id=order.external_order_id,
        external_status=order.external_status,
        listing_id=order.listing_id,
        sales_order_id=order.sales_order_id,
        tax_amount=order.tax_amount,
        note=order.note,
        created_at=order.created_at,
    )


def _out(db: Session, connection: MarketplaceConnection) -> MarketplaceOut:
    """One connection for the page: never a token."""
    venue = db.get(SalesVenue, connection.sales_venue_id)
    attention = db.scalars(
        select(MarketplaceOrder)
        .where(
            MarketplaceOrder.connection_id == connection.id,
            MarketplaceOrder.needs_attention.is_(True),
            MarketplaceOrder.dismissed_at.is_(None),
        )
        .order_by(MarketplaceOrder.created_at, MarketplaceOrder.id)
    ).all()
    return MarketplaceOut(
        id=connection.id,
        sales_venue_id=connection.sales_venue_id,
        venue_code=venue.code if venue is not None else "",
        venue_name=venue.name if venue is not None else "",
        provider=connection.provider,
        shop_id=connection.shop_id,
        shop_name=connection.shop_name,
        is_enabled=connection.is_enabled,
        signed_out=connection.signed_out,
        last_checked_at=connection.last_checked_at,
        last_error=connection.last_error,
        settings=_settings_out(connection.settings or {}),
        attention=[_order_out(order) for order in attention],
        version=choices_version(connection),
    )


def _with_client[T](
    db: Session,
    connection: MarketplaceConnection,
    transport: httpx.BaseTransport | None,
    call: Callable[[AnyClient], T],
) -> T:
    """Run marketplace calls for the connection and keep what they changed.

    The client may refresh the tokens, and Etsy renews the refresh token
    on use, so the connection is committed whether the call succeeds or
    not. A refused sign-in is a 409 and is kept in `last_error`; a rate
    limit is a 429; any other refusal is a 502 with the client's safe text.
    """
    _require_keys(provider_of(connection))
    try:
        with client_for(connection, transport) as client:
            result = call(client)
    except SignedOut as exc:
        connection.signed_out = True
        connection.last_error = str(exc)
        commit(db, _STALE)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except RateLimited as exc:
        commit(db, _STALE)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": f"{exc.retry_after:.0f}"},
        ) from None
    except MarketplaceError as exc:
        commit(db, _STALE)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from None
    commit(db, _STALE)
    return result


# --- connections ---------------------------------------------------------------


@router.get("")
def list_marketplaces(db: DbSession, _admin: AdminUser) -> list[MarketplaceOut]:
    """Every marketplace connection, by platform name."""
    connections = db.scalars(
        select(MarketplaceConnection)
        .join(SalesVenue, SalesVenue.id == MarketplaceConnection.sales_venue_id)
        .order_by(SalesVenue.name, MarketplaceConnection.id)
    ).all()
    return [_out(db, connection) for connection in connections]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_marketplace(
    payload: MarketplaceCreate, db: DbSession, _admin: AdminUser
) -> MarketplaceOut:
    """Make a platform a marketplace connection: signed out, off, no choices."""
    venue = db.get(SalesVenue, payload.sales_venue_id)
    if venue is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"No platform with id {payload.sales_venue_id}",
        )
    if venue.is_own_store:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The web store is not a marketplace",
        )
    provider = PROVIDERS[payload.provider]
    if provider.code not in (venue.code.lower(), venue.name.strip().lower()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{venue.name} is not {provider.name}; only a platform named "
            f"{provider.name} can be connected to it",
        )
    if not venue.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="That platform is retired",
        )
    if db.scalar(
        select(MarketplaceConnection.id).where(
            MarketplaceConnection.sales_venue_id == venue.id
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{venue.name} is already connected",
        )
    _refuse_hand_listings(db, venue.id)
    connection = MarketplaceConnection(
        sales_venue_id=venue.id, provider=payload.provider, settings={}
    )
    db.add(connection)
    commit_unique(db, f"{venue.name} is already connected")
    db.refresh(connection)
    return _out(db, connection)


@router.post("/{connection_id}/connect")
def connect_marketplace(
    connection_id: int, response: Response, db: DbSession, admin: AdminUser
) -> AuthorizeOut:
    """Start signing the platform in: the marketplace's consent page.

    Also sets the cookie that names this administrator when it sends the
    browser back; it lives as long as the sign-in, on the callback's path.
    """
    connection = _found(db, connection_id)
    _refuse_hand_listings(db, connection.sales_venue_id)
    provider = provider_of(connection)
    _require_keys(provider)
    now = utcnow()
    try:
        url = oauth.start(provider.code, admin.id, connection.id, now=now)
    except oauth.OAuthRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    response.set_cookie(
        oauth.COOKIE,
        oauth.binding_token(admin.id, admin.token_version, now=now),
        max_age=int(oauth.LIFETIME.total_seconds()),
        path=oauth.callback_path(provider.code),
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return AuthorizeOut(authorize_url=url)


def _back(provider: str, outcome: str) -> RedirectResponse:
    """Back to the Marketplaces page, saying how the sign-in went."""
    response = RedirectResponse(
        f"{_PAGE}?{provider}={outcome}", status_code=status.HTTP_303_SEE_OTHER
    )
    response.delete_cookie(
        oauth.COOKIE,
        path=oauth.callback_path(provider),
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response


def _bound_admin(
    db: Session, request: Request, provider: str, state: str
) -> tuple[int, str]:
    """The connection and verifier for this return; `OAuthRefused` otherwise."""
    user_id, token_version = oauth.bound_user(request.cookies.get(oauth.COOKIE))
    found = oauth.finish(provider, state, user_id, now=utcnow())
    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or user.role is not UserRole.manager
        or user.token_version != token_version
    ):
        raise oauth.OAuthRefused("the administrator who started it cannot finish it")
    return found


@router.get("/etsy/callback", include_in_schema=False)
def etsy_callback(
    request: Request,
    db: DbSession,
    transport: MarketTransport,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """Etsy's return from its consent page (`_returned`)."""
    return _returned(db, request, transport, "etsy", code, state, error)


@router.get("/ebay/callback", include_in_schema=False)
def ebay_callback(
    request: Request,
    db: DbSession,
    transport: MarketTransport,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """EBay's return from its consent page (`_returned`)."""
    return _returned(db, request, transport, "ebay", code, state, error)


def _returned(
    db: Session,
    request: Request,
    transport: httpx.BaseTransport | None,
    provider: str,
    code: str,
    state: str,
    error: str,
) -> RedirectResponse:
    """A marketplace's return: trade the code, seal the tokens, read the shop.

    Always a 303 to the Marketplaces page, with the provider's name and
    `connected`, `failed` (the reason is in the connection's `last_error`)
    or `refused` (the state or the browser did not match a sign-in this
    server started).
    """
    name = PROVIDERS[provider].name
    try:
        connection_id, verifier = _bound_admin(db, request, provider, state)
    except oauth.OAuthRefused as exc:
        _log.warning("%s sign-in refused: %s", name, exc)
        return _back(provider, "refused")
    connection = db.get(MarketplaceConnection, connection_id)
    if connection is None:
        return _back(provider, "refused")
    reason: str | None = None
    if error or not code:
        word = error if _ERROR_WORD.fullmatch(error) else "no code"
        reason = f"{name} sign-in was not completed ({word})"
    else:
        reason = _hand_listings_refusal(db, connection.sales_venue_id)
    if reason is None:
        reason = _sign_in(db, connection, transport, code, verifier)
    if reason is not None:
        connection.last_error = reason
        commit(db, _STALE)
        return _back(provider, "failed")
    return _back(provider, "connected")


def _sign_in(
    db: Session,
    connection: MarketplaceConnection,
    transport: httpx.BaseTransport | None,
    code: str,
    verifier: str,
) -> str | None:
    """Sign the connection in and commit; the safe reason when that fails.

    Another shop than before forgets the choices, which were that shop's,
    and turns the connection off until new ones are made. The first
    sign-in sets `orders_checked_until` to now: the order check reads the
    orders changed from then on.
    """
    previous_shop = connection.shop_id
    try:
        uri = oauth.redirect_uri(connection.provider)
        missing = provider_of(connection).missing_keys(settings)
        if missing:
            return f"{', '.join(missing)} not set on the server"
        with client_for(connection, transport) as client:
            client.sign_in(code, verifier, uri)
    except (MarketplaceError, oauth.OAuthRefused) as exc:
        db.rollback()
        return str(exc)
    if previous_shop and previous_shop != connection.shop_id:
        connection.settings = {}
        connection.is_enabled = False
    if connection.orders_checked_until is None:
        # The order check starts from the connection, not from the shop's
        # whole order history.
        connection.orders_checked_until = utcnow()
    connection.last_error = None
    commit(db, _STALE)
    return None


# --- Etsy's events -------------------------------------------------------------


#: The raw body, or None past `events.MAX_BODY`, read no further.
_event_body = capped_body(events.MAX_BODY)


@router.post("/etsy/events", include_in_schema=False, response_class=Response)
def etsy_events(
    background: BackgroundTasks,
    db: DbSession,
    clients: MarketClients,
    body: Annotated[bytes | None, Depends(_event_body)],
    webhook_id: Annotated[str | None, Header()] = None,
    webhook_timestamp: Annotated[str | None, Header()] = None,
    webhook_signature: Annotated[str | None, Header()] = None,
) -> Response:
    """Take one event from Etsy: checked now, acted on after the answer.

    No ccweb sign-in: Etsy's signature is the proof (`events.refusal`).
    503 while `ETSY_WEBHOOK_SECRET` is unset or not a `whsec_` secret, 413
    for a body over 64 KiB, 401 for a signature missing, wrong or more than
    five minutes old, 400 for a signed body that is not a JSON object.
    Anything else is a 200 at once; `events.handle` does the work in
    sessions of its own once the answer has gone. Neither the body nor a
    header's value is ever logged.
    """
    key = (
        events.signing_key(settings.etsy_webhook_secret)
        if settings.etsy_webhook_secret
        else None
    )
    if key is None:
        if settings.etsy_webhook_secret:
            _log.warning("ETSY_WEBHOOK_SECRET is not a whsec_ signing secret")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Etsy events are not set up",
        )
    if body is None:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Event too large"
        )
    refused = events.refusal(
        key,
        webhook_id=webhook_id,
        timestamp=webhook_timestamp,
        signature=webhook_signature,
        body=body,
        now=time.time(),
    )
    if refused is not None:
        _log.warning("Etsy event refused: %s", refused)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Event not verified"
        )
    event = events.parse(body)
    if event is None:
        _log.warning("Etsy event refused: its body is not a JSON object")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Event not readable"
        )
    background.add_task(events.handle, db.get_bind(), event, clients)
    return Response(status_code=status.HTTP_200_OK)


# --- eBay's account-deletion notices -------------------------------------------


@router.get("/ebay/account-deletion", include_in_schema=False)
def ebay_deletion_challenge(
    challenge_code: Annotated[str, Query(max_length=500)],
) -> dict[str, str]:
    """Prove to eBay that this address is the app's own.

    eBay asks once, when the address is saved in its developer portal: the
    answer is the SHA-256 of its code, `EBAY_VERIFICATION_TOKEN` and the
    address itself. 503 until the token is set.
    """
    token = settings.ebay_verification_token
    if not token or not settings.ccweb_site_domain:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="eBay notices are not set up",
        )
    address = (
        f"https://{settings.ccweb_site_domain}{settings.api_prefix}"
        "/marketplaces/ebay/account-deletion"
    )
    proof = hashlib.sha256(f"{challenge_code}{token}{address}".encode())
    return {"challengeResponse": proof.hexdigest()}


@router.post("/ebay/account-deletion", include_in_schema=False, response_class=Response)
def ebay_account_deleted() -> Response:
    """Acknowledge that an eBay user closed their account.

    ccweb keeps nothing about an eBay buyer (`marketplaces.ebay`), so there
    is nothing to delete and the notice is not read: anyone may send one,
    and none has any effect.
    """
    return Response(status_code=status.HTTP_200_OK)


@router.get("/{connection_id}/choices")
def marketplace_choices(
    connection_id: int, db: DbSession, _admin: AdminUser, transport: MarketTransport
) -> MarketplaceChoicesOut:
    """What the shop's choices are made from, and the chosen categories by name."""
    connection = _found(db, connection_id)
    _require_signed_in(connection)
    chosen = {
        int(each)
        for each in ((connection.settings or {}).get("categories") or {}).values()
    }
    choices, paths = _with_client(
        db,
        connection,
        transport,
        lambda client: (client.shop_choices(), client.category_paths(sorted(chosen))),
    )

    def listed(pairs: list[tuple[str, str]]) -> list[MarketplaceChoice]:
        return [MarketplaceChoice(id=key, label=label) for key, label in pairs]

    return MarketplaceChoicesOut(
        shipping_profiles=listed(choices.shipping_profiles),
        return_policies=listed(choices.return_policies),
        readiness_states=listed(choices.readiness_states),
        payment_policies=listed(choices.payment_policies),
        categories=[
            MarketplaceCategoryOut(id=key, path=path) for key, path in paths.items()
        ],
    )


@router.get("/{connection_id}/categories")
def marketplace_categories(
    connection_id: int,
    db: DbSession,
    _admin: AdminUser,
    transport: MarketTransport,
    q: Annotated[str, Query(max_length=100)] = "",
) -> list[MarketplaceCategoryOut]:
    """The marketplace's categories whose name holds every word of `q`, at most 50."""
    connection = _found(db, connection_id)
    found = _with_client(
        db, connection, transport, lambda client: client.search_categories(q)
    )
    return [MarketplaceCategoryOut(id=key, path=path) for key, path in found]


@router.patch(
    "/{connection_id}",
    response_model=MarketplaceOut,
    responses={status.HTTP_409_CONFLICT: {"model": MarketplaceStillForSaleOut}},
)
def update_marketplace(
    connection_id: int, payload: MarketplaceUpdate, db: DbSession, _admin: AdminUser
) -> MarketplaceOut | JSONResponse:
    """Turn the connection on or off, or change its listing choices.

    On only when signed in, with every choice made, and with no listing
    recorded by hand on the platform; a choice cannot be cleared while on.
    Off, while ccweb's listings are still for sale there, only with
    `confirm_active`: otherwise a 409 naming how many
    (`MarketplaceStillForSaleOut`), since the order check stops and
    their sales would go unseen.
    """
    # Locked, so an order check's own write waits instead of refusing this one.
    connection = found_or_404(
        db.get(
            MarketplaceConnection,
            connection_id,
            with_for_update=True,
            populate_existing=True,
        ),
        "No such marketplace connection",
    )
    data: dict[str, Any] = payload.model_dump(exclude_unset=True)
    data.pop("confirm_active", None)
    refuse_stale_version(data.pop("version", None), choices_version(connection), _STALE)
    refuse_null_required(data, ("is_enabled", "settings"))

    chosen = dict(connection.settings or {})
    if payload.settings is not None:
        for name, value in payload.settings.model_dump(exclude_unset=True).items():
            if name == "categories":
                chosen["categories"] = _merge_categories(
                    db, chosen.get("categories"), value
                )
            elif value is None:
                chosen.pop(name, None)
            else:
                chosen[name] = value
    enabled = bool(data.get("is_enabled", connection.is_enabled))
    if enabled:
        _require_signed_in(connection)
        missing = [
            choice.label
            for choice in provider_of(connection).choices
            if not chosen.get(choice.key)
        ]
        if not chosen.get("categories"):
            missing.append("a Category for at least one Type")
        if missing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Choose {', '.join(missing)} before turning this on",
            )
        if not connection.is_enabled:
            _refuse_hand_listings(db, connection.sales_venue_id)
    elif connection.is_enabled and not payload.confirm_active:
        live = notices.still_for_sale(db, connection.sales_venue_id)
        if live:
            venue = db.get_one(SalesVenue, connection.sales_venue_id)
            detail = (
                f"{notices.still_for_sale_text(live, venue.name)}; "
                "ccweb will stop finding their sales"
            )
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=MarketplaceStillForSaleOut(
                    detail=detail, still_for_sale=live
                ).model_dump(mode="json"),
            )
    connection.settings = chosen
    connection.is_enabled = enabled
    commit(db, _STALE)
    db.refresh(connection)
    return _out(db, connection)


@router.post("/{connection_id}/check")
def check_marketplace(
    connection_id: int, db: DbSession, _admin: AdminUser, clients: MarketClients
) -> MarketplaceCheckOut:
    """Check now: one order check of this connection (`order_check.check_once`).

    409 while another check of it runs -- the periodic one, or another
    Check now.
    """
    _found(db, connection_id)
    db.commit()
    try:
        result = order_check.check_once(
            lambda: nullcontext(db), connection_id, client_for=clients, now=utcnow()
        )
    except order_check.CheckRunning:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A check is already running"
        ) from None
    return MarketplaceCheckOut(
        recorded=result.recorded,
        attention=result.attention,
        retried=result.retried,
        error=result.error,
    )


# --- orders --------------------------------------------------------------------


@orders_router.post("/{order_id}/dismiss")
def dismiss_marketplace_order(
    order_id: int, db: DbSession, _admin: AdminUser
) -> MarketplaceOrderOut:
    """The owner has looked at the order: it leaves the page's attention list."""
    order = found_or_404(db.get(MarketplaceOrder, order_id), "No such order")
    if order.dismissed_at is None:
        order.dismissed_at = utcnow()
        commit(db, "This order was changed by someone else. Reload.")
        db.refresh(order)
    return _order_out(order)
