# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""US ZIP codes, for the ZIP Code serial designation (`app.serial_patterns`).

The list is the US Census Bureau's 2020 ZIP Code Tabulation Areas, shipped in
`backend/data/us_zip_codes.txt`; that file's header names the source, which
is public domain (`docs/reference-data.md`). A ZCTA approximates a ZIP code
where people live, so a PO-box-only or single-business ZIP is not on it: the
designation can miss one of those, and never names a number that is no
place.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

__all__ = ["ZIP_FILE", "is_zip_code"]

ZIP_FILE = Path(__file__).resolve().parents[1] / "data" / "us_zip_codes.txt"


@cache
def _codes() -> frozenset[str]:
    """Every code in the file, read once: lines that are not `#` comments."""
    lines = ZIP_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.strip() for line in lines if line.strip() and not line.startswith("#")
    )


def is_zip_code(digits: str) -> bool:
    """Whether these five digits are a US ZIP code."""
    return len(digits) == 5 and digits in _codes()
