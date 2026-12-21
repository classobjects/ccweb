# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Seal the OAuth tokens kept in the database, with the key in `MARKET_TOKEN_KEY`.

A token is sealed (Fernet: AES-128-CBC with an HMAC) before it is stored and
unsealed to use it, so a copy of the database holds no usable token. Nothing
here puts a token, sealed or plain, into an error message.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from ..config import Settings, settings

__all__ = ["SealError", "seal", "unseal"]


class SealError(Exception):
    """A token could not be sealed or unsealed; the message holds no token text."""


def _fernet(config: Settings) -> Fernet:
    """The cipher for the configured key; `SealError` when there is none."""
    if not config.market_token_key:
        raise SealError("MARKET_TOKEN_KEY is not set")
    try:
        return Fernet(config.market_token_key.encode())
    except ValueError:
        raise SealError("MARKET_TOKEN_KEY is not a valid Fernet key") from None


def seal(plain: str, *, config: Settings = settings) -> str:
    """Return `plain` sealed with the configured key, as text safe to store."""
    return _fernet(config).encrypt(plain.encode()).decode()


def unseal(sealed: str, *, config: Settings = settings) -> str:
    """Return the token `sealed` holds; `SealError` when the key cannot open it."""
    try:
        return _fernet(config).decrypt(sealed.encode()).decode()
    except InvalidToken:
        raise SealError("stored marketplace token could not be read") from None
