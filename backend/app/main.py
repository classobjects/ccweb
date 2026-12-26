# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from . import (
    auctions,
    customer_data,
    default_kind_check,
    mail,
    media_check,
    offer_sweep,
    payment_sweep,
    sales_writes,
    shop_settings_check,
)
from .config import settings
from .database import get_db
from .errors import ReferenceDataMissing
from .marketplaces import order_check
from .marketplaces.oauth import AccessLogFilter
from .routers import (
    account,
    acquisitions,
    auth,
    catalog,
    conversations,
    customers,
    defaults,
    friedberg,
    image_links,
    images,
    inventory,
    item_sets,
    labels,
    lots,
    marketplaces,
    messages,
    metal_prices,
    ngc_certs,
    offers,
    orders,
    payments,
    pmg_certs,
    reference,
    reports,
    sales_venues,
    store_offers,
    users,
)
from .routers import (
    auctions as auctions_router,
)
from .routers import (
    buyer_offers as buyer_offers_router,
)

_log = logging.getLogger(__name__)
# A marketplace's return carries a one-time code in its query; keep it out of the log.
logging.getLogger("uvicorn.access").addFilter(AccessLogFilter())


@asynccontextmanager
async def _lifespan(started: FastAPI) -> AsyncIterator[None]:
    """Check the settings that name stored data before the first request.

    The photograph folder (`app.media_check`) and the starting item kind
    (`app.default_kind_check`). Then starts the mail sender, with payments
    on the payment and offer sweeps, and with marketplaces on the
    marketplace order check (`app.marketplaces.order_check`), and always the
    daily sweep of deleted customers' data (`app.customer_data`); all stop
    with the app. The
    session comes through `get_db` as any
    request's does, overrides included, so a test client checks the test
    database, never live.
    """
    provide = started.dependency_overrides.get(get_db, get_db)
    media_check.check_at_startup(provide)
    default_kind_check.check_at_startup(provide)
    shop_settings_check.check_at_startup(provide)
    sender = (
        asyncio.create_task(mail.run_sender(provide)) if settings.smtp_host else None
    )
    # Offers are paid for through PayPal: both sweeps run when payments do.
    sweepers = (
        [
            asyncio.create_task(payment_sweep.run_sweeper(provide)),
            asyncio.create_task(offer_sweep.run_sweeper(provide)),
        ]
        if settings.payments_on
        else []
    )
    # The marketplace order check runs when tokens can be unsealed.
    checker = (
        asyncio.create_task(order_check.run_checker(provide))
        if settings.marketplaces_on
        else None
    )
    data_sweeper = asyncio.create_task(customer_data.run_sweeper(provide))
    try:
        yield
    finally:
        for task in (sender, *sweepers, checker, data_sweeper):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task


app = FastAPI(
    title="ccwebdb",
    description="Numismatic and currency inventory and sales platform",
    version="0.1.0",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # A paged list carries its total in this header; a browser hides any
    # response header not named here from a cross-origin caller.
    expose_headers=["X-Total-Count"],
)


