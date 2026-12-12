# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""`python -m pmg_submission`: the steps of docs/pmg-submission-results.md.

    urls INVOICE        the pages to open in the signed-in browser
    console EXPORT      write the script to paste into the browser console
    worksheet EXPORT    write the worksheet to fill in (declared, variety, values)
    sellers EXPORT      write the scripts that read sellers from the order pages
    build EXPORT        write the results workbook

EXPORT is PMG's `InvoiceDetailReport-<invoice>.csv`. Every other file is
found beside it by name, unless an option names it. Exit 1 when a step
could not do its whole job (a missing page, an image that does not load),
2 when the export cannot be read.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from decimal import Decimal
from pathlib import Path

import httpx
from app.pmg_cert import CertPage, NoteSide, read_certs_json

from .console import certs_filename, console_script
from .costs import Purchase, find_purchases, newest_backup
from .invoice import LineItem, export_url, read_invoice_csv, tracking_url
from .sellers import SITES, read_sellers, seller_script, sellers_filename, site_of
from .workbook import Fees, build
from .worksheet import Row, read_worksheet, worksheet_filename, write_template


def _urls(invoice: str) -> int:
    """Print the pages the browser steps use."""
    print(f"Submission page:  {tracking_url(invoice)}")
    print(f"Export (CSV):     {export_url(invoice)}")
    print("Cert pages:       https://www.pmgnotes.com/certlookup/<cert>/<grade>/")
    return 0


def _console(export: Path, items: list[LineItem]) -> int:
    """Write the console script beside the export and say what to do with it."""
    invoice = items[0].invoice
    script = export.with_name(f"pmg-{invoice}-console.js")
    script.write_text(console_script(items), encoding="utf-8")
    print(f"Wrote {script}")
    print(f"{len(items)} cert pages; it saves {certs_filename(invoice)} to Downloads.")
    print(f"Open {items[0].cert_url} in your own browser, F12, Console,")
    print("paste the file's contents, Enter. Then move the download beside the export.")
    return 0


def _certs(export: Path, invoice: str, named: Path | None) -> dict[str, CertPage]:
    """The saved cert pages, when the file is there."""
    path = named or export.with_name(certs_filename(invoice))
    if not path.exists():
        print(
            f"No cert pages yet ({path.name}): pedigree, images and bank "
            "names will be empty."
        )
        return {}
    return read_certs_json(path)


def _worksheet(export: Path, items: list[LineItem], certs: Path | None) -> int:
    """Write the worksheet template beside the export."""
    path = export.with_name(worksheet_filename(items[0].invoice))
    write_template(path, items, _certs(export, items[0].invoice, certs))
    print(f"Wrote {path}")
    return 0


def _default_backup_dir() -> Path:
    """CCWEB_BACKUP_DIR from the repository's settings."""
    from app.runtime_settings import RuntimeSettings

    return RuntimeSettings().ccweb_backup_dir


def _check_images(pages: dict[str, CertPage]) -> list[str]:
    """Every full-size image address that does not answer with a JPEG."""
    bad = []
    sides: tuple[NoteSide, ...] = ("obverse", "reverse")
    with httpx.Client(timeout=20) as client:
        for page in pages.values():
            for side in sides:
                url = page.image_url(side)
                if not url:
                    continue
                response = client.head(url)
                if response.status_code != 200 or "jpeg" not in response.headers.get(
                    "content-type", ""
                ):
                    bad.append(url)
    return bad


def _purchases(
    items: list[LineItem], rows: dict[str, Row], args: argparse.Namespace
) -> tuple[Path | None, dict[str, Purchase]]:
    """The backup read, and each line's purchase in it."""
    backup = args.backup or newest_backup(args.backup_dir or _default_backup_dir())
    if not (backup and backup.exists()):
        return None, {}
    return backup, find_purchases(
        backup,
        {item.line: item.serial for item in items},
        {line: row.item for line, row in rows.items() if row.item},
    )


def _rows(export: Path, invoice: str, named: Path | None) -> dict[str, Row]:
    """The worksheet's rows, or none when there is no worksheet."""
    path = named or export.with_name(worksheet_filename(invoice))
    return read_worksheet(path) if path.exists() else {}


def _sellers(export: Path, items: list[LineItem], args: argparse.Namespace) -> int:
    """Write one seller script per site, for orders that record no seller."""
    invoice = items[0].invoice
    rows = _rows(export, invoice, args.worksheet)
    _backup, purchases = _purchases(items, rows, args)
    if not purchases:
        print("No collection backup, or no note matched in it: nothing to look up.")
        return 1
    # A seller already named, in ccweb or by the worksheet, needs no lookup.
    purchases = {
        line: paid
        for line, paid in purchases.items()
        if not paid.seller and not (line in rows and rows[line].seller)
    }
    wanted = sorted({p.order_url for p in purchases.values() if not p.seller})
    unknown = sorted(
        p.item_code
        for p in purchases.values()
        if not p.seller and not (p.order_url and site_of(p.order_url))
    )
    for site in SITES:
        urls = [url for url in wanted if site_of(url) == site]
        if not urls:
            continue
        script = export.with_name(f"pmg-{invoice}-sellers-{site.key}.js")
        script.write_text(seller_script(invoice, site, urls), encoding="utf-8")
        print(f"Wrote {script}: {len(urls)} orders.")
        print(f"  Open one of them in your own browser, signed in ({urls[0]}),")
        print(
            f"  F12, Console, paste the file's contents, Enter; it saves "
            f"{sellers_filename(invoice, site)}. Move it beside the export."
        )
    if unknown:
        print(
            "No order page on eBay or Whatnot for: "
            f"{', '.join(unknown)} (record the seller in ccweb)."
        )
    return 0


