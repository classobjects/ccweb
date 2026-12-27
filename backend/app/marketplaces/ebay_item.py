# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""An item's condition and item specifics in the words eBay's category asks for.

eBay says, per category, which conditions it takes, which **condition
descriptors** a coin must carry (grader, letter grade, numerical grade,
certification number; or, ungraded, one of four conditions) and which
**aspects** (item specifics) a listing must fill in. Every id sent is read
from eBay's answer for the category and matched by its name; none is kept
here, so a list eBay changes needs no change to ccweb.

A fact ccweb does not hold is never made up: what eBay requires and ccweb
cannot say raises `Refused`, naming it.
"""

from __future__ import annotations

import re
from typing import Any

from .base import ItemFacts, Refused

__all__ = ["aspects", "condition"]

GRADED = "2750"
UNGRADED = "4000"
#: eBay's condition ids, as the Inventory API names each.
_CONDITIONS = {
    "1000": "NEW",
    "1500": "NEW_OTHER",
    "2750": "LIKE_NEW",
    "3000": "USED_EXCELLENT",
    "4000": "USED_VERY_GOOD",
    "5000": "USED_GOOD",
    "6000": "USED_ACCEPTABLE",
}
#: What to say where a category has plain conditions, the likeliest first: a
#: collectible is pre-owned, so "new" is said only where nothing else is taken.
_PLAIN = ("4000", "3000", "5000", "6000", "1500", "1000")
#: A certification number's longest, as eBay's documentation gives it.
_CERT_MAX = 30

#: The lowest Sheldon number of each letter grade, and the letters for it.
_LETTERS: tuple[tuple[int, frozenset[str]], ...] = (
    (60, frozenset({"MS", "PR", "PF"})),
    (50, frozenset({"AU"})),
    (40, frozenset({"EF", "EX", "XF"})),
    (20, frozenset({"VF"})),
    (12, frozenset({"F"})),
    (8, frozenset({"VG"})),
    (4, frozenset({"G"})),
    (3, frozenset({"AG"})),
    (2, frozenset({"FR"})),
    (1, frozenset({"P", "PO"})),
)
#: The start of each ungraded condition's name, by its lowest Sheldon number.
_UNGRADED = (
    (60, "uncirculated"),
    (40, "extremely fine"),
    (12, "fine"),
    (1, "below"),
)


def _tokens(text: str) -> set[str]:
    """The words of a name, in capitals: 'MS/PR' is MS and PR."""
    return {word.upper() for word in re.findall(r"[A-Za-z0-9]+", text)}


def _plain(text: str) -> str:
    """A name without case, spaces or punctuation, to compare by."""
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _values(descriptor: dict[str, Any]) -> list[tuple[str, str]]:
    """A descriptor's values as (id, name)."""
    return [
        (
            str(value.get("conditionDescriptorValueId") or ""),
            str(value.get("conditionDescriptorValueName") or ""),
        )
        for value in descriptor.get("conditionDescriptorValues") or []
    ]


def _required(descriptor: dict[str, Any]) -> bool:
    """Whether eBay refuses a listing without this descriptor."""
    constraint = descriptor.get("conditionDescriptorConstraint") or {}
    return constraint.get("usage") == "REQUIRED"


def _grader_value(descriptor: dict[str, Any], grader: str) -> str | None:
    """The grader's value id: its own, else eBay's "Other"."""
    values = _values(descriptor)
    for wanted in (grader.upper(), "OTHER"):
        for key, name in values:
            if wanted in _tokens(name):
                return key
    return None


def _letter_value(descriptor: dict[str, Any], number: int) -> str | None:
    """The value id of the letter grade the number falls in."""
    letters = next(names for low, names in _LETTERS if number >= low)
    for key, name in _values(descriptor):
        if letters & _tokens(name):
            return key
    return None


def _number_value(descriptor: dict[str, Any], number: int) -> str | None:
    """The value id of the grade's number."""
    for key, name in _values(descriptor):
        if str(number) in _tokens(name):
            return key
    return None


def _graded(
    descriptors: list[dict[str, Any]], facts: ItemFacts
) -> list[dict[str, Any]]:
    """The descriptors of a certified coin."""
    number = facts.grade_number
    if number is None or number < 1:
        raise Refused("eBay needs the number of a graded coin's grade")
    sent: list[dict[str, Any]] = []
    for descriptor in descriptors:
        name = str(descriptor.get("conditionDescriptorName") or "")
        words = name.casefold()
        key = str(descriptor.get("conditionDescriptorId") or "")
        value: str | None = None
        if "certification" in words:
            if facts.cert_number:
                sent.append(
                    {"name": key, "additionalInfo": facts.cert_number[:_CERT_MAX]}
                )
                continue
        elif "grader" in words:
            value = _grader_value(descriptor, facts.grader or "")
        elif "letter" in words:
            value = _letter_value(descriptor, number)
        elif "grade" in words:
            value = _number_value(descriptor, number)
        if value:
            sent.append({"name": key, "values": [value]})
        elif _required(descriptor):
            raise Refused(f"eBay needs the coin's {name}, which ccweb cannot give")
    return sent


