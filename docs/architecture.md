# Architecture

Last revised: 2026-12-08.

How the system is built: its processes, the layers of the backend, the data
model and the invariants it keeps, the two frontends, and how a request
travels through them. Related documents:

- why it is built this way: [project-purpose.md](project-purpose.md);
- the schema in detail: [database-design.md](database-design.md);
- each feature's design: [specs/](specs/).

## The pieces

```
           browser                                   browser
      (shop: /, /coins/..)                   (console: /management/...)
               \                                     /
                \            HTTPS                  /
                 +-------- Caddy (production) -----+
                 |  static files from frontend/dist |
                 |  /api/*  -> reverse proxy        |
                 +---------------+------------------+
                                 |
                      uvicorn: FastAPI app (one process)
                      backend/app/main.py, routers under /api
                                 |
                      SQLAlchemy 2 sessions (psycopg 3)
                                 |
                           PostgreSQL 17+
                                 |
                media/ (photograph bytes by content hash)
```

- **Backend.** One FastAPI application object, `app` in
  `backend/app/main.py`. Uvicorn serves it as a **single process**, because
  sign-in throttling counts in process memory (`app/throttle.py`). It
  mounts every router under `/api` and answers `GET /health` outside it.
  Behind Caddy it runs with `--proxy-headers`, trusting forwarded addresses
  only from Caddy's own.
