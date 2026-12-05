# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`pmg_submission`: PMG's export and cert pages in, one costed workbook out.

None of these reach PMG or the database: the export, the saved cert pages
and the collection's backup workbook are small files written here.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from pmg_submission.__main__ import _with_sellers, main
from pmg_submission.cert import parse_record, read_certs_json
from pmg_submission.console import console_script
from pmg_submission.costs import Purchase, find_purchases
from pmg_submission.invoice import (
    HEADER,
    catalog_and_series,
    note_type,
    read_invoice_csv,
)
from pmg_submission.sellers import SITES, read_sellers, seller_script, site_of
from pmg_submission.workbook import COLUMNS, Fees, build
from pmg_submission.worksheet import Row, read_worksheet, write_template

FOLDER = "17955484-5ab2-edd9-3bb2-7d09b138c857"
#: PMG's error messages ride in every page, hidden; the note follows them.
HIDDEN = (
    "{{$ctrl.message}} Your search activity has exceeded our limits. "
    "This item cannot be found. "
)


def _export(path: Path, rows: list[list[str]]) -> Path:
    """An export in PMG's shape, its unnamed cert column included."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(HEADER)
        for line, desc, grade, comments, serial in rows:
            out.writerow(
                [
                    "9000001",
                    "Shipped",
                    "09/02/2026",
                    "12/01/2026",
                    line,
                    f"9000001-{line}",
                    desc,
                    grade,
                    comments,
                    serial,
                ]
            )
    return path


ROWS = [
    [
        "001",
        "Federal Reserve Note Cleveland 1912-D 1981A $1 Green Ortega Regan ",
        "66 EPQ",
        "Exceptional Paper Quality",
        "D42121324B",
    ],
    [
        "002",
        "FRN San Francisco 1901-L 1963A $1 Green Granahan Fowler ",
        "",
        "",
        "None~1082817",
    ],
    [
        "003",
        "Federal Reserve Note Richmond 1973-E 1974 $5 Green Neff Simon ",
        "58 EPQ",
        "Exceptional Paper Quality",
        "E98013432C",
    ],
]


def _page(cert: str, extra: str, folder: str = FOLDER) -> dict[str, object]:
    """One record as the console script saves it."""
    return {
        "path": f"/certlookup/{cert}/66/",
        "status": 200,
        "imgs": [
            f"https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/{folder}/"
            f"TN_PMG{cert}_OBV.jpg"
        ],
        "text": HIDDEN + f"PMG Cert: {cert} Note Description: Federal Reserve Note "
        f"Cleveland, $1 1981A Small Size Note #: 1912-D Serial #: D42121324B "
        f"Region: US Grade: 66 EPQ Grade Date 2026-12-01 {extra}"
        "Total Graded by PMG In 66EPQ: 7 In Higher Grades: 1,206 "
        "If the information displayed above is incorrect",
    }


def _backup(path: Path) -> Path:
    """A collection backup with the sheets and columns the costs reader uses."""
    book = Workbook()
    sheets: dict[str, tuple[list[str], list[list[object]]]] = {
        "inventory_item": (
            [
                "id",
                "purchase_order_id",
                "item_code",
                "description",
                "item_cost",
                "shipping_cost",
                "sales_tax (computed)",
                "total_cost (computed)",
                "deleted_at",
            ],
            [
                [1, 10, "CC-000001", "Overprint", 700, 0, 44.45, 744.45, None],
                [2, 10, "CC-000002", "Missing print", 159.99, 6, 10.14, 176.13, None],
                [3, 10, "CC-000003", "Offset $5", 400, 5, 25.57, 430.57, None],
                [4, 10, "CC-000004", "Deleted twin", 1, 0, 0, 1, "2026-09-01"],
            ],
        ),
        "currency_detail": (
            ["inventory_item_id", "serial_number"],
            [[1, "D42121324B"], [2, None], [3, "E9801342C"], [4, "D42121324B"]],
        ),
        "purchase_order": (
            ["id", "vendor_id", "order_number", "ordered_on"],
            [[10, 20, "A-1", "2026-08-06"]],
        ),
        "vendor": (
            ["id", "name", "host", "url"],
            [[20, "example.com", "www.example.com", "https://www.example.com/usr/x"]],
        ),
    }
    for name, (header, rows) in sheets.items():
        sheet = book.create_sheet(name)
        sheet.append(header)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def test_the_export_reads_into_line_items(tmp_path: Path) -> None:
    items = read_invoice_csv(_export(tmp_path / "e.csv", ROWS))
    first, ungraded = items[0], items[1]
    assert (first.cert, first.grade_number, first.epq) == ("9000001-001", 66, True)
    assert first.cert_path == "/certlookup/9000001-001/66/"
    assert ungraded.grade_number is None
    assert ungraded.cert_path == "/certlookup/9000001-002/NotListed/"


def test_a_file_of_another_shape_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "other.csv"
    path.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not PMG's submission export"):
        read_invoice_csv(path)


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Federal Reserve Note Cleveland 1912-D 1981A $1 Green", ("1912-D", "1981A")),
        ("FRBN Boston 710 1918 $1 Blue Elliott Burke", ("710", "1918")),
        ("Silver Certificate 1613sub18 1935D $1 Blue", ("1613sub18", "1935D")),
        ("Silver Certificate 1613W 1935D $1 Blue", ("1613W", "1935D")),
        ("Ty. 1 1801-1 1929 Ty. 1 $10 Small Brown", ("1801-1", "1929")),
        ("North Carolina, Raleigh OBSNCCR125 1863 $3 2 women", ("OBSNCCR125", "1863")),
        ("643 1902 Date Back $20 Blue w/ Date Back", ("643", "1902")),
    ],
)
def test_the_catalog_number_is_the_token_before_the_series(
    description: str, expected: tuple[str, str]
) -> None:
    assert catalog_and_series(description) == expected


def test_note_types_follow_pmg_s_wording() -> None:
    assert note_type("FRN San Francisco 1901-L 1963A $1") == "Federal Reserve Note"
    assert note_type("FRBN Boston 710 1918 $1") == "Federal Reserve Bank Note"
    assert note_type("643 1902 Date Back $20 Blue") == "National Bank Note"
    assert note_type("North Carolina, Raleigh OBSNCCR125 1863 $3") == "Obsolete / State"


def test_a_cert_page_reads_past_the_hidden_error_text() -> None:
    page = parse_record(_page("9000001-001", "Pedigree: Overprint on Back Error "))
    assert page is not None
    assert page.cert == "9000001-001"
    assert page.pedigree == "Overprint on Back Error"
    assert (page.population, page.higher) == (7, 1206)
    assert page.title == "Federal Reserve Note Cleveland, $1 1981A Small Size"
    # PMG names the files the other way round: _REV is the label side, the
    # note's face; _OBV is the holder's back.
    assert page.image_url("obverse") == (
        "https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/"
        f"{FOLDER}/PMG9000001-001_REV.jpg"
    )
    assert page.image_url("reverse", thumbnail=True).endswith(
        "/TN_PMG9000001-001_OBV.jpg"
    )


def test_a_page_without_a_pedigree_has_none() -> None:
    page = parse_record(_page("9000001-001", "Comments: Exceptional Paper Quality "))
    assert page is not None
    assert page.pedigree == ""


def test_an_image_of_another_note_is_not_taken() -> None:
    record = _page("9000001-001", "")
    record["imgs"] = [
        "https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/"
        f"{FOLDER}/PMG9000001-002_OBV.jpg"
    ]
    page = parse_record(record)
    assert page is not None
    assert page.image_url("obverse") == ""


def test_a_record_with_no_note_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "certs.json"
    path.write_text(
        json.dumps([{"path": "/x/", "error": "TypeError"}, _page("9000001-001", "")]),
        encoding="utf-8",
    )
    assert list(read_certs_json(path)) == ["9000001-001"]


def test_the_console_script_names_every_page_and_its_download(tmp_path: Path) -> None:
    items = read_invoice_csv(_export(tmp_path / "e.csv", ROWS))
    script = console_script(items)
    assert '"/certlookup/9000001-002/NotListed/"' in script
    assert 'a.download="pmg-9000001-certs.json"' in script
    # The JavaScript regexes survive Python's string escapes intact.
    assert 'h.replace(/\\\\\\//g,"/")' in script
    assert "/https:\\/\\/ccg-imaging[^\"'\\s)<>\\\\]+/g" in script
    assert "setTimeout(s,1500)" in script


def test_costs_match_by_serial_near_serial_and_item_code(tmp_path: Path) -> None:
    found = find_purchases(
        _backup(tmp_path / "ccwebdb_20260101_000000.xlsx"),
        {"001": "D42121324B", "002": "None~1082817", "003": "E98013432C"},
        {"002": "cc-000002"},
    )
    assert (found["001"].item_code, found["001"].matched_by) == ("CC-000001", "serial")
    assert found["001"].total_cost == Decimal("744.45")
    assert (found["002"].item_code, found["002"].matched_by) == (
        "CC-000002",
        "item code",
    )
    assert (found["003"].item_code, found["003"].matched_by) == (
        "CC-000003",
        "near serial",
    )
    assert found["003"].serial == "E9801342C"
    assert found["001"].vendor == "example.com"
    # The vendor's site is its host, not its url, which can be one seller's page.
    assert found["001"].vendor_url == "https://www.example.com/"


def test_a_serial_two_slips_away_is_no_match(tmp_path: Path) -> None:
    found = find_purchases(
        _backup(tmp_path / "ccwebdb_20260101_000000.xlsx"), {"009": "E98013499C"}
    )
    assert found == {}


def test_the_worksheet_round_trips_and_is_never_overwritten(tmp_path: Path) -> None:
    items = read_invoice_csv(_export(tmp_path / "e.csv", ROWS))
    path = tmp_path / "w.csv"
    write_template(path, items, {})
    with pytest.raises(FileExistsError):
        write_template(path, items, {})
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    rows[0].update(
        declared="$1,125",
        variety="Y",
        low="350",
        list="595",
        confidence="m",
        claimed="Missing Print Error",
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        out = csv.DictWriter(handle, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    read = read_worksheet(path)
    assert read["001"].declared == Decimal("1125")
    assert read["001"].variety and read["001"].confidence == "M"
    assert read["002"].list_price is None and not read["002"].variety


def _letter(key: str) -> str:
    """The Notes column letter for a key, found from the header."""
    from pmg_submission.workbook import col

    return col(key)


def test_the_workbook_spreads_fees_by_formula(tmp_path: Path) -> None:
    items = read_invoice_csv(_export(tmp_path / "e.csv", ROWS))
    certs = {"9000001-001": parse_record(_page("9000001-001", ""))}
    sheet = tmp_path / "w.csv"
    write_template(sheet, items, {})
    rows = list(csv.DictReader(sheet.open(encoding="utf-8")))
    rows[0].update(variety="Y", claimed="Missing Print Error", list="595")
    rows[1].update(declared="160")
    with sheet.open("w", encoding="utf-8", newline="") as handle:
        out = csv.DictWriter(handle, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    purchases = find_purchases(
        _backup(tmp_path / "b.xlsx"), {"001": "D42121324B", "003": "E98013432C"}
    )
    out_path = tmp_path / "r.xlsx"
    build(
        out_path,
        items,
        {k: v for k, v in certs.items() if v is not None},
        purchases,
        read_worksheet(sheet),
        Fees(grading=Decimal("99.9"), services=Decimal("10"), handling=Decimal("10")),
    )
    book = load_workbook(out_path)
    notes, fees = book["Notes"], book["Fees"]
    assert [c.value for c in notes[1]] == [name for _k, name, _w in COLUMNS]
    v, g, p, d, t = (
        _letter(k) for k in ("variety", "grading", "paid", "declared", "total")
    )
    assert notes[f"{g}2"].value == f'=Fees!$B$10+Fees!$B$12+IF({v}2="Y",Fees!$B$11,0)'
    assert notes[f"{t}2"].value == f"={p}2+{g}2"
    # No collection item for line 2: its declared value stands in, and says so.
    assert notes[f"{t}3"].value == f"={d}3+{g}3"
    assert notes[f"{t}3"].comment is not None
    assert fees["B3"].value == pytest.approx(99.9)
    assert fees["B13"].value == "=SUM(B3:B7)"
    # Ticked, but the cert page carries no pedigree: flagged for the owner.
    assert "PMG gave no pedigree" in notes[f"{_letter('check')}2"].value


def test_build_without_a_collection_backup_says_so_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _export(tmp_path / "InvoiceDetailReport-9000001.csv", ROWS)
    empty = tmp_path / "backups"
    empty.mkdir()
    assert main(["build", str(export), "--backup-dir", str(empty)]) == 1
    said = capsys.readouterr().out
    assert "No collection backup found" in said
    assert (tmp_path / "9000001_results.xlsx").exists()


def test_a_cert_that_is_not_invoice_line_is_refused(tmp_path: Path) -> None:
    """The cert becomes a path fetched with the owner's sign-in."""
    path = _export(tmp_path / "e.csv", ROWS[:1])
    text = path.read_text(encoding="utf-8").replace("9000001-001", "//evil.example/x")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="is not invoice-line"):
        read_invoice_csv(path)


