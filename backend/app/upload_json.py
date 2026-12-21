# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What an uploaded JSON file must hold before any of it is stored or sent back.

Shared by the imports of saved cert pages (`routers.pmg_certs`,
`routers.ngc_certs`).
"""

from __future__ import annotations


def storable(records: object) -> bool:
    """Whether every string in the parsed file can be stored and sent back.

    JSON can spell a NUL (the escape u0000), which PostgreSQL text refuses,
    and a lone surrogate (u+D800 on its own), which no UTF-8 response can
    carry. Walked with a list, not by recursion: the parser already bounded
    the depth, and this adds no frames of its own.
    """
    pending = [records]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str):
            if "\x00" in value:
                return False
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return False
    return True
