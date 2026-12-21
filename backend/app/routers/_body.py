# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""A raw request body read up to a limit, for the routes that verify one.

A webhook's signature covers the exact bytes sent, so its route reads the
body itself rather than through a parsed model. `capped_body(limit)` is the
dependency: the body, or None once it passes `limit` bytes, read no further.
What a too-large body answers is the route's own choice.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request

__all__ = ["capped_body"]


def capped_body(limit: int) -> Callable[[Request], Awaitable[bytes | None]]:
    """A dependency giving the raw body, or None past `limit` bytes."""

    async def read(request: Request) -> bytes | None:
        """The body, or None as soon as it passes the limit."""
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    return read
