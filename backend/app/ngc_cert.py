# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""NGC's certificate numbers, and its cert-lookup pages as the owner saved them.

The pages are read by the console's NGC certs import (`routers.ngc_certs`),
from the files the owner's own browser saved; nothing here fetches a page
or an image (docs/reference-data.md).

A saved file is a JSON list with one record per cert-lookup page, in one of
two shapes:

* `{"path", "read", "found", "imgs", "text"[, "calls"]}`: `read` is the day
  the page was read (`YYYY-MM-DD`); `found` is false when NGC does not know
  the certificate, and the cert is then only in `path`
  (`/certlookup/<cert>/<grade>/`).
* `{"path", "status", "title", "imgs", "text"}`: an earlier capture, with
  no day and no `found`. Many of these are NGC's "activity limit" page and
  hold no certificate at all.

`text` is the page's visible text, whitespace collapsed. Every page of the
earlier shape carries NGC's hidden messages and its search form ("Cert #
Hyphens are not required. Grade NGCX 70 69 ...") ahead of the certificate,
so only the block from "Cert # <number> Description" on is the coin's.
In it, in order: the description, the grade, the grade date, an optional
pedigree and label, the price guide value ("$40.00", "$25.00*" or "Not
Available"), and "Total Graded by NGC", optionally a signature, then "In
<grade>: <count> In Higher Grades: <count>" -- or "View", "Not Available",
or in the earlier shape an unrendered template, none of which is a count.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from . import grades

#: Where NGC keeps a coin's photographs; each has a folder of its own.
IMAGE_HOST = "https://ccg-imaging-ngc-coins-production.s3.amazonaws.com/"

#: A side of the coin.
CoinSide = Literal["obverse", "reverse"]

#: NGC's file for each side. Unlike PMG's, named as the side it shows.
NGC_FILE: dict[CoinSide, str] = {"obverse": "OBV", "reverse": "REV"}

#: The most of a page's coin block read. A real one is under 1 KB.
MAX_BLOCK = 20_000

#: An NGC certificate as its page prints it: six or seven digits, a hyphen,
#: three.
_CERT = r"\d{6,7}-\d{3}"

#: A full-size photograph of one side, as the page links it: any folder on
#: NGC's image host, `NGC<cert>_OBV.jpg` in either case. A thumbnail
#: (`_OBV@200X300.JPG`, `TN_NGC...`) is not one.
_IMAGE = re.compile(
    rf"{re.escape(IMAGE_HOST)}[0-9A-Za-z-]+/NGC({_CERT})_(OBV|REV)\.jpg",
    re.IGNORECASE,
)

_BLOCK_START = re.compile(rf"Cert # ({_CERT}) Description ")
_BLOCK_ENDS = ("Research this coin", "If the information", "NGC Price Guide Disclaimer")
_DESCRIBED = re.compile(r"Description (.*?) Grade (.*?) Grade Date")
_PRICE = re.compile(r"Price Guide Value (\$([\d,]+(?:\.\d{1,2})?)\*?|Not Available)")
_POPULATION = re.compile(
    r"Total Graded by NGC(?: \([^)]*\))? In [^:]+?: ([\d,]+)"
    r"(?: In Higher Grades: ([\d,]+))?"
)
_PATH = re.compile(r"/certlookup/([^/]+)/")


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


def image_cert(url: str, side: CoinSide) -> str | None:
    """The cert a full-size image address of one side names; None if not one.

    Only an address a saved page could have given and `parse_record` keeps:
    on NGC's image host, the full-size file of that side.
    """
    found = _IMAGE.fullmatch(url)
    if found is None or found.group(2).upper() != NGC_FILE[side]:
        return None
    return found.group(1)


class NotACertPage(ValueError):
    """A saved record that holds no certificate's details, and why."""


@dataclass(frozen=True)
class NgcPage:
    """What one saved cert-lookup page says about its coin."""

    #: As NGC prints it, `3803081-010`.
    cert: str
    #: False when NGC said it does not know the certificate.
    found: bool
    #: The day the page was read; None for a capture that did not say.
    read: date | None
    description: str = ""
    #: NGC's grade as its page gives it: "MS 69", "PF 70 ULTRA CAMEO".
    grade: str = ""
    #: The guide value in dollars, and as printed ("$25.00*"); None and ""
    #: when the page gives none.
    price_guide: Decimal | None = None
    price_guide_text: str = ""
    population: int | None = None
    higher: int | None = None
    #: The full-size photographs the page links; empty where it links none.
    image_front_url: str = ""
    image_back_url: str = ""


def _count(text: str) -> int:
    """A population figure such as `1,634`."""
    return int(text.replace(",", ""))


def _read_day(record: dict[str, object]) -> date | None:
    """The record's `read` day; None when it has none."""
    read = record.get("read")
    if read is None:
        return None
    try:
        return date.fromisoformat(str(read))
    except ValueError as exc:
        raise NotACertPage(f"its read day {read!r} is not a date") from exc


def _not_found(record: dict[str, object], read: date | None) -> NgcPage:
    """A page on which NGC said it does not know the certificate."""
    found = _PATH.match(str(record.get("path") or ""))
    cert = as_ngc_prints(found.group(1).replace("-", "")) if found else ""
    if not re.fullmatch(_CERT, cert):
        raise NotACertPage("NGC did not find it, and its path names no certificate")
    return NgcPage(cert=cert, found=False, read=read)


def _images(record: dict[str, object], cert: str) -> tuple[str, str]:
    """The full-size obverse and reverse the page links for `cert`."""
    sides: dict[str, str] = {}
    images = record.get("imgs")
    for url in images if isinstance(images, list) else []:
        found = _IMAGE.fullmatch(str(url))
        if found and found.group(1) == cert:
            sides.setdefault(found.group(2).upper(), str(url))
    return sides.get("OBV", ""), sides.get("REV", "")


def parse_record(record: dict[str, object]) -> NgcPage:
    """One saved record as an NgcPage; NotACertPage if it holds no certificate."""
    read = _read_day(record)
    if record.get("found") is False:
        return _not_found(record, read)
    text = str(record.get("text") or "")
    start = _BLOCK_START.search(text)
    if start is None:
        raise NotACertPage("the page holds no certificate (a refused or empty page)")
    block = text[start.start() :][:MAX_BLOCK]
    ends = [at for at in (block.find(end) for end in _BLOCK_ENDS) if at > 0]
    block = block[: min(ends)] if ends else block
    cert = start.group(1)
    described = _DESCRIBED.search(block)
    if described is None:
        raise NotACertPage(f"certificate {cert} has no description and grade")
    price = _PRICE.search(block)
    population = _POPULATION.search(block)
    front, back = _images(record, cert)
    return NgcPage(
        cert=cert,
        found=True,
        read=read,
        description=described.group(1).strip(),
        grade=described.group(2).strip(),
        price_guide=(
            Decimal(price.group(2).replace(",", ""))
            if price and price.group(2)
            else None
        ),
        price_guide_text=price.group(1) if price else "",
        population=_count(population.group(1)) if population else None,
        higher=(
            _count(population.group(2)) if population and population.group(2) else None
        ),
        image_front_url=front,
        image_back_url=back,
    )


def cert_key(cert: str) -> str:
    """A cert number as matched: `3803081-010` and a typed `3803081010` agree."""
    return re.sub(r"[\s-]", "", cert)


@dataclass(frozen=True)
class Skipped:
    """A record no certificate was read from: which file, which record, why."""

    file: int
    record: int
    reason: str


@dataclass(frozen=True)
class Reading:
    """Every saved file read together: the latest page of each certificate."""

    #: By `cert_key`.
    pages: dict[str, NgcPage]
    #: The file each page came from, by `cert_key`: its place in the list.
    source: dict[str, int]
    records: int
    skipped: list[Skipped]


def read_files(files: list[object]) -> Reading:
    """The parsed JSON of each saved file, read together.

    Each must be a list of records, or it is a ValueError: it is not what
    the console script saves. When several records name one certificate,
    the one read latest wins; a record with no day counts as read before
    any with one, and of two read the same day the later one -- a later
    file, or later in its file -- wins.
    """
    best: dict[str, tuple[tuple[date, int], NgcPage, int]] = {}
    skipped: list[Skipped] = []
    records = 0
    for at, records_of in enumerate(files):
        if not isinstance(records_of, list):
            raise ValueError("not the console script's list of pages")
        for index, record in enumerate(records_of):
            records += 1
            if not isinstance(record, dict):
                skipped.append(Skipped(at, index, "it is not a saved page"))
                continue
            try:
                page = parse_record(record)
            except NotACertPage as exc:
                skipped.append(Skipped(at, index, str(exc)))
                continue
            rank = (page.read or date.min, records)
            key = cert_key(page.cert)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, page, at)
    return Reading(
        pages={key: page for key, (_rank, page, _at) in best.items()},
        source={key: at for key, (_rank, _page, at) in best.items()},
        records=records,
        skipped=skipped,
    )


#: A Sheldon grade at the head of NGC's: "PF 69", "MS 64+", ahead of any
#: designation ("ULTRA CAMEO", "FB").
_NGC_GRADE = re.compile(r"(MS|PF|PR|SP|AU|XF|EF|VF|VG|AG|FR|PO|F|G|P) ?(\d{1,2})(\+?)")


def ngc_grade(text: str) -> grades.Split | None:
    """NGC's grade as a strike type and grade code: "PF 69 ULTRA CAMEO" is proof, 69.

    None for a grade with no Sheldon number at its head -- "GEM
    UNCIRCULATED", "FIRST DAY OF ISSUE", a reverse proof's "RP 69" -- so that
    no comparison is guessed from it.
    """
    found = _NGC_GRADE.match(text.strip().upper())
    if found is None or not re.match(r"(\s|$)", text.strip().upper()[found.end() :]):
        return None
    prefix, number, plus = found.groups()
    return grades.split(f"{prefix}{number}{plus}")