- **Frontend.** Vite builds two React applications from one source tree:
  - the **shop** (`frontend/index.html`, `src/store/`);
  - the **management console** (`frontend/management.html`,
    `src/management/`, served under `/management`).

  They share `src/shared/`; console API calls live only in
  `src/management/api.js`. The shop bundle carries none of the console's
  code, checked in the source and in the build
  ([Frontend bundle isolation](code-quality.md#frontend-bundle-isolation)).
- **Database.** PostgreSQL 17 or later, with the `fuzzystrmatch`
  extension, run from the conda environment in development. Alembic
  manages the schema from a squashed baseline (`backend/alembic/`).
- **Photographs.** The bytes live on disk under `MEDIA_ROOT`, addressed by
  the SHA-256 of their cleansed content. The database holds rows that name
  them. At start-up the API checks that `MEDIA_ROOT` holds the newest of
  them, and refuses to start when it holds none (`app/media_check.py`).
- **Reverse proxy.** In production Caddy:
  - serves the built files;
  - proxies `/api/*` to the API;
  - terminates TLS;
  - sets the security headers;
  - sets how long a browser keeps each file: a year for the content-hashed
    files under `/assets/`, and `no-cache` for every other file outside
    `/api`, so a deploy reaches every browser at once.

  Its configuration is `deploy/Caddyfile`, a template rendered from
  settings; [deployment-windows.md](deployment-windows.md#7-caddy) explains
  each rule. The backend serves no static files.
- **Scripts.** `scripts/` holds every operation as a cmd script for Windows
  and a bash twin for Linux. The twins share name, modes, wording and exit
  codes, and a test fails when either lacks the other. Every port, host and
  folder they use comes from `backend/app/runtime_settings.py` through
  `ccweb_settings`; none is written into a script.
- **Scheduled backup.** A daily task (Windows Task Scheduler, or a systemd
  user timer on Linux) runs `python -m app.backup_run`
  ([The daily schedule](system-administration.md#the-daily-schedule)).

## Configuration

There is one source: environment variables and the repository's `.env`,
read by pydantic settings. `backend/app/runtime_settings.py`
(`RuntimeFields`) holds what the scripts need too -- ports, hosts, folders,
the database URL -- and `python -m app.runtime_settings` prints them for cmd
or bash and renders the deployment templates. `backend/app/config.py`
(`Settings`, extending `RuntimeFields`) adds what only the API reads, such
as the JWT secret. An unknown key is refused (`extra="forbid"`). Every
setting, its default and when a change is seen are in
[settings.md](settings.md).

## Backend layers

```
routers/        HTTP: parse, authorize, resolve codes, call one writer, commit
   |
writers         the only code that changes a given table (flush, never commit)
helpers         rules and queries shared by routers and writers
   |
models/         SQLAlchemy declarations, constraints, views
```

### Routers and who may call them

FastAPI dependencies in `backend/app/deps.py` decide access:
`AdminUser` (role `manager`), `CurrentUser` (any active signed-in account)
and `OptionalUser`.

| Prefix | Router | Access |
|---|---|---|
| `/auth` | `auth.py` | register (closed while the shop is closed, throttled), login (throttled), refresh, logout and `me` |
| `/shop` | `catalog.py` | public: is the shop open |
| `/catalog` | `catalog.py` | public while `SHOP_OPEN`; signed-in only otherwise; responses built field by field (`to_catalog_item`) so cost, location and history never leak |
| `/images/{sha256}/{kind}` | `images.py` | public: the `thumb` and `web` renditions only, never an original |
| `/orders` | `orders.py` | a customer places and reads their own orders (another's is 404); managers revise and change status |
| `/reference` | `reference.py` | the shop's vocabularies readable by anyone; everything else, and every write, manager only |
| everything else | `inventory`, `item_sets`, `acquisitions`, `images` (writes), `image_links`, `friedberg`, `defaults`, `users`, `customers`, `sales_venues`, `metal_prices`, `offers`, `lots`, `auctions`, `labels`, `reports` | manager |

Two helpers keep routers uniform:

- `routers/_resolve.py` turns what a client sent into rows. An unknown code
  in a body is 422; an unknown id in a path is 404.
- `routers/_tx.py` commits. It maps a stale version (`StaleDataError`) and
  known unique-index races to 409.

### Single writers

Every table with a history has exactly one module that changes it, so a
rule about that table lives in one place. Writers flush and never commit;
the router commits once. Which module writes what is listed under *Single
writers* in
[database-design.md](database-design.md#11-constraints-indexes-and-conventions).

### Command-line passes

A pass is a correction over stored items, run as `python -m app.<name>`
from `backend/`: a dry run unless `--commit`, with `--by EMAIL` where it
writes History (`app/pass_cli.py`). Passes fill blanks and never overwrite
a value a person typed. Each one, and what it fills, is in
[The passes over stored items](system-administration.md#the-passes-over-stored-items).
The other command lines are `app.seeding` (reference data),
`app.create_admin` (the first manager), `app.seed` (a demonstration
catalog), `app.reports` and the backup tools below.

### Authentication

`backend/app/security.py` handles sign-in.

- **Passwords** are stored as argon2 hashes. A hash is rehashed on sign-in
  when the parameters change. Checking takes constant time whether or not
  the account exists.
- **Tokens** are HMAC-signed JWTs (`HS256` by default) carrying the
  account, a type (`access` or `refresh`), and the account's
  `token_version`. By default access tokens last 30 minutes, refresh tokens
  14 days.
- **Retiring tokens.** Signing out, a password set by a manager, or
  deactivating the account increments `token_version`, which retires every
  token issued before.
- **In the browser.** The pair is kept in `localStorage`, and the access
  token is sent as a bearer header. The shop and console share one
  sign-in, because they share one origin.

### Photographs

- `imaging.cleanse` decodes an upload within byte and pixel limits and
  applies its orientation. It re-encodes the image without any metadata
  (GPS above all), checks the written bytes carry none, and hashes them.
- `image_store.ingest` stores the original and two renditions (`thumb`
  320 px, `web` 1600 px) under keys derived from the hash, once per
  content. Storage is `storage.LocalStorage`: writes are atomic, and keys
  are confined to the media folder.
- Fetching by web address (`image_fetch`) accepts only http(s) to public
  addresses. It re-checks every redirect, pins the resolved address, and
  caps size and time.

### Reports

`backend/app/reports/` is a registry of read-only reports in five groups:
collection, data quality, purchasing and receiving, selling, and money.
Each is a parametrised query with typed columns. Each is served at
`/api/reports`, as a workbook download, and from `python -m app.reports`.
Spreadsheet cells written from stored text are always text, never a
formula.

### Backups

`app.workbook_backup` writes the whole database to one workbook, a sheet per
table, from a single snapshot, and restores it into an empty migrated
database in one transaction. `app.backup_run` exports, proves the export by
restoring it into a scratch database, checks the photograph copy, and only
then tidies. `app.backup` copies database to database; `app.media_backup`
copies, checks and prunes photograph bytes. Which to use when, and how each
is proved and restored, is in
[Backing up and restoring](system-administration.md#backing-up-and-restoring).

## Data model at a glance

82 tables, grouped in `backend/app/models/`:

- **Items** -- `inventory_item`, with exactly one of `coin_detail` or
  `currency_detail` (the kind decides which). Each item has a permanent
  `item_code` (`CC-000123`) from a sequence, and generated `sales_tax` and
  `total_cost`. Lots split into children (`parent_item_id`, `split_at`).
  Notes kept together form an `item_set`. Deletion is soft.
- **Buying** -- `vendor`, `seller`, `purchase_order`.
- **Vocabularies** -- 34 classifier tables sharing one shape (`code`,
  `label`, `sort_order`, `is_active`), plus aliases and merge records.
- **Identification** -- grading certificates, errors, attributes, and the
  owner's own Friedberg numbers (never seeded).
- **Valuation** -- `composition` (metal and weights by design and years),
  spot prices.
- **Lifecycle** -- status and location history, the change log, and which
  fields a rule filled.
- **Images** -- `image`, `image_derivative`, `item_image`.
- **Selling** -- `sales_venue` (platforms), `listing`, `offer_claim`,
  `sales_lot`, `auction`, `auction_lot`, `customer`, `address`, and
  `sales_order` with its lines, cost shares, fees and change log.
- **Accounts** -- `users`.

Views (`coin_inventory`, `currency_inventory`, `item_valuation`,
`public_catalog`) resolve codes for people querying by hand. The
application reads the base tables.

### Invariants and how they are kept

The schema keeps the guarantees, not the callers:

- **No item is offered twice** -- a partial unique index on active offer
  claims (`uq_offer_claim_active_venue`).
- **Concurrent edits are detected** -- a version column, and a stale write
  refused with 409.
- **Selling writes lock in one order**, so they cannot deadlock
  ([specs/lock-order-design.md](specs/lock-order-design.md)).
- **Money is exact** -- `NUMERIC`, `Decimal`, and divisions to the penny.
- **Check constraints** state what must always hold, and the migration
  tests compare each with the models.

Each is set out, with the tables it covers, in
[database-design.md](database-design.md#11-constraints-indexes-and-conventions).

## Frontend

- **Shop** (`src/store/`). It asks `/api/shop` whether it is open, then
  shows the catalog, a listing's page, sign-in and registration, the cart
  (kept in `localStorage`) and the customer's orders.
- **Console** (`src/management/`). Every route but `/login` requires a
  manager. The menu groups Inventory, Procurement, Selling, Reports and
  Settings. A help band at the bottom explains whichever field has focus
  (`fieldHelp.js`, `HelpScope`). It also repeats, in red, the newest error
  shown on the page above it (`raised-error.js`).
- **Shared** (`src/shared/`): the one `fetch` wrapper (`api.js`: one shared
  token refresh for concurrent 401s, then a replay), the authentication
  context, vocabularies, money in integer cents (`cents.js`), and
  formatting.

## Request flows

**A customer buys an item.** The catalog lists the shop's own fixed-price
active listings. At checkout, `POST /api/orders`:

1. locks the listings and their items in the canonical order;
2. refuses anything not on sale, out of stock, or whose price changed since
   the cart showed it;
3. records each line with the price paid and a snapshot of the item;
4. decrements stock and marks sold-out items sold;
5. allocates cost shares;
6. commits once.

**The owner receives and edits a coin.**

1. A purchase is entered with its items (`POST /api/purchase-orders`,
   `POST /api/inventory`).
2. When the parcel arrives, `POST /api/inventory/receive` records arrival
   and location through `lifecycle_writes`.
3. The item editor's `PATCH /api/inventory/{id}` sends a version or
   per-field bases. It ends offers if the item stops being sellable, and
   records every changed field in History in the same transaction.

**An item is offered on a platform and sold there.**

1. `POST /api/offers` locks the items and refuses any that cannot be
   offered. It creates the listing and its active claims, and pauses the
   item's shop listing.
2. When it sells, `POST /api/listings/{id}/sale` records the buyer, price
   and fees as an order through `order_writes` and `sales_writes`. It ends
   the listing, and ends the paused shop listing with it.

## Quality

One gate (`scripts/ccweb_check.*`) runs formatting, lint, types, the
backend and frontend tests and the bundle-isolation check, every one at
zero. What it runs, how the test suites and their databases are built, and
the few exceptions are in [code-quality.md](code-quality.md). SonarQube can
also be run locally in containers
([specs/self-hosted-sonarqube-design.md](specs/self-hosted-sonarqube-design.md)).
