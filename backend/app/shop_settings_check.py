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

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from .config import settings
from .media_check import startup_session
from .models import ItemKind

__all__ = ["check_at_startup"]

_log = logging.getLogger(__name__)


def check_at_startup(provide: Callable[[], object]) -> None:
    """Raise `RuntimeError` naming an exempt kind code no `item_kind` row has."""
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