def _with_sellers(
    export: Path, invoice: str, purchases: dict[str, Purchase], rows: dict[str, Row]
) -> dict[str, Purchase]:
    """Each purchase's seller: the worksheet's, ccweb's, or its order page's.

    The worksheet's `seller` wins (a note bought directly has no order page).
    It is linked to the page of the same seller where an order page or ccweb
    gives one, names compared whatever their case.
    """
    files = [
        path
        for site in SITES
        if (path := export.with_name(sellers_filename(invoice, site))).exists()
    ]
    seen = read_sellers(files) if files else {}
    filled = {}
    for line, paid in purchases.items():
        if not paid.seller and paid.order_url in seen:
            name, page = seen[paid.order_url]
            paid = dataclasses.replace(paid, seller=name, seller_url=page)
        filled[line] = paid
    pages = {name.lower(): page for name, page in seen.values() if page}
    pages.update(
        {p.seller.lower(): p.seller_url for p in filled.values() if p.seller_url}
    )
    for line, paid in filled.items():
        named = rows[line].seller if line in rows else ""
        if named:
            filled[line] = dataclasses.replace(
                paid, seller=named, seller_url=pages.get(named.lower(), "")
            )
    return filled


def _build(export: Path, items: list[LineItem], args: argparse.Namespace) -> int:
    """Write the results workbook; 1 when something it needs is missing."""
    invoice = items[0].invoice
    problems = 0
    certs = _certs(export, invoice, args.certs)
    missing = [item.line for item in items if item.cert not in certs]
    if certs and missing:
        print(f"Cert pages missing for lines: {', '.join(missing)}")
        problems += 1
    rows = _rows(export, invoice, args.worksheet)
    if not rows:
        print("No worksheet: no declared values, Variety marks or suggested values.")
    backup, purchases = _purchases(items, rows, args)
    if backup:
        purchases = _with_sellers(export, invoice, purchases, rows)
        print(f"Costs from {backup}: {len(purchases)} of {len(items)} notes matched.")
        no_seller = sorted(line for line, p in purchases.items() if not p.seller)
        if no_seller:
            print(f"  no seller (run the sellers step): {', '.join(no_seller)}")
        near = [line for line, p in purchases.items() if p.matched_by == "near serial"]
        if near:
            print(f"  near-serial matches to check: {', '.join(sorted(near))}")
        unmatched = [item.line for item in items if item.line not in purchases]
        if unmatched:
            print(
                f"  not found (name the item in the worksheet): {', '.join(unmatched)}"
            )
    else:
        print("No collection backup found: purchase costs will be empty.")
        problems += 1
    fees = Fees(
        grading=args.grading,
        services=args.services,
        handling=args.handling,
        pmg_shipping=args.pmg_shipping,
        inbound_shipping=args.inbound_shipping,
    )
    out = args.out or export.with_name(f"{invoice}_results.xlsx")
    try:
        build(out, items, certs, purchases, rows, fees)
    except PermissionError:
        print(f"Cannot write {out}: close it in Excel and run again.")
        return 1
    except OSError as exc:
        print(f"Cannot write {out}: {exc.strerror or exc}")
        return 1
    print(f"Wrote {out}")
    if args.check_images and certs:
        bad = _check_images(certs)
        print(f"Images checked: {2 * len(certs) - len(bad)} load, {len(bad)} do not.")
        for url in bad:
            print(f"  {url}")
        problems += bool(bad)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    """Run one step; see the module docstring."""
    parser = argparse.ArgumentParser(prog="python -m pmg_submission")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("urls").add_argument("invoice")
    for name in ("console", "worksheet", "sellers", "build"):
        step = steps.add_parser(name)
        step.add_argument("export", type=Path, help="InvoiceDetailReport-<n>.csv")
        if name in ("worksheet", "build"):
            step.add_argument("--certs", type=Path, help="the console script's JSON")
        if name in ("sellers", "build"):
            step.add_argument("--worksheet", type=Path)
            step.add_argument("--backup", type=Path, help="a ccwebdb_*.xlsx export")
            step.add_argument(
                "--backup-dir", type=Path, help="default CCWEB_BACKUP_DIR"
            )
    build_step = steps.choices["build"]
    build_step.add_argument("--out", type=Path)
    for fee in ("grading", "services", "handling", "pmg-shipping", "inbound-shipping"):
        build_step.add_argument(f"--{fee}", type=Decimal, default=Decimal("0"))
    build_step.add_argument("--check-images", action="store_true")
    args = parser.parse_args(argv)

    if args.step == "urls":
        return _urls(args.invoice)
    try:
        items = read_invoice_csv(args.export)
    except (OSError, ValueError) as exc:
        print(exc)
        return 2
    if args.step == "console":
        return _console(args.export, items)
    if args.step == "sellers":
        return _sellers(args.export, items, args)
    if args.step == "worksheet":
        try:
            return _worksheet(args.export, items, args.certs)
        except FileExistsError as exc:
            print(exc)
            return 1
    return _build(args.export, items, args)


if __name__ == "__main__":
    sys.exit(main())