@app.middleware("http")
async def _never_stored(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Mark every answer `Cache-Control: no-store` unless its route chose.

    Without it a browser may keep an answer and, when it restores a tab or
    goes Back, replay it without asking the server: the inventory showed a
    list from before the latest purchase. An image's bytes, named for their
    content, set their own long-lived caching and keep it.
    """
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(account.router, prefix=settings.api_prefix)
app.include_router(messages.router, prefix=settings.api_prefix)
app.include_router(conversations.router, prefix=settings.api_prefix)
app.include_router(store_offers.router, prefix=settings.api_prefix)
app.include_router(buyer_offers_router.router, prefix=settings.api_prefix)
app.include_router(catalog.router, prefix=settings.api_prefix)
app.include_router(catalog.shop_router, prefix=settings.api_prefix)
app.include_router(images.router, prefix=settings.api_prefix)
app.include_router(image_links.router, prefix=settings.api_prefix)
app.include_router(inventory.router, prefix=settings.api_prefix)
app.include_router(item_sets.router, prefix=settings.api_prefix)
app.include_router(ngc_certs.router, prefix=settings.api_prefix)
app.include_router(pmg_certs.router, prefix=settings.api_prefix)
app.include_router(reference.router, prefix=settings.api_prefix)
app.include_router(defaults.router, prefix=settings.api_prefix)
app.include_router(orders.router, prefix=settings.api_prefix)
app.include_router(payments.router, prefix=settings.api_prefix)
app.include_router(payments.webhook_router, prefix=settings.api_prefix)
app.include_router(users.router, prefix=settings.api_prefix)
app.include_router(customers.router, prefix=settings.api_prefix)
app.include_router(acquisitions.vendors_router, prefix=settings.api_prefix)
app.include_router(acquisitions.sellers_router, prefix=settings.api_prefix)
app.include_router(acquisitions.purchase_orders_router, prefix=settings.api_prefix)
app.include_router(acquisitions.storage_locations_router, prefix=settings.api_prefix)
app.include_router(friedberg.friedberg_router, prefix=settings.api_prefix)
app.include_router(friedberg.item_router, prefix=settings.api_prefix)
app.include_router(sales_venues.router, prefix=settings.api_prefix)
app.include_router(marketplaces.router, prefix=settings.api_prefix)
app.include_router(marketplaces.orders_router, prefix=settings.api_prefix)
app.include_router(metal_prices.router, prefix=settings.api_prefix)
app.include_router(offers.router, prefix=settings.api_prefix)
app.include_router(lots.router, prefix=settings.api_prefix)
app.include_router(labels.router, prefix=settings.api_prefix)
app.include_router(auctions_router.router, prefix=settings.api_prefix)
app.include_router(reports.router, prefix=settings.api_prefix)


# ---------------------------------------------------------------------------
# Exception handlers (docs/specs/selling-design.md)
#
# Registered **per class**, not decided by an `except` clause's position.
# `sales_writes.SaleInputInvalid` subclasses `sales_writes.SaleRefused`, and
# `auctions.SettlementInputInvalid` subclasses `auctions.AuctionRefused` --
# each pair is bad input (422) beside a genuine conflict (409), and an
# ordered `try`/`except` reversed by a later edit would silently turn every
# 422 into a 409 with nothing catching the mistake: mypy accepts either
# order, because the narrower type is still assignable to the wider one.
#
# A registered handler has no order to get wrong. Starlette's
# `_exception_handler._lookup_exception_handler` walks the raised
# exception's `__mro__` and returns the **first class in that MRO** with a
# registered handler -- `SettlementInputInvalid`'s own entry, found before
# `AuctionRefused`'s, regardless of which was registered first or which
# `app.add_exception_handler` call appears first in this file. The hazard
# above is not merely avoided; it has no code path left to reintroduce it.
#
# `test_settlement_input_invalid_is_a_422_not_a_409` and
# `test_a_plain_auction_refused_from_settle_is_still_a_409`
# (`backend/tests/test_auctions_api.py`) are what stand behind this, the same
# way `test_sale_input_invalid_from_record_sale_is_a_422_not_a_409` stands
# behind this module's own registration for `sales_writes`' identical pair.
#
# `routers/offers.py`'s `record_listing_sale` carries no `except
# SaleInputInvalid` / `except SaleRefused` clauses of its own: it lets both
# propagate to the handlers registered here, as every `app.auctions` caller
# does, so the reversed-clause hazard is unwritable there too, not merely
# documented.
# ---------------------------------------------------------------------------


def _refusal_body(exc: Exception) -> dict[str, object]:
    """The `{detail, refused: [...]}` body every refusal in this API answers with.

    Built from the raised exception's own `refusals` attribute when it has
    one -- `auctions.AuctionRefused` and its narrower `SettlementInputInvalid`
    both do, one `auctions.AuctionRefusal` per problem `auctions.settle`
    found, `lot_number` included where the problem named one. Splitting
    `str(exc)` on `"; "` instead would be a text convention standing in for
    this structure: it breaks silently the moment any one problem's own
    words hold a semicolon, and nothing type-checks it. `str(exc)` itself is
    `detail`.

    `sales_writes.SaleRefused` and its narrower `SaleInputInvalid` carry no
    `refusals` attribute -- `record_sale_lines` stops at the first problem
    rather than collecting a grid's worth -- so `getattr` falls back to a
    `refused` list of exactly one entry, built from the plain message. That
    fallback is exact, not an approximation: a single-reason refusal *is*
    one entry, whichever class raised it.
    """
    message = str(exc)
    refusals = getattr(exc, "refusals", None)
    if refusals is None:
        return {"detail": message, "refused": [{"reason": message, "lot_number": None}]}
    return {
        "detail": message,
        "refused": [
            {"reason": refusal.reason, "lot_number": refusal.lot_number}
            for refusal in refusals
        ],
    }


def _refused(_request: Request, exc: Exception) -> JSONResponse:
    """A genuine conflict from `sales_writes` or `auctions`: 409.

    Registered for `sales_writes.SaleRefused` and `auctions.AuctionRefused`
    -- see this module's own note above on why registration, not `except`
    order, is what keeps this from ever catching the narrower sibling each
    one has.
    """
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT, content=_refusal_body(exc)
    )


def _bad_input(_request: Request, exc: Exception) -> JSONResponse:
    """Malformed input from `sales_writes` or `auctions`: 422.

    Registered for `sales_writes.SaleInputInvalid` and
    `auctions.SettlementInputInvalid`, the narrow half of each pair `_refused`
    handles the wide half of.
    """
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=_refusal_body(exc)
    )


def _server_misconfigured(request: Request, exc: Exception) -> JSONResponse:
    """A precondition the operator must fix, not a bug in one request: 500.

    `auctions._consigned_location` (reached from `consign`) and
    `sales_venues.ensure_store_venue`/`store_venue_id` each raise
    `errors.ReferenceDataMissing`, naming exactly what is missing and the
    command that fixes it -- a migrated-but-unseeded database. With no
    handler registered for it, that message would reach only the server log:
    Starlette's default handler for an exception nothing catches answers a
    bare, bodyless 500, and an operator staring at the console learns nothing
    actionable from "Internal Server Error". This handler makes the message
    reach them instead -- still a 500, because this is a server-side
    precondition and not something the request itself got wrong, but with the
    same `{"detail": ...}` shape every other refusal in this API answers
    with.

    **Registered on `errors.ReferenceDataMissing`, never on `RuntimeError`
    itself.** `RuntimeError` is also the base of `NotImplementedError` and
    `RecursionError`, and of every incidental `RuntimeError` anywhere in the
    app, shop routes included -- handling the base class would hand a
    stranger's internal message to an anonymous caller, and because
    `ExceptionMiddleware` would already have handled the exception, it would
    never reach `ServerErrorMiddleware`: no logged traceback, and
    `TestClient` would stop re-raising it, so a genuine bug that happened to
    be a `RuntimeError` would become a tidy, misleadingly-labeled 500 instead
    of the crash it was. `test_an_unrelated_runtime_error_is_not_swallowed`
    (`test_auctions_api.py`) is the regression test: a plain `RuntimeError`
    from a monkeypatched writer must still escape `TestClient` unhandled.

    **Only an administrator's request is told what is missing.**
    `sales_venues.store_venue_id` raises this from the shop's public routes
    too, and "run `alembic upgrade head` on
    this database" is an operator's instruction, not a stranger's business.
    `deps.require_admin` marks an admin request; everyone else gets a
    generic message, and the full one goes to the log either way, so the
    operator still finds it.
    """
    _log.error("server misconfigured: %s", exc)
    if getattr(request.state, "is_admin", False):
        detail = str(exc)
    else:
        detail = "The shop is not fully set up yet. Please try again later."
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": detail},
    )


def _field_conflicts(_request: Request, exc: Exception) -> JSONResponse:
    """Render `FieldConflicts` as a 409 with the per-field list beside the sentence."""
    assert isinstance(exc, inventory.FieldConflicts)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": exc.detail, "conflicts": exc.conflicts},
    )


def _combination_recorded(_request: Request, exc: Exception) -> JSONResponse:
    """Render `CombinationRecorded` as a 409 naming the row that holds it."""
    assert isinstance(exc, friedberg.CombinationRecorded)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": exc.detail, "existing": exc.existing},
    )


def _number_recorded(_request: Request, exc: Exception) -> JSONResponse:
    """Render `NumberRecorded` as a 409 carrying the row that holds it."""
    assert isinstance(exc, friedberg.NumberRecorded)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": exc.detail, "recorded": exc.recorded},
    )


#: What psycopg says, before anything reaches the server, when a text value
#: holds a NUL character -- which PostgreSQL text cannot store.
_NUL_REFUSED = "cannot contain NUL (0x00) bytes"


def _nul_in_text(_request: Request, exc: Exception) -> JSONResponse:
    """A NUL character in a value bound as text: the caller's input, a 422.

    Any text a request carries -- a search box, a filter code, a JSON
    field -- can hold a NUL, and psycopg refuses it while binding, as a
    `DataError`. Unhandled that is a 500, and the public catalog would
    answer a stranger's `?q=%00` with one. Every other `DataError` is
    re-raised, so it still reaches `ServerErrorMiddleware` as the crash it
    is, with its traceback logged; the same reasoning as
    `_server_misconfigured`'s about not handling a wide class.
    """
    if _NUL_REFUSED not in str(getattr(exc, "orig", "")):
        raise exc
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": "Text cannot contain a NUL character"},
    )


def _encodable(value: object) -> object:
    """The value with every string made UTF-8 encodable, recursively.

    A lone surrogate is written as an escape; a string without one is
    unchanged. Keys are treated the same as values.
    """
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {_encodable(k): _encodable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_encodable(item) for item in value]
    return value


def _invalid_request(_request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's own 422 for a malformed request, safe to send back.

    The default handler echoes what it rejected (`input`, a key in `loc`, a
    `ctx` value). JSON holding a lone surrogate (the escape for U+D800) is
    rejected and then cannot be encoded as UTF-8, so the answer itself failed:
    a 500 for the caller's mistake. Every string in the answer is made
    encodable first, wherever it sits.
    """
    assert isinstance(exc, RequestValidationError)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _encodable(jsonable_encoder(exc.errors()))},
    )


app.add_exception_handler(DataError, _nul_in_text)
app.add_exception_handler(RequestValidationError, _invalid_request)
app.add_exception_handler(inventory.FieldConflicts, _field_conflicts)
app.add_exception_handler(friedberg.NumberRecorded, _number_recorded)
app.add_exception_handler(friedberg.CombinationRecorded, _combination_recorded)
app.add_exception_handler(sales_writes.SaleInputInvalid, _bad_input)
app.add_exception_handler(sales_writes.SaleRefused, _refused)
app.add_exception_handler(auctions.SettlementInputInvalid, _bad_input)
app.add_exception_handler(auctions.AuctionRefused, _refused)
app.add_exception_handler(ReferenceDataMissing, _server_misconfigured)


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    """Liveness probe.

    Deliberately touches nothing, so it stays honest about the process rather
    than about the database.
    """
    return {"status": "ok"}