def test_the_console_script_fetches_only_from_pmg(tmp_path: Path) -> None:
    script = console_script(read_invoice_csv(_export(tmp_path / "e.csv", ROWS)))
    assert 'new URL(p,"https://www.pmgnotes.com")' in script
    assert 'u.origin!=="https://www.pmgnotes.com"' in script
    assert "fetch(u," in script and "fetch(p," not in script


def test_text_that_looks_like_a_formula_stays_text(tmp_path: Path) -> None:
    rows = [["001", '=HYPERLINK("http://x") 1912-D 1981A $1', "66", "=1+1", "D1"]]
    items = read_invoice_csv(_export(tmp_path / "e.csv", rows))
    out = tmp_path / "r.xlsx"
    build(out, items, {}, {}, {}, Fees())
    notes = load_workbook(out)["Notes"]
    for key in ("desc", "comments"):
        cell = notes[f"{_letter(key)}2"]
        assert cell.data_type == "s"
        assert str(cell.value).startswith("=")
    worksheet = tmp_path / "w.csv"
    write_template(worksheet, items, {})
    context = next(iter(csv.DictReader(worksheet.open(encoding="utf-8"))))
    assert context["description"].startswith("'=HYPERLINK")
    assert context["comments"] == "'=1+1"


def test_urls_names_the_signed_in_pages(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["urls", "9000001"]) == 0
    said = capsys.readouterr().out
    assert "/account/my-submissions/tracking/9000001/" in said
    assert "/account/my-submissions/download/invoice/9000001/" in said


