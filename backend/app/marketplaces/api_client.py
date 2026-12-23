# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What the marketplace clients share: HTTP, sealed tokens and safe errors.

`ApiClient` holds the HTTP connections for one `MarketplaceConnection`, opens
and seals its tokens, and turns a failed call into the right
`MarketplaceError`. No token, app secret or Authorization header reaches an
exception, a log line or `repr`: error text is built from the operation, the
HTTP status and the marketplace's own short error, with every secret this
client knows removed.

A provider module (`etsy`, `ebay`) subclasses it with its calls, its token
renewal and where its error text is (`_error_field`).
"""

from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Self

import httpx

from ..config import Settings, settings
from ..models.marketplaces import MarketplaceConnection
from . import sealing
from .base import MarketplaceError, RateLimited, Refused, SignedOut, Unreachable

__all__ = ["ApiClient"]

_TIMEOUT = 20.0
_REFRESH_MARGIN = timedelta(seconds=60)
_DEFAULT_RETRY_AFTER = 60.0
_ERROR_TEXT_MAX = 200
_HIDDEN = "[hidden]"
#: 4xx answers about the sign-in, not the listing sent.
_NOT_THE_LISTING = frozenset({401, 403})


def _utc_now() -> datetime:
    """The current time, in UTC."""
    return datetime.now(UTC)


class ApiClient(ABC):
    """The parts of a marketplace client that do not depend on the marketplace."""

    #: The marketplace as messages name it.
    NAME: ClassVar[str]

    def __init__(
        self,
        connection: MarketplaceConnection,
        *,
        transport: httpx.BaseTransport | None = None,
        config: Settings = settings,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        """Use `connection`'s tokens and choices; tests pass a mock `transport`."""
        self._connection = connection
        self._config = config
        self._now = now
        self._http = httpx.Client(transport=transport, timeout=_TIMEOUT)
        # Plain secrets this client knows, removed from any error text.
        self._secrets: set[str] = {
            secret
            for secret in (config.etsy_shared_secret, config.ebay_client_secret)
            if secret
        }

    def __repr__(self) -> str:
        """The shop only: never a token or key."""
        return f"{type(self).__name__}(shop_id={self._connection.shop_id!r})"

    def __enter__(self) -> Self:
        """Use as a context manager that closes the HTTP client."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the HTTP client."""
        self.close()

    def close(self) -> None:
        """Release the HTTP connections."""
        self._http.close()

    # --- what each marketplace says for itself ----------------------------------

    @abstractmethod
    def _error_field(self, response: httpx.Response) -> str:
        """The marketplace's own short error in an answer, safe; '' when none."""

    @abstractmethod
    def _refresh(self) -> None:
        """Trade the refresh token for a new access token, sealed on the connection."""

    # --- tokens -------------------------------------------------------------------

    def _unseal(self, sealed: str) -> str:
        """A stored token in clear, remembered so error text can hide it."""
        try:
            plain = sealing.unseal(sealed, config=self._config)
        except sealing.SealError as exc:
            raise MarketplaceError(str(exc)) from None
        self._secrets.add(plain)
        return plain

    def _seal(self, plain: str) -> str:
        """A token sealed for storage."""
        self._secrets.add(plain)
        try:
            return sealing.seal(plain, config=self._config)
        except sealing.SealError as exc:
            raise MarketplaceError(str(exc)) from None

    def _access_token(self, *, force_refresh: bool = False) -> str:
        """A usable access token, refreshed when near expiry or forced."""
        connection = self._connection
        if connection.signed_out or not connection.refresh_token_enc:
            raise SignedOut(
                f"{self.NAME} is signed out; connect {self.NAME} again "
                "on the Marketplaces page"
            )
        expires = connection.access_expires_at
        if (
            force_refresh
            or not connection.access_token_enc
            or expires is None
            or expires - _REFRESH_MARGIN <= self._now()
        ):
            self._refresh()
        return self._unseal(connection.access_token_enc or "")

    def _keep_tokens(self, data: dict[str, Any], operation: str, *, new: bool) -> None:
        """Seal a token answer onto the connection.

        `new` is a sign-in, which must bring a refresh token; a renewal may
        bring one, and keeps the stored one when it does not.
        """
        access, refresh = data.get("access_token"), data.get("refresh_token")
        if not isinstance(access, str) or not access:
            raise MarketplaceError(
                f"{self.NAME} {operation} answered without an access token"
            )
        has_refresh = isinstance(refresh, str) and bool(refresh)
        if new and not has_refresh:
            raise MarketplaceError(
                f"{self.NAME} {operation} answered without a refresh token"
            )
        connection = self._connection
        connection.access_token_enc = self._seal(access)
        if has_refresh:
            connection.refresh_token_enc = self._seal(str(refresh))
        connection.access_expires_at = self._now() + timedelta(
            seconds=self._lifetime(data)
        )

    @staticmethod
    def _lifetime(data: dict[str, Any]) -> int:
        """How many seconds a token answer says its access token lasts."""
        try:
            return int(data.get("expires_in") or 3600)
        except (TypeError, ValueError):
            return 3600

    # --- HTTP ---------------------------------------------------------------------

    def _send(self, request: httpx.Request, operation: str) -> httpx.Response:
        """Send one request, mapping transport failures to `Unreachable`."""
        try:
            return self._http.send(request)
        except httpx.HTTPError as exc:
            raise Unreachable(
                f"{self.NAME} {operation} unreachable: {type(exc).__name__}"
            ) from None

    def _check(
        self, response: httpx.Response, operation: str, *, refusable: bool = False
    ) -> None:
        """Raise for a failed call: RateLimited for 429, else MarketplaceError.

        With `refusable`, a 4xx other than 401, 403 and 429 raises `Refused`.
        """
        if response.status_code == 429:
            try:
                wait = float(response.headers.get("retry-after", ""))
            except ValueError:
                wait = _DEFAULT_RETRY_AFTER
            raise RateLimited(
                f"{self.NAME} {operation}: rate limited, retry after {wait:g} s",
                retry_after=wait,
            )
        if response.status_code >= 400:
            text = f"{self.NAME} {operation} failed: HTTP {response.status_code}"
            error = self._error_field(response)
            if error:
                text += f" {error}"
            status = response.status_code
            if refusable and status < 500 and status not in _NOT_THE_LISTING:
                raise Refused(text, status=status)
            raise MarketplaceError(text, status=status)

    def _short(self, text: str, limit: int = _ERROR_TEXT_MAX) -> str:
        """`text` on one line, its secrets removed, cut to `limit`."""
        return self._safe(" ".join(text.split()))[:limit]

    def _safe(self, text: str) -> str:
        """`text` with every secret this client knows replaced.

        The stored tokens count even when this client has not used them yet.
        """
        for sealed in (
            self._connection.access_token_enc,
            self._connection.refresh_token_enc,
        ):
            if sealed:
                # A token that cannot be unsealed cannot leak either.
                with contextlib.suppress(sealing.SealError):
                    self._secrets.add(sealing.unseal(sealed, config=self._config))
        for secret in sorted(self._secrets, key=len, reverse=True):
            if secret:
                text = text.replace(secret, _HIDDEN)
        return text

    def _json(self, response: httpx.Response, operation: str) -> dict[str, Any]:
        """A successful response's JSON object; empty for no content (204)."""
        if not response.content:
            return {}
        try:
            data = response.json()
        except ValueError:
            raise MarketplaceError(
                f"{self.NAME} {operation} answered with no JSON"
            ) from None
        if not isinstance(data, dict):
            raise MarketplaceError(
                f"{self.NAME} {operation} answered with no JSON object"
            )
        return data
