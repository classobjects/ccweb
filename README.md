# ccweb

Numismatic and Currency Web Platform for Inventory and Sales.

ccweb is a self-hosted inventory and sales system for a coin and paper-money
collector or small dealer. With it you:

- record what was bought and what it cost;
- describe each item in the hobby's standard terms;
- photograph it;
- sell it -- in your own web shop and on outside platforms such as eBay,
  Whatnot and auction houses -- without ever selling an item twice.

It answers the three questions a business depends on: what exactly each item
is, what was paid for it, and whether it is still available to sell.

A FastAPI backend and two React applications share one PostgreSQL database:

- the **management console** (`/management`), where the owner records
  purchases, receives, attributes, photographs, offers and sells items, and
  runs reports;
- the **shop** (`/`), where customers browse listed items, register and
  order.

The `ccwebdb` database is the system of record for the collection. Data is
corrected in the console, or by passes -- command-line corrections run over
stored items. `app.workbook_backup` backs up and restores the whole database
as a workbook ([docs/system-administration.md](docs/system-administration.md)).

**Where to go next.** New here? Read [docs/overview.md](docs/overview.md)
first: what it is and how it is built. Then read
[docs/architecture.md](docs/architecture.md). Why the system exists, and what
it deliberately does not do, is in
[docs/project-purpose.md](docs/project-purpose.md). To install it, see
*Getting started* below.

This README is the developer's entry point: the stack, the code layout, the
API and where to find everything else. Licensed under the
[Apache License 2.0](LICENSE).

## Stack

| Layer    | Choice                                                      |
| -------- | ----------------------------------------------------------- |
| Backend  | FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, Pillow        |
| Database | PostgreSQL 17 or later (18 in the conda environment; no Docker) |
| Auth     | JWT access + refresh tokens, argon2 password hashing         |
| Frontend | React 19 + React Router 7, Vite 8, Vitest, plain JavaScript  |
| Tooling  | Miniforge/conda for binaries, uv for Python dependencies     |

## Getting started

The system is developed and hosted on Windows 11 and on Ubuntu LTS. Every
script in `scripts/` comes as a `.cmd` for Windows and a `.sh` for Linux,
and the two do the same.

**First time on a machine.** You need Git. The setup documents fetch the
code and install everything else -- Python 3.13, uv, Node, PostgreSQL --
into one conda environment. Follow
**[docs/environment-setup-windows.md](docs/environment-setup-windows.md)**
or **[docs/environment-setup-linux.md](docs/environment-setup-linux.md)**.