WHATNOT_ORDER = "https://www.whatnot.com/order/L2QfYxab2V4mWmXSszBWSC"
EBAY_ORDER = "https://order.ebay.com/ord/show?orderId=01-14951-51985"


def test_an_order_page_belongs_to_its_site() -> None:
    whatnot, ebay = SITES
    assert site_of(WHATNOT_ORDER) == whatnot
    assert site_of(EBAY_ORDER) == ebay
    assert site_of("https://www.ebay.com/itm/336690519468") is None
    assert site_of("https://evil.example/order/x") is None
    assert site_of("https://www.whatnot.com/inbox?conversationId=1") is None


def test_a_seller_script_holds_only_its_sites_orders() -> None:
    whatnot, _ebay = SITES
    script = seller_script("9000001", whatnot, [WHATNOT_ORDER, EBAY_ORDER])
    assert json.dumps([WHATNOT_ORDER]) in script
    assert EBAY_ORDER not in script
    assert "u.origin!==origin" in script
    assert "pmg-9000001-sellers-whatnot.json" in script


def test_sellers_are_read_and_a_foreign_page_dropped(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text(
        json.dumps(
            [
                {
                    "url": WHATNOT_ORDER,
                    "seller": "arjentiques",
                    "href": "/user/arjentiques",
                },
                {
                    "url": EBAY_ORDER,
                    "seller": "regimob0",
                    "href": "https://evil.example/usr/regimob0",
                },
                {"url": "https://order.ebay.com/ord/show?orderId=2", "seller": ""},
                {
                    "url": "https://www.whatnot.com/order/closed",
                    "seller": ".DEACTIVATED.4013e135-4adc.DEACTIVATED.",
                    "href": "/user/.DEACTIVATED.4013e135-4adc.DEACTIVATED.",
                },
            ]
        ),
        encoding="utf-8",
    )
    assert read_sellers([path]) == {
        WHATNOT_ORDER: ("arjentiques", "https://www.whatnot.com/user/arjentiques"),
        EBAY_ORDER: ("regimob0", ""),
        "https://www.whatnot.com/order/closed": ("(deactivated account)", ""),
    }


def _bought(order_url: str) -> Purchase:
    """A purchase that records no seller."""
    zero = Decimal("0")
    return Purchase(
        item_code="CC-000001",
        description="",
        item_cost=zero,
        shipping_cost=zero,
        sales_tax=zero,
        total_cost=zero,
        vendor="whatnot.com",
        vendor_url="https://www.whatnot.com/",
        seller="",
        seller_url="",
        order_url=order_url,
        order_number="",
        ordered_on="",
        serial="",
        matched_by="serial",
    )


def test_a_worksheet_seller_wins_and_takes_a_known_page(tmp_path: Path) -> None:
    export = tmp_path / "InvoiceDetailReport-9000001.csv"
    (tmp_path / "pmg-9000001-sellers-whatnot.json").write_text(
        json.dumps(
            [{"url": WHATNOT_ORDER, "seller": "BigSeller", "href": "/user/BigSeller"}]
        ),
        encoding="utf-8",
    )
    blank = Row(None, False, "", "", "", None, None, None, "", "", "")
    rows = {
        "002": Row(None, False, "", "", "bigseller", None, None, None, "", "", ""),
        "003": Row(None, False, "", "", "someone", None, None, None, "", "", ""),
        "001": blank,
    }
    found = _with_sellers(
        export,
        "9000001",
        {"001": _bought(WHATNOT_ORDER), "002": _bought(""), "003": _bought("")},
        rows,
    )
    page = "https://www.whatnot.com/user/BigSeller"
    assert (found["001"].seller, found["001"].seller_url) == ("BigSeller", page)
    assert (found["002"].seller, found["002"].seller_url) == ("bigseller", page)
    assert (found["003"].seller, found["003"].seller_url) == ("someone", "")
