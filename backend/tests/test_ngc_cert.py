# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""NGC's certificate numbers, and its saved cert-lookup pages.

Every page here is synthetic: certificates in submissions 99xxxxx, past any
NGC has issued, and image folders made up.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from app.ngc_cert import (
    IMAGE_HOST,
    CoinSide,
    NotACertPage,
    as_ngc_prints,
    image_cert,
    ngc_grade,
    parse_record,
    read_files,
)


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


FOLDER = "0123456789abcdef0123456789abcdef01234567"


def _url(cert: str, name: str, folder: str = FOLDER) -> str:
    """An address on NGC's image host."""
    return f"{IMAGE_HOST}{folder}/NGC{cert}_{name}"


TEXT = (
    "Cert # 9900001-010 Description 1992 D Columbus Quincentenary S$1 Grade MS 69 "
    "Grade Date (YYYY-MM-DD) 2013-12-16 NGC Price Guide Value $1,040.00 Total "
    "Graded by NGC In MS 69: 1,634 In Higher Grades: 517 Research this coin in NGC "
    "Coin Explorer If the information displayed above is incorrect"
)


def test_a_current_record_reads_every_field() -> None:
    page = parse_record(
        {
            "path": "/certlookup/9900001-010/69/",
            "read": "2026-12-21",
            "found": True,
            "imgs": [
                _url("9900001-010", "OBV.JPG"),
                _url("9900001-010", "OBV@200X300.JPG"),
                _url("9900001-010", "REV.JPG"),
                _url("9900001-010", "REV%40200X300.JPG"),
            ],
            "text": TEXT,
        }
    )
    assert page.cert == "9900001-010"
    assert page.found
    assert page.read == date(2026, 12, 21)
    assert page.description == "1992 D Columbus Quincentenary S$1"
    assert page.grade == "MS 69"
    assert page.price_guide == Decimal("1040.00")
    assert page.price_guide_text == "$1,040.00"
    assert (page.population, page.higher) == (1634, 517)
    assert page.image_front_url == _url("9900001-010", "OBV.JPG")
    assert page.image_back_url == _url("9900001-010", "REV.JPG")


def test_an_earlier_capture_is_read_past_the_search_form() -> None:
    """The earlier shape: hidden messages, the search form, a template population."""
    text = (
        "Verify NGC Certification Your search activity has exceeded our limits. "
        "New Search Cert # Hyphens are not required. Grade NGCX 70 69 68 Go "
        "This item cannot be found. Cert # 9900002-049 Description 1959 10C Grade "
        "PF 67 Grade Date (YYYY-MM-DD) 2022-10-17 Label NGC Standard Brown NGC Price "
        "Guide Value $25.00* Total Graded by NGC ({{ $ctrl.population.signatureName "
        "}} Signature) In PF 67: {{ $ctrl.population.populationAtGrade }} In Higher "
        "Grades: {{ $ctrl.population.populationInHigherGrade | number:0 }} Research "
        "this coin"
    )
    page = parse_record(
        {
            "path": "/certlookup/9900002-049/67/",
            "status": 200,
            "title": "Verify NGC Certification | NGC",
            "imgs": [
                _url("9900002-049", "obv.jpg", "d82b93a8-c6cc-41b9-9f7e-3e681a9f3781"),
                _url("9900002-049", "rev@500x708.jpg"),
                "https://s3.amazonaws.com/ngccoin-production/blank.png",
            ],
            "text": text,
        }
    )
    assert (page.cert, page.read, page.grade) == ("9900002-049", None, "PF 67")
    assert page.description == "1959 10C"
    assert (page.price_guide, page.price_guide_text) == (Decimal("25.00"), "$25.00*")
    assert (page.population, page.higher) == (None, None)
    # Only the full-size obverse is linked: the reverse is a thumbnail.
    assert page.image_front_url.endswith("NGC9900002-049_obv.jpg")
    assert page.image_back_url == ""


