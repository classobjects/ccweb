# Settings

This page lists every setting the code reads: whether it must be set, its
default, the values it takes, and what has to happen before a change is
seen.

The template is [`.env.example`](../.env.example), which lists the same
keys. A test fails when either names a key the code does not read, or
leaves one out.

**Where they come from.** Each setting comes from the repository's `.env`,
or from an environment variable of the same name, which wins over `.env`.
The names are the fields of `backend/app/config.py` (the API's) and
`backend/app/runtime_settings.py` (the ones the scripts read too),
upper-cased.

**What is refused.** A refusal stops the API (or the script) at start-up.
Its message names the setting -- never its value, which may be a secret.
These are refused:

- **A name that is no setting.** Otherwise a misspelt `JWT_SECRET` would
  leave the key unset without a word. For the same reason, a new setting
  goes into a server's `.env` only after the code that reads it is pulled.
- **A value out of range**, as each row below says.
- **For a setting the scripts read**, a value cmd cannot carry intact: one
  holding `"`, `%`, `!` or a line break.

**Empty is the default.** `KEY=` with nothing after it means unset for a
number, a folder or a true/false. For text it is an empty value, and
several settings below give that a meaning of its own (`TIME_ZONE=`: the
computer's zone).

**A relative folder** is taken from the repository root, except
`PHOTO_LIBRARY_ROOT`, as noted.

**When a change is seen.** The **Seen:** line under each setting's values
names one of these:

- *API restart*: read once when the API starts. Restart it on a
  development machine as *What is live* says
  ([Windows](runtime-operations-windows.md#what-is-live),
  [Linux](runtime-operations-linux.md#quick-reference)); on a server, restart
  its service ([Windows](deployment-windows.md#6-run-the-api-at-start-up),
  [Linux](deployment-linux.md#keeping-it-running)).
- *Next script run*: each script reads it as it starts.
- *Frontend build*: written into the pages when they are built. Run
  `npm run build` in `frontend`; restart a running development server.
- *Caddyfile render*: written into the web server's configuration when it
  is rendered for a public server. Caddy is then restarted
  ([deployment-windows.md](deployment-windows.md), step 7).

## Required

Two settings have no usable default:

- **`JWT_SECRET`**, everywhere: the API does not start without it.
- **`DATABASE_URL`**, on any machine whose database another machine can
  reach. The default's password is published in this repository, and the
  API refuses it for a database that is not on this machine.

`FIRST_ADMIN_PASSWORD` is needed only by `python -m app.seed`, on a trial
installation. Everything else may be left out.

**Before anything outside this machine can reach the system**, also:

- set `SHOP_OPEN` (`false` until opening day);
- set `CORS_ORIGINS` if the pages are served from anywhere but the API's
  own address;
- change the password of any account still on a development one
  (**People**).

## Database

| Setting | Required | Default | Values |
|---|---|---|---|
| `DATABASE_URL` | on a server | `postgresql+psycopg://ccwebdb:devpassword@localhost:5432/ccwebdb` | a SQLAlchemy address, `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DATABASE`. One that is no database address is refused. It holds the database password. The published password `devpassword` is refused unless the host is this machine (`localhost`, `127.0.0.1`, `::1`). The scripts start the local cluster on its port<br><br>**Seen:** API restart; next script run |
| `CCWEB_DB_CLUSTER_DIR` | no | `.pgdata` | the folder of the cluster this machine's scripts start and stop<br><br>**Seen:** Next script run |
| `CCWEB_TEST_DB_CLUSTER_DIR` | no | `.pgdata.test` | the folder of the tests' own cluster, where they build and drop their databases<br><br>**Seen:** Next script run |
| `CCWEB_TEST_DB_PORT` | no | `5433` | a port, 1-65535. Refused when it is `DATABASE_URL`'s own port on this machine, which would put the tests' databases in the collection's cluster<br><br>**Seen:** Next script run |
| `TEST_DATABASE_URL` | no | unset: `ccwebdb_test` on the test cluster | an address like `DATABASE_URL`'s, whose database name ends in `_test` and is not the application's own. The tests refuse anything else<br><br>**Seen:** Next test run |

## Sign-in

| Setting | Required | Default | Values |
|---|---|---|---|
| `JWT_SECRET` | **yes** | none | signs every session: anyone who knows it can make a manager's. At least 32 characters, and not one published in this repository (`config.PUBLISHED_SECRETS`). Use a different one on every machine; make one with `python -c "import secrets; print(secrets.token_hex(32))"`<br><br>**Seen:** API restart (signs everyone out) |
| `JWT_ALGORITHM` | no | `HS256` | `HS256`, `HS384` or `HS512`. The secret is a shared key, so only an HMAC algorithm works. Leave it<br><br>**Seen:** API restart (signs everyone out) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | no | `30` | whole minutes a session lasts before the browser renews it<br><br>**Seen:** API restart |
| `REFRESH_TOKEN_EXPIRE_DAYS` | no | `14` | whole days someone stays signed in without typing a password<br><br>**Seen:** API restart |
| `FIRST_ADMIN_EMAIL` | no | `admin@example.com` | the sign-in of the administrator `python -m app.seed` creates<br><br>**Seen:** Next `app.seed` |
| `FIRST_ADMIN_PASSWORD` | for `app.seed` | none | that administrator's password. `python -m app.create_admin` also takes it when set, instead of asking. At least 12 characters, and not one published in this repository (`seed.PUBLISHED_PASSWORDS`). Neither command checks an account that already exists<br><br>**Seen:** Next `app.seed` or `app.create_admin` |

## The shop and purchases

| Setting | Required | Default | Values |
|---|---|---|---|
| `SHOP_OPEN` | no | `true` | `true` or `false`; `false` until opening day. When `false`, a visitor who is not signed in sees only a coming-soon page and sign-in, and the API refuses them the catalog (403 *The shop is not open yet*) and registration. Signed-in accounts and the console are unaffected. The pages ask `/api/shop`, so no rebuild is needed<br><br>**Seen:** API restart |
| `SHOP_SHIPPING_FLAT` | no | `0` | the shipping charged once per order, in dollars<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_USPS_INSURANCE` | no | `false` | `true` or `false`: whether to add USPS's fee to cover the items' value, above $100. The fees are in `backend/app/usps_fees.py`<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_TAX_STATE` | no | empty: no tax | a two-letter state code, such as `CT`. Sales tax is charged only on orders shipped to this state; orders shipped elsewhere pay none<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_TAX_RATE` | no | `0` | a fraction from 0 to 1, not a percentage: `0.0635` is 6.35%<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_TAX_SHIPPING` | no | `true` | `true` or `false`: whether shipping is taxed too, in proportion to the taxable items<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_TAX_EXEMPT_KINDS` | no | empty: none | item kind codes not taxed, comma-separated, such as `bullion`. A code the database does not hold stops the API at start-up<br><br>**Seen:** API restart; orders placed afterwards |
| `SHOP_OWNER_EMAIL` | no | empty | the owner's address. The shop mails it when an order is paid, when PayPal reports a dispute, a refund made on PayPal's own site, or a payment that came after an order was canceled, and when a buyer sends a message (naming the buyer, never the text). Unset, nothing is sent<br><br>**Seen:** API restart |
| `PAYPAL_ENV` | no | `sandbox` | `sandbox` or `live`: which PayPal the shop talks to. Use `sandbox` until the whole flow has been tried there. The client id, secret and webhook id must come from an app in the same one<br><br>**Seen:** API restart |
| `PAYPAL_CLIENT_ID` | no | empty: payments are off | the app's client id, from developer.paypal.com under Apps & Credentials. Unset, the shop takes no payments and **Place order** records the order as before. Set, the shop offers PayPal, Venmo and card payment, and the id is the only value sent to the browser. Needs `PAYPAL_CLIENT_SECRET` too<br><br>**Seen:** API restart |
| `PAYPAL_CLIENT_SECRET` | with `PAYPAL_CLIENT_ID` | empty | the app's secret. A secret: set it in `.env` only, never in a committed file, a service template or a chat. With only one of the id and the secret set, the API refuses to start<br><br>**Seen:** API restart |
| `PAYPAL_WEBHOOK_ID` | no | empty | the id PayPal gives the app's webhook (`https://<domain>/api/paypal/webhook`). It verifies that a notification came from PayPal. Unset, the API starts and logs a warning, and every notification is refused: payments and refunds still work, but a dispute, a refund made on PayPal and a missed capture are not seen<br><br>**Seen:** API restart |
| `SHOP_PAYMENT_TIMEOUT` | no | `30` | whole minutes an unpaid checkout is held. After that the sweep (every 60 seconds) asks PayPal: money PayPal took is recorded and the order marked paid, or, when the order was canceled meanwhile, recorded and the order flagged for a refund; a capture PayPal holds as pending is noted and left; otherwise the sweep cancels the order and returns its stock. From 5 to 1440<br><br>**Seen:** API restart; checkouts older than the new value are swept at once |
| `MARKET_TOKEN_KEY` | no | empty: marketplaces are off | a Fernet key that seals the OAuth tokens stored in the database. Make one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. A secret: set it in `.env` only, and keep a copy; lose it and every marketplace must be connected again<br><br>**Seen:** API restart |
| `ETSY_API_KEY` | with `ETSY_SHARED_SECRET` | empty | the Etsy app's API key (keystring), from etsy.com/developers under Your Apps. With only one of the key and the secret set, the API refuses to start<br><br>**Seen:** API restart |
| `ETSY_SHARED_SECRET` | with `ETSY_API_KEY` | empty | the Etsy app's shared secret. A secret: set it in `.env` only, never in a committed file, a service template or a chat<br><br>**Seen:** API restart |
| `ETSY_WEBHOOK_SECRET` | no | empty: Etsy's events are refused (503) and sales are found by the order check alone | the signing secret, starting `whsec_`, of the events address `https://<site>/api/marketplaces/etsy/events`: on that endpoint's details page in Etsy's Webhook portal, hidden until revealed. Not the app's shared secret (`ETSY_SHARED_SECRET`). A secret: set it in `.env` only, never in a committed file, a service template or a chat<br><br>**Seen:** API restart |
| `EBAY_ENV` | no | `sandbox` | which eBay the three settings below belong to: `sandbox`, eBay's practice site, where nothing is really sold, or `live`. Changing it needs the other eBay's settings and eBay connected again<br><br>**Seen:** API restart |
| `EBAY_CLIENT_ID` | with the next two | empty | the eBay app's client id (App ID), from developer.ebay.com under Application Keys. With only some of the client id, client secret and RuName set, the API refuses to start<br><br>**Seen:** API restart |
| `EBAY_CLIENT_SECRET` | with `EBAY_CLIENT_ID` | empty | the eBay app's client secret (Cert ID). A secret: set it in `.env` only, never in a committed file, a service template or a chat<br><br>**Seen:** API restart |
| `EBAY_RUNAME` | with `EBAY_CLIENT_ID` | empty | the RuName eBay gives the app's sign-in settings, under User Tokens; its accept address there is `https://<site>/api/marketplaces/ebay/callback`<br><br>**Seen:** API restart |
| `EBAY_VERIFICATION_TOKEN` | no | empty: eBay's check of the account-deletion address is answered 503 | 32 to 80 letters, digits, `_` or `-` of your own making, entered here and in eBay's portal beside the address `https://<site>/api/marketplaces/ebay/account-deletion`. eBay wants that address before it lets an app use the live site. A secret: set it in `.env` only<br><br>**Seen:** API restart |
| `MARKET_PRICE_DIVISOR` | no | `0.85` | a number from 0.5 to 1: the shop price is divided by it to give a marketplace price, so `0.85` lists an $8.50 item at $10.00. `1` lists at the shop price. Outside 0.5-1 the API refuses to start<br><br>**Seen:** API restart |
| `MARKET_CHECK_MINUTES` | no | `5` | whole minutes between checks for marketplace orders. From 1 to 60<br><br>**Seen:** API restart |
| `SHOP_MESSAGES_PER_DAY` | no | `20` | the most messages one buyer may send the shop in any rolling 24 hours, counted from the messages stored. Past it the shop answers 429 and the buyer waits for the oldest to age out. The owner is not limited. From 1 to 1000<br><br>**Seen:** API restart |
| `SHOP_ORDER_NAME_YEARS` | no | `7` | how many years after an order a deleted customer's name and address stay on it, for the tax records; then they are removed. The shop's Privacy page says seven years: change both. From 1 to 50<br><br>**Seen:** API restart |
| `SHOP_MAIL_KEEP_DAYS` | no | `90` | how many days the shop keeps its own copies of the mail it sent. The shop's Privacy page says 90 days: change both. From 7 to 3650<br><br>**Seen:** API restart |
| `SMTP_HOST` | no | empty: mail is queued, never sent | the mail server's name, which must be the name on its certificate (on classobjects, `mail.classobjects.com`), not `localhost`: the certificate is checked. Set, the API sends queued mail every 30 seconds over STARTTLS, and `MAIL_FROM` is required<br><br>**Seen:** API restart |
| `SMTP_PORT` | no | `587` | the mail server's STARTTLS port<br><br>**Seen:** API restart |
| `SMTP_USERNAME` | no | empty: no login | the login the mail server wants, if any<br><br>**Seen:** API restart |
| `SMTP_PASSWORD` | no | empty | that login's password. A secret: set it in `.env` only, never in a committed file or a service template<br><br>**Seen:** API restart |
| `MAIL_FROM` | with `SMTP_HOST` | none | the address mail is sent from. With `SMTP_HOST` set and this unset, the API refuses to start<br><br>**Seen:** API restart |
| `SALES_TAX_RATE` | no | `0`: no tax | a fraction from 0 to 1, not a percentage: `0.0635` is 6.35%. A value outside 0-1 is refused, so `6.35` cannot multiply every cost by 7.35. Copied onto each item when it is created (*Sales tax on acquisitions* in [system-administration.md](system-administration.md))<br><br>**Seen:** API restart; items created afterwards |
| `SALES_TAX_INCLUDES_SHIPPING` | no | `true` | `true` or `false`: whether shipping is part of the taxed amount. Copied onto each item like the rate<br><br>**Seen:** API restart; items created afterwards |
| `DEFAULT_ITEM_KIND` | no | `coin` | the kind a new item on a purchase starts as; any item can still be given another. The console also opens on its inventory: Currency for `currency`, Coins for any other kind. An active `item_kind` code -- as shipped: `coin`, `currency`, `bullion`, `set`, `medal`, `token`, `other`, `unknown`. Any other, or a retired one, is refused, and the message names the kinds there are (not checked when the database is down at start-up)<br><br>**Seen:** API restart |
| `LABEL_LOOKUP_URL` | no | `/management/inventory/{view}?item_code={item_code}`: the item on its inventory screen | the address the console's **Scan a label** page opens for a scanned item. `{item_code}` becomes the item's code (`CC-002427`) and is required -- an address without it is refused; `{view}` becomes the screen listing it, `coins` or `currency`. One under `/management` opens in the console; any other, another site's included, opens as a page of its own ([label-scan-design.md](specs/label-scan-design.md))<br><br>**Seen:** API restart |
| `TIME_ZONE` | no | empty: the computer's own zone | an IANA zone name, such as `America/New_York`; an unknown name is refused. It decides which day a moment falls on in reports and backup names; stored times are UTC either way. Set it on a server whose clock runs on UTC<br><br>**Seen:** API restart |
| `VITE_SHOP_NAME` | no | empty: `Coin Shop` | the shop's name, in its header, page titles and coming-soon page. In the shop's and the console's headers it follows the logo, `frontend/public/brand/logo.svg`. Replace that file with your own, keeping its name; with none there, the name stands alone<br><br>**Seen:** Frontend build |
| `VITE_SHOP_OWNER` | no | empty: no one named | the legal name in the footer's copyright line<br><br>**Seen:** Frontend build |
| `VITE_SHOP_EMAIL` | no | empty: no email line | the address the shop's **Contact us** page offers as a mail link<br><br>**Seen:** Frontend build |
| `VITE_SHOP_PHONE` | no | empty: no phone line | the number the shop's **Contact us** page offers as a call link, written with its country code: `+18605550100`. It is shown grouped for reading, `+1 860-555-0100`<br><br>**Seen:** Frontend build |
| `VITE_DIGICERT_SEAL_ID` | no | empty: no seal | the eight characters after `DigiCertClickID_` in DigiCert's seal code, for the certificate the shop is served under<br><br>**Seen:** Frontend build |

## The API

| Setting | Required | Default | Values |
|---|---|---|---|
| `API_PREFIX` | no | `/api` | the path every endpoint is under. Leave it: changing it moves every endpoint, and the frontend and Caddyfile expect `/api`<br><br>**Seen:** API restart |
| `CORS_ORIGINS` | when served elsewhere | the development server's two: `http://localhost` and `http://127.0.0.1` at `CCWEB_FRONTEND_PORT` | a JSON list of the addresses whose pages may call the API from a browser, such as `["https://classobjects.com"]`. Not needed when Caddy serves the pages and the API at one address<br><br>**Seen:** API restart |

## Photographs

| Setting | Required | Default | Values |
|---|---|---|---|
| `MEDIA_ROOT` | no | `media` in the repository | the folder holding `originals` and `derivatives`, best given as a full path. **The bytes are not in the database**, so no database backup holds them (`python -m app.media_backup copy` does). The API refuses to start when the folder holds none of the five newest photographs the database names (`MEDIA_ROOT is ..., which holds none of the 5 newest photographs` in `backend.log`). With the database down, it logs `photograph folder not checked` and starts<br><br>**Seen:** API restart; next script run |
| `PHOTO_LIBRARY_ROOT` | no | `photos` in the repository | where `python -m app.photo_import` looks for files. Give a full path: a relative one is taken from wherever the command was started<br><br>**Seen:** Next `app.photo_import` |
| `THUMBNAIL_MAX_PX` | no | `320` | pixels, the longest edge of the small rendition<br><br>**Seen:** API restart; new photographs only |
| `WEB_MAX_PX` | no | `1600` | pixels, the longest edge of the large rendition. Originals are never served<br><br>**Seen:** API restart; new photographs only |
| `MAX_UPLOAD_BYTES` | no | `26214400` (25 MB) | bytes. A larger upload is refused before anything is decoded<br><br>**Seen:** API restart |
| `MAX_IMAGE_PIXELS` | no | `50000000` | pixels. A larger image is refused, so a small file that decodes to gigabytes cannot be opened<br><br>**Seen:** API restart |

Changing the rendition sizes does not regenerate the photographs already
stored.

## Development server

| Setting | Required | Default | Values |
|---|---|---|---|
| `CCWEB_API_HOST` | no | `127.0.0.1` | the address the scripts start the API on. `frontend/dev-server.json` holds the default, which the frontend reads too<br><br>**Seen:** Next script run |
| `CCWEB_API_PORT` | no | `8000` | a port, 1-65535<br><br>**Seen:** Next script run |
| `CCWEB_FRONTEND_HOST` | no | `127.0.0.1` | the address of the development server<br><br>**Seen:** Next script run |
| `CCWEB_FRONTEND_PORT` | no | `5173` | a port, 1-65535<br><br>**Seen:** Next script run |
| `CCWEB_PGADMIN_PORT` | no | `5050` | a port, 1-65535, for pgAdmin when used<br><br>**Seen:** Next script run |
| `CCWEB_SONAR_PORT` | no | `9000` | a port, 1-65535, for SonarQube when used<br><br>**Seen:** Next script run |
| `CCWEB_GUIDE_API_PORT` | no | `8010` | a port, 1-65535, for the API of the stack that retakes the screen guide's pictures ([backend/ui_guide/README.md](../backend/ui_guide/README.md))<br><br>**Seen:** Next `python -m ui_guide` |
| `CCWEB_GUIDE_FRONTEND_PORT` | no | `5183` | a port, 1-65535, for that stack's frontend<br><br>**Seen:** Next `python -m ui_guide` |
| `CCWEB_GUIDE_BROWSER_PORT` | no | `9334` | a port, 1-65535, for the headless Chrome that stack drives<br><br>**Seen:** Next `python -m ui_guide` |
| `CCWEB_GUIDE_DIR` | no | `.runtime/ui-guide` | the folder holding that stack's photographs, browser profile and logs; never the collection's `MEDIA_ROOT`<br><br>**Seen:** Next `python -m ui_guide` |
| `CCWEB_CONDA_ENV` | no | `ccwebdb` | the conda environment the scripts activate<br><br>**Seen:** Next script run |
| `CCWEB_CONDA_ROOT` | no | found: from `CONDA_EXE`, then `conda` on `PATH`, then a `miniforge3` folder in the home folder | the conda installation's folder<br><br>**Seen:** Next script run |

## Logs and backups

| Setting | Required | Default | Values |
|---|---|---|---|
| `CCWEB_LOG_DIR` | no | `logs` | the folder the scripts write logs to ([logs/README.md](../logs/README.md))<br><br>**Seen:** Next script run |
| `CCWEB_LOG_KEEP` | no | `3` | how many files of each log are kept, the current one included, at least 1<br><br>**Seen:** Next script run |
| `CCWEB_LOG_MAX_BYTES` | no | `1073741824` (1 GiB) | the size at which a log rolls over, in bytes, at least 1024<br><br>**Seen:** Next script run |
| `CCWEB_BACKUP_DIR` | no | `ccwebdb-backup` in the home folder | where the routine backup writes. Choose somewhere that leaves the machine: a synced folder or a network share<br><br>**Seen:** Next backup |
| `CCWEB_BACKUP_TIME` | no | `20:00` | the local time of day the scheduled backup runs, `HH:MM` from `00:00` to `23:59`. Anything else is refused<br><br>**Seen:** `ccweb_backup /schedule` (Linux: `ccweb_backup.sh --schedule`) again |
| `CCWEB_ARCHIVE_DIR` | no | `ccwebdb-backups` beside the repository folder | where database dumps, workbook exports and media copies go when a command is given no folder<br><br>**Seen:** Next command |

## Public site

| Setting | Required | Default | Values |
|---|---|---|---|
| `CCWEB_SITE_DOMAIN` | on a public server | empty | the domain, without `https://` or `www.`, such as `classobjects.com`<br><br>**Seen:** Caddyfile render |
| `CCWEB_TLS_CERT` | no | empty | the full path of the certificate chain (`fullchain.pem`). With both empty, Caddy obtains and renews a free certificate itself. One without the other is refused<br><br>**Seen:** Caddyfile render |
| `CCWEB_TLS_KEY` | no | empty | the full path of the certificate's key; set it with `CCWEB_TLS_CERT`<br><br>**Seen:** Caddyfile render |
| `CCWEB_SITE_ROOT` | no | `frontend/dist` | the built pages Caddy serves: a copy it can read, where it cannot read the repository<br><br>**Seen:** Caddyfile render |
| `CCWEB_CADDY_IMPORT` | no | empty: nothing imported | a Caddyfile, or a pattern such as `C:/caddy/sites/*.caddy`, for other sites the server runs beside the shop. Keep them outside the repository<br><br>**Seen:** Caddyfile render |
| `CCWEB_CADDY_LOG` | on a Windows server | empty: standard error | the file Caddy writes its log to, such as `C:/caddy/logs/caddy.log`. Caddy creates the folder and rolls the file at 100 MB, keeping ten. When empty, the log goes to standard error, which systemd keeps in the journal and a Windows service throws away<br><br>**Seen:** Caddyfile render, then a Caddy restart |

## Environment variables that are not `.env` settings

Nothing the API needs to run comes from anywhere but the settings above.
The variables below are read too, but none belongs in `.env`. They are
either the system's own, or set in a command window for one task and gone
when it closes.

### Set for one task, never stored

| Variable | Read by | Why not in `.env` |
|---|---|---|
| `PGPASSWORD`, `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE` | PostgreSQL's own commands -- `psql`, `pg_dump`, `pg_restore`, `createdb`, `dropdb` -- and `.\scripts\ccweb_psql.cmd`, which fills in any left unset from `DATABASE_URL` | they point those commands at one database for one task, such as the rehearsal copy of *Applying a schema release* ([system-administration.md](system-administration.md)). Stored, they would point every later command there too, and `PGPASSWORD` would be a second copy of the password |
| `FIRST_ADMIN_PASSWORD` | `python -m app.seed`, `python -m app.create_admin` | it is a setting, so it may be in `.env`. But it is wanted once, when the first account is made, and a password left in a file after its use is one more to keep safe. Give it in the window instead and clear it after; see below |

In cmd, ask for the value in a block of its own, so nothing pasted with it
is taken as the answer:

```console
set /p FIRST_ADMIN_PASSWORD=First administrator's password:
```

```console
cd /d %USERPROFILE%\dev\ccweb\backend
python -m app.create_admin --email YOUR_EMAIL
set "FIRST_ADMIN_PASSWORD="
```

In bash: `read -rs FIRST_ADMIN_PASSWORD && export FIRST_ADMIN_PASSWORD`,
then the command, then `unset FIRST_ADMIN_PASSWORD`.

**Any setting can be given this way**: a variable of the same name wins
over `.env`. That is also its trap. A variable stored for the whole
account -- with `setx`, in Windows' *Environment Variables* dialog, or in a
shell profile -- silently overrides `.env` for every program started
afterwards, the API task included. No message says so.

Keep the settings in `.env` and nowhere else. A stored variable is not
safer either: Windows keeps it in the registry, readable by the account,
just as `.env` is readable by the accounts its folder allows.

### Provided by the system: do not set

| Variable | Read by |
|---|---|
| `USERPROFILE` (Windows), `HOME` (Linux) | the scripts, for the defaults in the home folder (`CCWEB_BACKUP_DIR`, the conda search) |
| `HOMEDRIVE`, `HOMEPATH`, `SystemDrive`, `USERNAME` | `ccweb_env.cmd`, to find the home folder when a scheduled task starts without `USERPROFILE` |
| `OneDrive`, `OneDriveConsumer`, `OneDriveCommercial` | `ccweb_backup.cmd`, to pin a backup folder inside OneDrive so it stays on the device when no one is signed in |
| `XDG_CONFIG_HOME` | `ccweb_backup.sh --schedule`, for where systemd's user units go |
| `CONDA_EXE`, `CONDA_PREFIX`, `CONDA_DEFAULT_ENV` | the scripts, to find conda and to tell whether the `ccwebdb` environment is already active |
| `TEMP`, `SystemRoot` | the scripts, for scratch files and Windows' own commands |
| `USER` | `ccweb_backup.sh --schedule`, to let the account's backup timer run while signed out |
| `TZ` | the frontend's tests, which set it themselves to prove dates come out the same in any zone. Use `TIME_ZONE` for the business's zone |