**Every time after that.** One command starts the database, the API and
both applications. On Windows, in cmd:

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_startup.cmd
```

On Linux, in bash:

```console
cd ~/dev/ccweb
./scripts/ccweb_startup.sh
```

Stop with `ccweb_shutdown`. See what is running with `ccweb_status`.

- [docs/runtime-operations-windows.md](docs/runtime-operations-windows.md)
  and [docs/runtime-operations-linux.md](docs/runtime-operations-linux.md)
  cover every script. Their *Quick reference* lists the addresses of the
  shop, the console and the API.
- Every port, host and folder is a setting in `.env`. `.env.example` lists
  them all with their defaults.

**A public shop on a server.** Follow
[docs/deployment-windows.md](docs/deployment-windows.md) or
[docs/deployment-linux.md](docs/deployment-linux.md). A new installation
starts from an empty database. Its first manager is made with
`python -m app.create_admin`.

## Documentation

| Document | What it covers |
|---|---|
| [docs/overview.md](docs/overview.md) | What the software is, the problem it solves, how it is built |
| [docs/architecture.md](docs/architecture.md) | Components, backend layers, data model, request flows |
| [docs/project-purpose.md](docs/project-purpose.md) | Why the system exists; the rules every design follows |
| [docs/workflow-new-collection.md](docs/workflow-new-collection.md) | An item's path from purchase to sale, in the console |
| [docs/ui-guide.md](docs/ui-guide.md) | A tour of the console and shop screens, with pictures, and how each is used |
| [docs/pmg-submission-results.md](docs/pmg-submission-results.md) | A PMG grading submission's results, images, costs and suggested values in one workbook: the steps, and which happen in your browser |
| [docs/settings.md](docs/settings.md) | Every `.env` setting: required or not, default, values, when a change is seen; and the environment variables that are not settings |
| [docs/system-administration.md](docs/system-administration.md) | Every console screen, setting, pass, backup and release step |
| [docs/environment-setup-windows.md](docs/environment-setup-windows.md), [-linux](docs/environment-setup-linux.md) | Building the development environment on a clean machine |
| [docs/runtime-operations-windows.md](docs/runtime-operations-windows.md), [-linux](docs/runtime-operations-linux.md) | Starting, stopping and checking the servers |
| [docs/deployment-windows.md](docs/deployment-windows.md), [-linux](docs/deployment-linux.md) | Running the public site on a server |
| [docs/database-design.md](docs/database-design.md) | The schema |
| [docs/code-quality.md](docs/code-quality.md) | The quality gates and their exceptions |
| [docs/reference-data.md](docs/reference-data.md) | What reference data may be shipped with the product |
| [docs/specs/](docs/specs/) | One design document per feature |
| [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) | How to contribute; how to report a vulnerability |

## Layout

```
backend/
  app/
    main.py, config.py, runtime_settings.py (every port, host and folder,
    shared with the scripts), database.py, deps.py, security.py,
    throttle.py (sign-in limits), clock.py (local dates), schemas.py,
    errors.py
    models/              the schema by subject area: base (shared
                         conventions), core, reference, identification,
                         valuation, lifecycle, images, sales, auctions,
                         views, scaffold (the users table)
    routers/             the HTTP API (see below); _resolve.py turns what a
                         client sent into rows or the error naming what is
                         missing, _tx.py is the shared commit-or-roll-back,
                         _paging.py the limit/offset and X-Total-Count of a
                         paged list
    single writers       each table with a history has exactly one module
                         that writes it: lifecycle_writes (status, location),
                         offering_writes (listing status, offer claims, the
                         lock order), order_writes (every sales order: shop,
                         on behalf, platform sales, settlements), sales_writes
                         (recorded sales' fees), lot_writes (sales lots),
                         auctions (auction transitions), image_links
                         (item_image), field_changes (item_field_change),
                         field_sources (which fields a rule filled)
    selling helpers      sale_state (is an item for sale), auction_holding
                         (which listings are auction lots), sale_snapshot,
                         offer_titles, buyers, sales_venues
    inventory helpers    inventory_search (search and facets over the base
                         tables), issues (named diagnostics), live (the
                         shared live-row predicate), splitting + allocation
                         (lot splits to the penny), item_history,
                         item_descriptions, item_attributes, aliases,
                         reference_merge, references, grades, years, plates,
                         composition, fr_format, item_kinds (the detail row
                         follows the kind), attribute_rules, mule_rules (a
                         note is a mule from its series and back plate),
                         reference_fields
                         (a vocabulary's own columns), purchases (purchase
                         order text conventions), short_titles, gift_rule (an
                         item saved at no cost is given the Gift
                         attribute), serial_pairs (the star note of a note's
                         serial number already in the collection, or a star
                         note's plain twins), cell_text (text written to a
                         workbook cell stays text, never a formula),
                         duplicate_serials (serial ranges printed twice),
                         labels (holder labels: what is printed, waiting,
                         applied or stale)
    photographs          imaging (strip, orient, hash), image_store,
                         storage, image_fetch (from a web address),
                         image_urls (an address at its host's full size),
                         photo_names (the CC-000412_01.jpg convention)
    passes               classifier_defaults, series_match, series_classify,
                         serial_patterns, photo_import, vendor_cleanup,
                         ebay_orders, listing_links, bullion_weights,
                         image_sources, image_enlarge, seller_titles,
                         description_review:
                         corrections over stored
                         items, run as python -m app.<name>; dry run unless
                         --commit. pass_cli is the --commit --by EMAIL
                         command line the ones that write History share
    reports/             read-only reports: registry, API, CLI
                         (python -m app.reports list|run), workbook export
                         (docs/specs/reporting-design.md)
    seeding.py           load and export reference data (backend/data/reference/)
    create_admin.py      the first manager of a new installation, no demo data
    seed.py              first administrator plus five demo items (refused on
                         a database that holds a collection)
    backup.py            database-to-database copy with --verify
    workbook_backup.py   the whole database to and from one Excel workbook
    backup_run.py        one whole backup: export, prove by restoring, then tidy
    media_backup.py      the photographs' bytes copied to a folder, checked there,
                         and pruned of files no image names
    media_check.py,      start-up refusals: a photograph folder holding none
    default_kind_check.py  of the photographs, or a starting item kind the
                         database cannot give an item
    logpipe.py           size-bounded log files for the API and dev servers
    portpid.py,          helpers for the scripts: the PID listening on a
    gate_clock.py        port, and the quality gate's stage timings
  alembic/               migrations, from a squashed baseline.sql
  data/reference/        shipped vocabularies as versioned JSON
  pmg_submission/        a PMG submission's results to one costed workbook,
                         run as scripts/ccweb_pmg (docs/pmg-submission-results.md)
  tests/                 pytest, against its own ccwebdb_test database
frontend/
  index.html, management.html two entries, built as two isolated bundles
  src/store/             the shop
  src/management/        the management console
  src/shared/            API client, auth, formatting, vocabularies, the
                         request and debounce hooks
  src/test/              vitest setup and test helpers
  scripts/               check-bundle-isolation.mjs
scripts/                 ccweb_*.cmd and their ccweb_*.sh twins: startup,
                         shutdown, status, check, testdb, psql, pgadmin,
                         backup, api (the API in the foreground, as a
                         server runs it), claude, pmg, sonar_*; env, settings, logdir,
                         portpid, wait and pgstart are helpers the others
                         call
deploy/                  Caddyfile and systemd templates, rendered from
                         settings by python -m app.runtime_settings --render
docs/                    project, operations and design documents; designs
                         for individual features are in docs/specs/
```

## API

Everything is under `/api`. The live OpenAPI page at `/docs` is the complete
reference. "Manager" is the administrator role (`UserRole.manager`, checked
by `deps.require_admin`). By area:

| Area | Prefix | Access |
|---|---|---|
| Accounts | `/auth` (register, login, refresh, logout -- which retires every token of the account -- and me), `/users`, `/customers` (including orders placed on a customer's behalf) | sign-in public; administration manager |
| Shop | `/shop` (is the shop open), `/catalog` | `/shop` public; `/catalog` public while `SHOP_OPEN`, signed-in only otherwise; read only |
| Customer orders | `/orders` (at most 50 lines, and a few pending orders, per customer; paged for managers) | customers their own; managers all |
| Inventory | `/inventory` (search, create, bulk, edit, receive, split, detach a piece, errors, history, sales, suggested description, preview, serial pairs, delete) | manager |
| Purchases | `/vendors`, `/sellers`, `/purchase-orders`, `/storage-locations` | manager |
| Vocabularies | `/reference` (the shop's vocabularies readable by anyone; every other read, retired values, and add, rename, alias, merge manager), `/defaults` (suggested classifiers while entering an item, and `/defaults/item-kind`, the kind the console opens on) | mixed |
| Photographs | `/images` (upload, from a web address, file against an item, list, delete, renditions), `/image-links` (role, primary, move, detach) | renditions public, by content hash; the rest manager |
| Selling | `/sales-venues`, `/metal-prices` (spot prices), `/offers`, `/listings` (edit, end, record a sale), `/sales-lots`, `/auctions` | manager |
| Friedberg numbers | `/friedberg`, `/inventory/{id}/friedberg` | manager; the owner's own numbers only |
| Holder labels | `/labels` (label sheets, the run to print, the batch, printed, waiting, applied, unused) | manager |
| Reports | `/reports` (catalog, run, `/workbook`) | manager |
| Health | `GET /health`, outside `/api` | public; touches nothing |

Rules that hold across the API:

- **Classifiers cross the API as codes, not ids** (`"grade": "MS64"`). An
  unknown code is a 422 naming the field; the API never invents a vocabulary
  row. An unrecognized search filter is also a 422, never ignored: a dropped
  filter returns the whole collection and looks like a result.
- **Concurrent edits are detected.** Reads return a `version`. A write that
  sends a stale one is refused with 409 and the current state.
- **No item is offered twice.** An item has at most one active offer,
  enforced by the partial unique index `uq_offer_claim_active`. Every
  selling write locks lot rows, then items, then listings, each in id order
  ([docs/specs/lock-order-design.md](docs/specs/lock-order-design.md)).
- **Order lines record the price paid** (`sales_order_item.unit_price`) and
  a snapshot of the item as sold, so later edits do not rewrite history.
- **Every item has a permanent `item_code`** (`CC-000123`). It is issued
  once from a sequence and never reused.
- **Photographs are stripped of metadata at ingest**, because they carry
  GPS. Only the generated `thumb` and `web` renditions are ever served,
  addressed by the hash of their content; an original never leaves the
  server.
- **A customer sees only what a buyer needs.** The shop shows a listed
  item's primary photograph. Storage location, cost and history never reach
  a customer: `routers/catalog.py` builds each public response field by
  field.
- **Long lists are paged.** Orders, listings and auctions take `limit` and
  `offset`, and carry the unpaged total in the `X-Total-Count` header.
- **Money is `NUMERIC` and `Decimal`**, never a float. Lot splits reconcile
  to the penny.

## Looking at the data

**In a browser, with pgAdmin.** Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_pgadmin.cmd
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_pgadmin.sh
```

It opens pgAdmin on http://127.0.0.1:5050 with the `ccwebdb` connection
already registered. It asks once for the password in `DATABASE_URL`.

pgAdmin is not a project dependency. Install it once into its own uv tool
environment, pinned to Python 3.13 (the script header says why):

```console
uv tool install --python 3.13 pgadmin4
```

**At the command line, with psql.** Every argument passes straight to psql.

Interactive psql. Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_psql.cmd
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_psql.sh
```

One statement. Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_psql.cmd -c "select * from metal;"
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_psql.sh -c "select * from metal;"
```

A file, Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_psql.cmd -f query.sql
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_psql.sh -f query.sql
```

**Views for querying by hand.** The views `coin_inventory`,
`currency_inventory`, `item_valuation` and `public_catalog` resolve foreign
keys to readable codes. They exclude split and deleted rows. The
application itself does not read them: the search queries the base tables,
which is many times faster.

**One trap.** `source_title` often holds only denomination text (`0.25`,
`Mint Set`), not a name. The words a person searches for are in
`description`. Search both:

```sql
select item_code, description, year_start, grade from coin_inventory
where coalesce(source_title, '') || ' ' || coalesce(description, '') ilike '%morgan%';
```

## Code quality and tests

One script runs every gate: ruff (format, lint), mutation-scaffolding guard,
mypy, pytest, eslint, prettier, vitest, bundle isolation. Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_check.cmd
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_check.sh
```

Auto-fix first, then check. Windows (cmd):

```console
cd /d %USERPROFILE%\dev\ccweb
.\scripts\ccweb_check.cmd fix
```

Linux (bash):

```console
cd ~/dev/ccweb
./scripts/ccweb_check.sh fix
```

Every gate is at zero, so any finding is new.
[docs/code-quality.md](docs/code-quality.md) lists what runs and the three
justified lint exceptions. The Python suite builds and drops its own
`ccwebdb_test` database. It never touches `ccwebdb`.

## Useful tools

- **eBay purchase history.** The Chrome extension
  [eBay Purchase History Downloader](https://chromewebstore.google.com/detail/ebay-purchase-history-dow/dhccpfcjgmlajnnoigjhokbfgpaamhpe)
  saves a year of eBay purchases as a workbook
  (`Ebay_Purchase_History_<year>.xlsx`). Each row is one item bought, with
  its order number and eBay item id.
  `python -m app.ebay_orders FILE... [--commit --by EMAIL] [--review OUT.xlsx]`
  reads those workbooks. It fills missing order numbers and each item's
  listing id, and merges purchases that were one eBay order (see
  [docs/specs/ebay-order-recovery-design.md](docs/specs/ebay-order-recovery-design.md)).

## Dependencies

Python dependencies are managed **only** by uv (`uv add`, `uv sync`). They
land in the conda `ccwebdb` environment. Never `conda install` or
`pip install` a Python package there; see
[docs/environment-setup-windows.md](docs/environment-setup-windows.md).
