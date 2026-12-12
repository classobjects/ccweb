# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The shape of a Friedberg number, checked where one is saved or confirmed.

Only the *form* is known here -- a Military Payment Certificate's `M`,
digits, an optional letter, a district or a National's type, a mule's
`m`, a star, a seal shade --
never which number belongs to which
note: that mapping is the publisher's arrangement, which
`docs/reference-data.md` forbids shipping. The form is what
catches a slip: `9907-` pasted for `9907-L`, a
stray space, or a `Fr. ` prefix that one row of the catalog carried and the
rest did not.

`frontend/src/management/friedberg-format.js` applies the same rule as the
number is typed; this module is the one that holds.
"""

from __future__ import annotations

import re

__all__ = [
    "CHARTER_TYPE_SQL",
    "DISTRICT_SQL_PATTERN",
    "TYPE_SQL_PATTERN",
    "fr_charter_type",
    "fr_district",
    "fr_problem",
    "fr_traits",
    "fr_variety",
    "normalize_fr",
    "seal_shade",
]

#: `Fr.`, `Fr#`, `FR-`, `Fr. #` -- a label for the number, not part of it --
#: taken off only where digits follow, or an MPC's `M` and digits, so a word
#: starting "fr" is left whole. The digit is `0` to `9` only -- `(?a:...)`
#: holds `\d` to ASCII without narrowing the space before it, which stays any
#: script's.
_PREFIX = re.compile(r"^fr[\s.#-]*(?=m?(?a:\d))", re.IGNORECASE)
#: `M` for a Military Payment Certificate (`M801`, its replacement `M801r`),
#: 1 to 4 digits, an optional letter (`1A`), a sub-number (`sub18`, as the
#: catalog numbers a variety under its main number: `1613sub18`), a
#: district `-A` to `-L`, `m` for
#: a mule (`9907-Em`; without a district the optional letter already holds
#: it), and `*` for a star note.
#: In place of a district, `-1` or `-2` for a 1929 National Bank Note's
#: Type 1 or Type 2, as PMG writes it (`1801-1`); no mule's `m` follows it.
#: Then, after a space, `LGS` or `DGS` for a light or dark green seal --
#: `9908-B LGS`. The seal is a catalog fact of its own,
#: so the two shades are already two types; the suffix keeps their numbers
#: apart. Digits are `0` to `9` only, here and in `_PREFIX`: without
#: `re.ASCII`, `\d` would take any script's, which the console's copy of the
#: rule refuses.
_FORM = re.compile(
    r"^M?(?P<digits>\d+)[A-Za-z]?(?:sub\d{1,3})?"
    r"(?:-(?P<district>[A-L])m?|-(?P<type>[12]))?\*?(?: (?:LGS|DGS))?$",
    re.ASCII,
)
#: `_FORM`'s district for PostgreSQL, whose `substring(text, pattern)` gives
#: what the one capturing group matched: the same answer as `fr_district`,
#: for a search that has to read it from every row.
DISTRICT_SQL_PATTERN = (
    r"^M?[0-9]+[A-Za-z]?(?:sub[0-9]{1,3})?-([A-L])m?[*]?(?: (?:LGS|DGS))?$"
)
#: `_FORM`'s National type for PostgreSQL, as `DISTRICT_SQL_PATTERN` is its
#: district: the generated `charter_type` reads it with this. Its groups are
#: plain ones, as `VARIETY_SQL`'s are: PostgreSQL refuses `(?:` in a
#: generated column's pattern, and returns the first group either way.
TYPE_SQL_PATTERN = r"-([12])[*]?( (LGS|DGS))?$"
#: The letters of a seal shade typed at the end, any case: with space before
#: them they are taken off before the rest is cleaned, and put back as
#: ` LGS` / ` DGS`.
_SHADE_LETTERS = re.compile(r"lgs|dgs", re.IGNORECASE)
#: A district with a mule's `m`, the star typed either side of it: kept as
#: `Em*`, the `m` lower-case so capitalizing the district cannot turn it into
#: a second district letter.
_MULE_DISTRICT = re.compile(r"(?P<district>[a-l])(?P<a>\*?)m(?P<b>\*?)", re.IGNORECASE)
#: The optional letter after the digits, kept in capitals: the number is
#: unique as text, so `12a` and `12A` must be one number. An `m` there is a
#: mule's whichever case it was typed in, and stays lower-case, as it does
#: after a district. An MPC's `M` is a capital, and the letter after its
#: digits lower-case, as the catalog writes a replacement: `M801r`.
#: Not taken when `sub` and a digit follow: that `s` starts a sub-number.
_LETTER = re.compile(r"^([Mm]?)(\d+)(?!sub\d)([A-Za-z]?)", re.ASCII)
#: `sub` before a sub-number's digits, any case and spacing: kept as
#: `sub`, lower-case and closed up, so `1613 SUB 18` is `1613sub18`.
_SUB = re.compile(r"\s*sub\s*(?=\d)", re.IGNORECASE | re.ASCII)


def _fold_letter(match: re.Match[str]) -> str:
    """The digits and their optional letter: capitalized, a mule's `m` lower."""
    letter = match[3].upper()
    if match[1]:
        return "M" + match[2] + letter.lower()
    return match[2] + ("m" if letter == "M" else letter)


def _close_hyphens(text: str) -> str:
    """`text` with the space on either side of each hyphen taken out.

    `9907 - L` is `9907-L`: the space ending what comes before a hyphen and
    the space starting what follows it are not part of the number. Text with
    no hyphen is returned as it is.
    """
    parts = text.split("-")
    last = len(parts) - 1
    closed = []
    for at, part in enumerate(parts):
        if at > 0:
            part = part.lstrip()
        if at < last:
            part = part.rstrip()
        closed.append(part)
    return "-".join(closed)


