# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""NGC's certificate numbers, as NGC writes them."""

from __future__ import annotations

import re


def as_ngc_prints(cert: str) -> str:
    """An NGC cert number as NGC prints it: `6586399049` becomes `6586399-049`.

    NGC numbers a coin by its submission, a hyphen and its line's three
    digits. A submission has seven digits, or six on an older holder
    (`165223-064`), so nine or ten digits typed without the hyphen get it
    before the last three. Anything else is returned as it came: another
    count of digits is more likely one mistyped than one to split.
    """
    if re.fullmatch(r"[0-9]{9,10}", cert):
        return f"{cert[:-3]}-{cert[-3:]}"
    return cert