@pytest.mark.parametrize(
    ("grade", "tail", "price", "printed", "population"),
    [
        (
            "MS 70",
            "Price Guide Value Not Available Total Graded by NGC View",
            None,
            "Not Available",
            (None, None),
        ),
        (
            "AU 58",
            "NGC Price Guide Value $500 Total Graded by NGC In AU 58: 2,089",
            Decimal(500),
            "$500",
            (2089, None),
        ),
        (
            "MS 70",
            "NGC Price Guide Value $140* Total Graded by NGC (Jane Doe US Flag "
            "Signature) In MS 70 : 696 In Higher Grades: 0 Top Pop",
            Decimal(140),
            "$140*",
            (696, 0),
        ),
        ("MS 70", "Total Graded by NGC Not Available", None, "", (None, None)),
        # A word grade: read as it is, and the fields after it still read.
        (
            "BRILLIANT UNC",
            "NGC Price Guide Value $55.00* Total Graded by NGC View",
            Decimal(55),
            "$55.00*",
            (None, None),
        ),
        (
            "BRILLIANT UNC",
            "NGC Price Guide Value $1.50 Total Graded by NGC In BRILLIANT UNC: 12 "
            "In Higher Grades: 3",
            Decimal("1.50"),
            "$1.50",
            (12, 3),
        ),
    ],
)
def test_a_page_may_lack_a_price_or_a_count(
    grade: str,
    tail: str,
    price: Decimal | None,
    printed: str,
    population: tuple[int | None, int | None],
) -> None:
    page = parse_record(
        {
            "read": "2026-12-21",
            "found": True,
            "text": f"Cert # 9900003-001 Description 2021 Eagle S$1 Grade {grade} "
            f"Grade Date (YYYY-MM-DD) 2021-05-04 Label Flag {tail}",
        }
    )
    assert page.grade == grade
    assert (page.price_guide, page.price_guide_text) == (price, printed)
    assert (page.population, page.higher) == population


def test_a_cert_ngc_did_not_find_is_read_from_its_path() -> None:
    page = parse_record(
        {"path": "/certlookup/9900004012/69/", "read": "2026-12-18", "found": False}
    )
    assert (page.cert, page.found, page.read) == (
        "9900004-012",
        False,
        date(2026, 12, 18),
    )


@pytest.mark.parametrize(
    ("record", "says"),
    [
        (
            {"status": 200, "text": "Your search activity has exceeded"},
            "no certificate",
        ),
        ({"found": False, "path": "/certlookup/58675-550/1/"}, "names no certificate"),
        ({"read": "yesterday", "text": TEXT}, "not a date"),
        ({"text": "Cert # 9900001-010 Description 1992 D S$1"}, "no description"),
    ],
)
def test_a_record_without_a_certificate_says_why(
    record: dict[str, object], says: str
) -> None:
    with pytest.raises(NotACertPage, match=says):
        parse_record(record)


def _record(read: str | None, grade: str) -> dict[str, object]:
    """A record of certificate 9900001-010 at this grade, read on `read`."""
    record: dict[str, object] = {"text": TEXT.replace("MS 69", grade)}
    if read is not None:
        record["read"] = read
    return record


def test_the_record_read_latest_wins_across_files() -> None:
    undated = [_record(None, "MS 61"), {"status": 200, "text": "limit"}]
    older = [_record("2026-12-18", "MS 62")]
    newer = [_record("2026-12-21", "MS 63"), _record("2026-12-21", "MS 64")]
    reading = read_files([newer, undated, older])
    assert reading.records == 5
    # The same day: the later record wins.
    assert reading.pages["9900001010"].grade == "MS 64"
    assert reading.source["9900001010"] == 0
    assert [(one.file, one.record) for one in reading.skipped] == [(1, 1)]
    # A dated record beats an undated one, whatever the order.
    assert read_files([older, undated]).pages["9900001010"].grade == "MS 62"


def test_a_file_that_is_not_a_list_is_refused() -> None:
    with pytest.raises(ValueError, match="list of pages"):
        read_files([{"path": "/certlookup/1/1/"}])


@pytest.mark.parametrize(
    ("url", "side", "cert"),
    [
        (_url("9900001-010", "OBV.JPG"), "obverse", "9900001-010"),
        (_url("9900001-010", "rev.jpg"), "reverse", "9900001-010"),
        (_url("9900001-010", "OBV.JPG"), "reverse", None),
        (_url("9900001-010", "OBV@200X300.JPG"), "obverse", None),
        ("https://images.example.com/x/NGC9900001-010_OBV.jpg", "obverse", None),
    ],
)
def test_image_cert_takes_only_a_full_size_side_on_ngc_s_host(
    url: str, side: CoinSide, cert: str | None
) -> None:
    assert image_cert(url, side) == cert


@pytest.mark.parametrize(
    ("grade", "strike", "code"),
    [
        ("MS 69", "business", "69"),
        ("PF 70 ULTRA CAMEO", "proof", "70"),
        ("MS 66 FB", "business", "66"),
        ("MS 64+", "business", "64+"),
    ],
)
def test_ngc_grade_reads_a_sheldon_number(grade: str, strike: str, code: str) -> None:
    parsed = ngc_grade(grade)
    assert parsed is not None
    assert (parsed.strike_type, parsed.grade) == (strike, code)


@pytest.mark.parametrize(
    "grade",
    [
        "GEM UNCIRCULATED",
        "BRILLIANT UNC",
        "FIRST DAY OF ISSUE",
        "RP 69",
        "MS 699",
        "",
    ],
)
def test_ngc_grade_guesses_nothing_else(grade: str) -> None:
    assert ngc_grade(grade) is None
