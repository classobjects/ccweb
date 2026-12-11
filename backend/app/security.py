# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Password hashing (argon2) and JWT issuing / verification."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException, status
from pydantic import validate_email
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .models import User

_hasher = PasswordHasher()

TokenType = Literal["access", "refresh", "verify_email"]

#: How long a mailed verification link works.
VERIFICATION_LINK_HOURS = 48

#: Said for every bad link -- malformed, expired, the wrong kind, or for an
#: address the account no longer has -- so none tells which part failed.
INVALID_VERIFICATION_LINK = (
    "This link has expired or is not valid. Request a new one from your account."
)


def normalize_email(address: str) -> str:
    """An address in the form an account stores it and is looked up by.

    The validator behind `EmailStr`, so there is one answer to "which
    address is this": it lower-cases the domain and leaves the local part as
    typed. Registration, an administrator opening an account and sign-in
    all come through here; a sign-in that compared the text as typed would
    refuse the address an account was opened with. Raises `ValueError` for
    text that is not an address at all.
    """
    return validate_email(address)[1]


def normalize_email_if_valid(address: str) -> str:
    """`normalize_email`, or the text as typed when it is not an address.

    For looking an account up: one made outside registration -- the first
    administrator is -- may hold an address registration would not accept,
    and must still be found.
    """
    try:
        return normalize_email(address)
    except ValueError:
        return address


def account_by_email(db: Session, address: str) -> User | None:
    """The account this address names, whatever the case of its letters.

    `Bob@example.com` and `bob@example.com` reach one mailbox in practice,
    so they are one account: sign-in finds it either way, and registration
    refuses the second spelling as taken. The database holds the same rule
    (`uq_users_email`, a unique index on the lowered address), so two
    spellings cannot exist side by side even when two sign-ups race.
    """
    return db.scalar(
        select(User)
        .where(func.lower(User.email) == address.lower())
        .order_by(User.id)
        .limit(1)
    )


def hash_password(plain: str) -> str:
    """Hash a password with argon2, salt included in the returned digest."""
    return _hasher.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """Check a password against a stored hash.

    Returns False for a malformed hash as well as a wrong password: a
    corrupted stored value must not authenticate anyone, and must not raise
    into the caller either.
    """
    try:
        _hasher.verify(hashed, plain)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return True


#: A hash that belongs to no account, for a sign-in naming an address that
#: has none: verifying the typed password against it costs what verifying
#: against a real hash costs, so how long a refusal takes does not say whether
#: the address is known. Made once, by the hasher real passwords use, so its
#: parameters are theirs; from a fixed word and not a secret, because what it
#: hashes is of no consequence -- a match against it signs nobody in.
UNKNOWN_ACCOUNT_HASH = _hasher.hash("no account holds this password")


def needs_rehash(hashed: str) -> bool:
    """True when argon2 parameters have changed since this hash was made."""
    try:
        return _hasher.check_needs_rehash(hashed)
    except InvalidHashError:
        return False


def _create_token(
    subject: str,
    token_type: TokenType,
    expires: timedelta,
    token_version: int,
    claims: dict[str, Any] | None = None,
) -> str:
    """Issue a signed JWT carrying its own type.

    The type is inside the payload so an access token cannot be presented
    where a refresh token is required, or the reverse -- the two have very
    different lifetimes and a swap would silently extend one of them.
    """
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,  # must be a string per RFC 7519
        "type": token_type,
        "iat": now,
        "exp": now + expires,
        "jti": uuid.uuid4().hex,
        # Checked against the user row on every request. A password change
        # bumps the stored value, which invalidates every token issued before
        # it -- the only revocation available without a token store.
        "tv": token_version,
        **(claims or {}),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: int, token_version: int = 1) -> str:
    """A short-lived token for ordinary requests."""
    return _create_token(
        str(user_id),
        "access",
        timedelta(minutes=settings.access_token_expire_minutes),
        token_version,
    )


def create_refresh_token(user_id: int, token_version: int = 1) -> str:
    """A long-lived token whose only use is obtaining a new access token."""
    return _create_token(
        str(user_id),
        "refresh",
        timedelta(days=settings.refresh_token_expire_days),
        token_version,
    )


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    """Decode and validate a token, raising jwt exceptions on failure.

    An access token is not accepted where a refresh token is required and
    vice versa, so a leaked short-lived token cannot be used to mint new ones.
    """
    payload = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(
            f"expected a {expected_type} token, got {payload.get('type')!r}"
        )
    return payload


def create_verification_token(user: User) -> str:
    """The token a mailed link carries: this account, at this address.

    The address is inside it (`em`), so a link mailed to an address the
    account has since left verifies nothing.
    """
    return _create_token(
        str(user.id),
        "verify_email",
        timedelta(hours=VERIFICATION_LINK_HOURS),
        user.token_version,
        {"em": normalize_email_if_valid(user.email)},
    )


def verified_user(db: Session, token: str) -> User:
    """The account a verification link names, or a 400 for any link that fails.

    Bad, expired, of another kind, for a missing account, or for an address
    the account no longer has: one refusal for all.
    """
    refusal = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_VERIFICATION_LINK
    )
    try:
        decoded = decode_token(token, expected_type="verify_email")
        user = db.get(User, int(decoded["sub"]))
        address = decoded["em"]
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise refusal from None
    if user is None or address != normalize_email_if_valid(user.email):
        raise refusal
    return user
