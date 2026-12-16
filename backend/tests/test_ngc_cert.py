# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""NGC's certificate numbers, as NGC writes them."""

from __future__ import annotations

import pytest
from app.ngc_cert import as_ngc_prints


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("6586399049", "6586399-049"),
        ("165223064", "165223-064"),
        ("6586399-049", "6586399-049"),
        ("58675550", "58675550"),
        ("43067721520", "43067721520"),
        ("658639904A", "658639904A"),
    ],
)
def test_as_ngc_prints_hyphenates_only_nine_or_ten_digits(
    typed: str, stored: str
) -> None:
    assert as_ngc_prints(typed) == stored