def _shade_at_end(text: str) -> tuple[str, str] | None:
    """What comes before a seal shade typed at the end of `text`, and its letters.

    None when `text`, already trimmed, does not end with space and then LGS
    or DGS: the letters alone, or run on to what is before them, are no
    shade.
    """
    letters = text[-3:]
    if _SHADE_LETTERS.fullmatch(letters) is None:
        return None
    before = text[:-3]
    base = before.rstrip()
    if len(base) == len(before):
        return None
    return base, letters


def normalize_fr(raw: str) -> str:
    """The number as it is kept: trimmed, unprefixed, in capitals but a mule's `m`."""
    number = raw.strip()
    shade = _shade_at_end(number)
    if shade is None:
        return _normalize_base(number)
    base, letters = shade
    return f"{_normalize_base(base)} {letters.upper()}"


def _normalize_base(raw: str) -> str:
    """The number before any seal shade, cleaned."""
    number = _close_hyphens(_PREFIX.sub("", raw.strip()))
    number = _SUB.sub("sub", number)
    number = _LETTER.sub(_fold_letter, number)
    head, hyphen, district = number.partition("-")
    if not hyphen:
        return number
    mule = _MULE_DISTRICT.fullmatch(district)
    if mule is not None:
        star = "*" if mule["a"] or mule["b"] else ""
        return f"{head}-{mule['district'].upper()}m{star}"
    return f"{head}-{district.upper()}"


#: What follows a number's digits and names a variety of its type: the
#: optional letter and a sub-number (`N` of `1613N`, `sub18` of
#: `1613sub18`). `VARIETY_SQL` is the same rule for the generated column; its
#: inner group is a plain one because SQLAlchemy reads `:sub` in `(?:sub` as a
#: bind parameter, and PostgreSQL returns the outer group either way. The
#: Python letter skips the `s` of `sub18` (as `_LETTER` does): Python takes the
#: first match that fits where PostgreSQL takes the longest, and would read
#: `1613sub18` as the variety `s`.
_VARIETY = re.compile(r"^M?\d+((?:(?!sub\d)[A-Za-z])?(?:sub\d{1,3})?)", re.ASCII)
VARIETY_SQL = (
    "coalesce(substring(fr_number from '^M?[0-9]+([A-Za-z]?(sub[0-9]{1,3})?)'), '')"
)

#: `fr_charter_type` for the generated `charter_type` column.
CHARTER_TYPE_SQL = f"CAST(substring(fr_number from '{TYPE_SQL_PATTERN}') AS integer)"


def fr_variety(number: str) -> str:
    """The variety `number` (already normalized) names, or `""` for none.

    `1613` and `1613N` -- or `1613sub18` -- can share every catalog fact and
    still be two types: the catalog numbers a variety under its main
    number. The variety is what keeps them apart in the type's identity.
    """
    match = _VARIETY.match(number)
    return match[1] if match else ""


def seal_shade(number: str) -> str | None:
    """`LGS` or `DGS` when `number` ends with a seal shade, else None."""
    match = re.search(r" (LGS|DGS)$", number)
    return match.group(1) if match else None


def fr_traits(number: str) -> tuple[bool, bool]:
    """Whether `number` is a star note's and whether it is a mule's.

    Read from the number alone, past any seal shade: a `*` ending the rest
    is a star note, an `m` before it (or ending the rest) a mule. These tell
    apart notes whose catalog facts are all the same -- a mule differs only in
    its plates, a star note only in its serial -- so they are part of a type's
    identity. The same rule, in SQL, generates `friedberg_number.is_star` and
    `is_mule`.
    """
    base = re.sub(r" (?:LGS|DGS)$", "", number)
    return base.endswith("*"), base.rstrip("*").endswith("m")


def fr_district(number: str) -> str | None:
    """The district letter `number` (already normalized) carries, or None.

    `9907-L` is district L's number whatever else is known of the note, so a
    row recorded from a note with no district on it still has one. None for
    a number without a district, and for text not in a number's form.
    `DISTRICT_SQL_PATTERN` is the same rule for a query.
    """
    match = _FORM.fullmatch(number)
    return match["district"] if match else None


def fr_charter_type(number: str) -> int | None:
    """The 1929 National type, 1 or 2, `number` (already normalized) carries.

    PMG numbers Type 1 and Type 2 of one National `1801-1` and `1801-2`:
    every other catalog fact is the same, so the type is part of the
    identity, as a star or a mule is. None for a number without one, and
    for text not in a number's form. `TYPE_SQL_PATTERN` is the same rule
    for the generated column.
    """
    match = _FORM.fullmatch(number)
    return int(match["type"]) if match and match["type"] else None


def fr_problem(number: str) -> str | None:
    """Why `number` (already normalized) is not a Friedberg number, or None."""
    if not number:
        return "A Friedberg number is needed."
    if number.endswith("-"):
        return f"{number} ends with a hyphen: its district letter or type is missing."
    # `fullmatch`: `$` alone would let a trailing line break through.
    match = _FORM.fullmatch(number)
    if match is None:
        return (
            f"{number} is not in the form of a Friedberg number: M for a Military "
            "Payment Certificate, then digits, then an optional letter, then sub "
            "and up to 3 digits for a sub-number, then -A "
            "to -L for a district and m for a mule, or -1 or -2 for a 1929 "
            "National's type, then * for a star note, "
            "then LGS or DGS for a seal shade."
        )
    digits = len(match["digits"])
    if digits > 4:
        return f"{number} has {digits} digits; a Friedberg number has 1 to 4."
    return None