def _ungraded(
    descriptors: list[dict[str, Any]], facts: ItemFacts
) -> list[dict[str, Any]]:
    """The one descriptor of a coin no service has graded."""
    number = facts.grade_number
    if number is None or number < 1:
        raise Refused(
            "eBay needs the condition of an ungraded coin; give the item a grade"
        )
    start = next(name for low, name in _UNGRADED if number >= low)
    for descriptor in descriptors:
        for key, name in _values(descriptor):
            if name.casefold().startswith(start):
                return [
                    {
                        "name": str(descriptor.get("conditionDescriptorId") or ""),
                        "values": [key],
                    }
                ]
    raise Refused("eBay's list of ungraded coin conditions has changed")


def condition(
    policy: dict[str, Any], facts: ItemFacts
) -> tuple[str | None, list[dict[str, Any]]]:
    """The condition to send for an item, and its descriptors.

    `policy` is eBay's `ItemConditionPolicy` for the category. None is a
    category that takes no condition at all.
    """
    taken = {
        str(each.get("conditionId") or ""): each
        for each in policy.get("itemConditions") or []
    }
    wanted = GRADED if facts.grader else UNGRADED
    descriptors = (taken.get(wanted) or {}).get("conditionDescriptors") or []
    if descriptors:
        make = _graded if facts.grader else _ungraded
        return _CONDITIONS[wanted], make(descriptors, facts)
    for key in (wanted, *_PLAIN):
        if key in taken:
            return _CONDITIONS[key], []
    if policy.get("itemConditionRequired"):
        raise Refused("eBay's category takes no condition ccweb can give")
    return None, []


def _known(facts: ItemFacts) -> dict[str, list[str]]:
    """What ccweb can say for each aspect, by plain name, the best wording first."""
    number = facts.grade_number
    grade: list[str] = []
    if number is not None:
        plus = "+" if facts.grade_plus else ""
        grade = [f"{facts.grade_prefix} {number}{plus}".strip(), str(number)]
    elif not facts.grader and not facts.mixed_grading:
        grade = ["Ungraded"]
    circulated = (
        [] if number is None else ["Uncirculated" if number >= 60 else "Circulated"]
    )
    # eBay names the United States both ways in different lists.
    country = [facts.country] if facts.country else []
    if facts.country and _plain(facts.country) in {"us", "usa", "unitedstates"}:
        country = ["United States", "United States of America"]
    metal = [facts.metal] if facts.metal else []
    certified = [facts.grader] if facts.grader else ["Uncertified"]
    known: dict[str, list[str]] = {
        "Certification": [] if facts.mixed_grading else certified,
        "Certification Number": [facts.cert_number] if facts.cert_number else [],
        "Circulated/Uncirculated": circulated,
        "Composition": metal,
        "Metal": metal,
        "Country": country,
        "Country/Region": country,
        "Country of Origin": country,
        "Country/Region of Manufacture": country,
        "Denomination": [facts.denomination] if facts.denomination else [],
        "Fineness": [facts.fineness] if facts.fineness else [],
        "Grade": grade,
        "Mint": [facts.mint] if facts.mint else [],
        "Mint Location": [facts.mint] if facts.mint else [],
        "Strike Type": [facts.strike] if facts.strike else [],
        "Year": [str(facts.year)] if facts.year is not None else [],
        "Year of Issue": [str(facts.year)] if facts.year is not None else [],
    }
    return {_plain(name): values for name, values in known.items()}


def aspects(listed: list[dict[str, Any]], facts: ItemFacts) -> dict[str, list[str]]:
    """The item specifics to send: what the category lists and ccweb knows.

    `listed` is eBay's `aspects` for the category. One that takes only its
    own values is sent in eBay's wording, or left out when none matches.
    """
    known = _known(facts)
    sent: dict[str, list[str]] = {}
    missing: list[str] = []
    for aspect in listed:
        name = str(aspect.get("localizedAspectName") or "")
        rules = aspect.get("aspectConstraint") or {}
        candidates = known.get(_plain(name), [])
        theirs = {
            _plain(str(each.get("localizedValue") or "")): str(each["localizedValue"])
            for each in aspect.get("aspectValues") or []
            if each.get("localizedValue")
        }
        value = next(
            (theirs[_plain(each)] for each in candidates if _plain(each) in theirs),
            None,
        )
        if value is None and candidates and rules.get("aspectMode") != "SELECTION_ONLY":
            value = candidates[0]
        longest = rules.get("aspectMaxLength")
        if value and isinstance(longest, int) and len(value) > longest > 0:
            value = None
        if value:
            sent[name] = [value]
        elif rules.get("aspectRequired"):
            missing.append(name)
    if missing:
        raise Refused(
            f"eBay's category needs {', '.join(missing)}, which ccweb does not "
            "have for this item"
        )
    return sent
