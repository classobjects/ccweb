# Marketplace listings, foundation and Etsy: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An item can be offered at one price on the web store and on a connected Etsy shop at once; ccweb creates and updates the Etsy listing, finds Etsy sales every few minutes, and a sale anywhere marks the item sold everywhere with every page kept.

**Architecture:** Claims become one-per-item-per-platform for connected platforms; `offering_writes` keeps the listing set (an item's active listings) at one price and ends or zeroes it together. Marketplace calls live in `app/marketplaces/` behind a `MarketplaceClient` protocol, made only after ccweb's transaction commits; listings carry a sync state that a background order check retries. Sold store listings become publicly visible through a new `end_reason`.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, httpx (sync), `cryptography` (Fernet), React + Vite console and store, pytest, vitest.

**Spec:** `docs/specs/marketplace-listings-design.md` (issue classobjects/ccweb#30). Also read `docs/specs/selling-design.md` (the rules this changes) and `docs/specs/lock-order-design.md`.

## Global Constraints

- CLAUDE.md governs: no heredocs; docstring on every public class, method and function, every function annotated; no `noqa`, `type: ignore`, `eslint-disable`; LF endings; docs describe the current state only.
- `ruff`, `mypy`, `eslint`, `prettier`, pytest and vitest stay at zero findings; `scripts\ccweb_check.cmd` passes.
- Tests use the 5433 test cluster: `TEST_DATABASE_URL=postgresql+psycopg://ccwebdb:devpassword@localhost:5433/ccwebdb_test`, run with `-n 4`, one pytest session at a time. No agent runs alembic or psql against `ccwebdb`.
- **No test calls the real Etsy.** Etsy is faked with `httpx.MockTransport`.
- New settings follow the PayPal pattern: field in `backend/app/config.py` `Settings`, a commented line in `.env.example`, a row in `docs/settings.md` (a test compares them); secrets `Field(default=None, repr=False)`.
- Settings: `ETSY_API_KEY`, `ETSY_SHARED_SECRET`, `MARKET_TOKEN_KEY` (secrets); `MARKET_PRICE_DIVISOR` default `0.85`, range 0.5 to 1; `MARKET_CHECK_MINUTES` default `5`, range 1 to 60.
- Etsy scopes: `listings_r listings_w listings_d shops_r transactions_r`; PKCE S256; base URL `https://openapi.etsy.com`; header `x-api-key: <keystring>:<shared secret>`.
- Tokens never appear in logs, API responses, `last_error`, `sync_error` or exception text.
- No marketplace call while a database row lock is held: calls run after commit.
- `listing.end_reason` values: `sold`, `withdrawn`. `listing.sync_state` values: `ok`, `pending`, `failed`.
- History notes: other listings ended by a sale read `ended: sold through listing #N` (the existing wording).
- A sold public page shows the item, Sold and the price; never the buyer, platform or date.
- Every new console field and control has a help topic.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; messages via a file and `git commit -F`; each commit message ends its first paragraph with `Refs #30`.

## Review Focus

1. An Etsy order arrives for an item whose store order is pending (stock 0): not recorded, Needs attention, owner mailed. Pinned in Task 9.
2. An Etsy price push fails, then the owner changes the price again: the retry sends the current price, not the failed one. Pinned in Task 8.
3. Etsy refuses the refresh token: connection marked signed out, the check skips it, no exception escapes the task, no token text in `last_error`. Pinned in Task 6 and Task 9.
4. The same receipt is returned by two passes (it was modified): one sale only. Pinned in Task 9.
5. A store order is cancelled after Etsy was set to quantity 0: the Etsy listing returns to quantity 1 and is marked pending. Pinned in Task 4.

---

### Task 1: Settings and token sealing

**Files:**
- Modify: `pyproject.toml` (add `cryptography>=44` to `dependencies`, then `uv lock`), `backend/app/config.py`, `backend/app/shop_settings_check.py`, `.env.example`, `docs/settings.md`
- Create: `backend/app/marketplaces/__init__.py`, `backend/app/marketplaces/sealing.py`
- Test: `backend/tests/test_marketplace_sealing.py`

**Interfaces:**
- Produces: `settings.etsy_api_key: str | None`, `settings.etsy_shared_secret: str | None`, `settings.market_token_key: str | None`, `settings.market_price_divisor: Decimal`, `settings.market_check_minutes: int`; property `settings.marketplaces_on -> bool` (true when `market_token_key` is set); `sealing.seal(plain: str, *, config: Settings = settings) -> str`, `sealing.unseal(sealed: str, *, config: Settings = settings) -> str`, `sealing.SealError(Exception)`.

- [ ] **Step 1: Write failing tests** `test_seal_round_trip` (unseal(seal("tok")) == "tok", sealed != "tok"), `test_unseal_wrong_key_raises_seal_error_without_text` (message contains no part of the sealed or plain value), `test_seal_without_key_refuses` (SealError), `test_divisor_bounds` (0.49 and 1.01 refused by `Settings`), `test_etsy_keys_paired` (`shop_settings_check` refuses one of `ETSY_API_KEY`/`ETSY_SHARED_SECRET` without the other).
- [ ] **Step 2: Run, verify failure.** `cd backend && python -m pytest tests/test_marketplace_sealing.py -n 0` fails on import.
- [ ] **Step 3: Implement.** Fernet with the key from `MARKET_TOKEN_KEY` (a Fernet key; `.env.example` explains generating it with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` as a console block). Wrap `InvalidToken` in `SealError("stored marketplace token could not be read")`.
- [ ] **Step 4: Run** the new tests and `tests/test_settings*.py` (the `.env.example` / `settings.md` agreement test): pass.
- [ ] **Step 5: Commit** "Marketplaces: settings and sealed tokens".

### Task 2: Schema: connections, marketplace orders, end reason, sync state, claims per platform

**Files:**
- Create: `backend/alembic/versions/<rev>_marketplace_listings.py`, `backend/app/models/marketplaces.py`
- Modify: `backend/app/models/sales.py` (Listing columns, OfferClaim index), `backend/app/models/__init__.py`
- Test: `backend/tests/test_marketplace_schema.py`

**Interfaces:**
- Produces: `ListingEndReason(StrEnum)`: `sold`, `withdrawn`; `ListingSyncState(StrEnum)`: `ok`, `pending`, `failed`; `Listing.end_reason: ListingEndReason | None`, `Listing.sync_state: ListingSyncState | None` (NULL for listings ccweb does not send), `Listing.sync_error: str | None`, `Listing.synced_at: datetime | None`.
- `MarketplaceConnection` (table `marketplace_connection`): `id`, `sales_venue_id` (unique FK), `provider` (String 16: `etsy`), `is_enabled` (bool, default false), `shop_id` (String 64, nullable), `shop_name`, `refresh_token_enc`, `access_token_enc` (Text, nullable), `access_expires_at`, `signed_out` (bool, default true), `settings` (JSONB, default `{}`), `orders_checked_until`, `last_checked_at` (timestamptz), `last_error` (Text); `sales_venue` relationship; VersionedMixin, TimestampMixin.
- `MarketplaceOrder` (table `marketplace_order`): `id`, `connection_id` FK, `external_order_id` (String 64; unique with `connection_id`), `external_status` (String 32), `listing_id` FK nullable, `sales_order_id` FK nullable, `tax_amount` (Numeric 12,2, nullable: the tax the marketplace collected), `needs_attention` (bool), `note` (Text), `dismissed_at`, `seen_at`.
- OfferClaim: replace `uq_offer_claim_active` (one active claim per item) with `uq_offer_claim_active_venue` on `(inventory_item_id, sales_venue_id) WHERE state='active'`; add `OfferClaim.sales_venue_id` (NOT NULL, filled from the listing in the migration and on insert by `offering_writes`).

- [ ] **Step 1: Write failing tests**: `test_end_reason_backfill` (migration helper `backfill_end_reason(connection)` sets `sold` where the listing's last history note starts with "sold" or "ended: sold through", else `withdrawn`; active listings stay NULL); `test_two_active_claims_on_two_venues_allowed` and `test_two_active_claims_same_venue_refused` (IntegrityError); `test_marketplace_order_unique_per_connection`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement** models and the migration (down_revision = current head from `alembic heads` run against the test cluster only); the backfill is a function in the migration module, imported by the test.
- [ ] **Step 4: Run** new tests plus `tests/test_claim_invariant.py tests/test_listing_status_history.py`: pass.
- [ ] **Step 5: Commit** "Marketplaces: connections, orders, end reason and claims per platform".

### Task 3: Offering rules: listing sets, one price, ending together

**Files:**
- Modify: `backend/app/offering_writes.py`, `backend/app/sales_writes.py`, `backend/app/routers/offers.py`, `backend/app/schemas.py`
- Create: `backend/app/listing_sets.py`
- Test: `backend/tests/test_listing_sets.py`

**Interfaces:**
- Consumes: Task 2 models.
- Produces (in `listing_sets.py`): `is_connected(db: Session, venue_id: int) -> bool` (connection exists, enabled, not signed out); `set_of(db: Session, listing: Listing) -> list[Listing]` (the item's active listings, this one included; a lot listing's set is itself); `set_price(db: Session, listing: Listing, price: Decimal) -> list[Listing]` (sets `price` on the set, marks connected ones `sync_state=pending`, returns the changed listings); `end_everywhere(db: Session, listing: Listing, *, by: User) -> list[Listing]` (ends the set withdrawn).
- `offering_writes._end(...)` gains `reason: ListingEndReason` and writes `end_reason`; `end_offer(..., sold=True)` ends every other active listing in the set as `ended: sold through listing #N` with `end_reason=sold`, and marks connected ones `sync_state=pending`.
- `offering_writes.offer(...)` accepts several venues for one item when every venue but the store is connected; takes the set's price when the item is already active; refuses a hand-managed venue while the item is active on a connected one with "is for sale on <venue>: end it everywhere first"; new connected listings start `sync_state=pending`.
- `POST /api/offers` body gains `venue_ids: list[int]`; the existing `venue_id` stays accepted as `[venue_id]` until Task 10 moves the console to `venue_ids` and removes `venue_id`. `PATCH /api/listings/{id}` price change goes through `set_price`. New `POST /api/listings/{id}/end-everywhere`.

- [ ] **Step 1: Write failing tests**: `test_offer_store_and_etsy_together` (two active listings, two active claims, same price); `test_offer_takes_existing_set_price`; `test_hand_managed_refused_while_on_connected` (message contains "end it everywhere first"); `test_set_price_changes_all_and_marks_pending`; `test_sale_ends_set_as_sold` (other listing ended, note `ended: sold through listing #N`, `end_reason == "sold"`, pending); `test_end_one_keeps_others`; `test_end_everywhere_ends_set_withdrawn`; `test_lot_listing_unchanged` (lots still one platform). The autouse claim and disposition invariants must hold in each.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement.** Keep `lock_for_sale` order (lot, items, listings). Hand-managed behavior (pause/resume the store listing) unchanged.
- [ ] **Step 4: Run** new tests plus `tests/test_offering_writes.py tests/test_sales_writes.py tests/test_record_sale_api.py tests/test_offers_api.py tests/test_for_sale_guards.py`: pass.
- [ ] **Step 5: Commit** "Selling: an item on the store and connected platforms at one price".

### Task 4: A store sale zeroes the set; a cancelled one restores it

**Files:**
- Modify: `backend/app/order_writes.py` (`_after_stock_change`)
- Test: `backend/tests/test_listing_sets_stock.py`

**Interfaces:**
- Consumes: `listing_sets.set_of`.
- Produces: when a store item listing's stock goes from >0 to 0, every other active listing in its set gets `quantity_available = 0` and connected ones `sync_state=pending`; when it goes from 0 back to >0 (`return_stock`), they return to 1 and pending.

- [ ] **Step 1: Write failing tests**: `test_checkout_zeroes_etsy_listing` (place a store order; the Etsy listing is active, quantity 0, pending); `test_cancel_restores_etsy_listing` (Review Focus 5: `return_stock`, Etsy quantity 1, pending); `test_lot_store_sale_unaffected`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement** inside `_after_stock_change`; rows are already locked by the caller's `lock_for_sale` path, so lock any additional set listings through `offering_writes` helpers in id order (lock-order-design.md), never ad hoc.
- [ ] **Step 4: Run** new tests plus `tests/test_order_writes.py tests/test_orders.py`: pass.
- [ ] **Step 5: Commit** "Selling: a store sale holds the item on every platform".

### Task 5: Sold store pages stay public

**Files:**
- Modify: `backend/app/offering_writes.py` (`visible_in_shop`, `shop_visible_filters`), `backend/app/routers/catalog.py`, `frontend/src/store/sold-state.js`, `frontend/src/store/pages/Catalog.jsx`, `frontend/src/store/pages/CoinDetail.jsx`, `docs/specs/store-item-page-design.md`
- Test: `backend/tests/test_catalog_sold_pages.py`, `frontend/src/store/sold-state.test.js`

**Interfaces:**
- Produces: `visible_in_shop(listing: Listing) -> bool` (own store, fixed price, and active or `end_reason == sold`); `shop_visible_filters() -> list[ColumnElement[bool]]`. `CatalogItemOut` gains `is_sold: bool` (true when quantity 0 or ended sold). `isSold(entry)` reads `is_sold`.

- [ ] **Step 1: Write failing tests**: `test_sold_elsewhere_page_public` (store listing ended sold: 200 for anonymous, `is_sold` true, no buyer/platform/date fields); `test_withdrawn_page_still_410`; `test_list_includes_sold_unless_in_stock`; vitest `isSold` true for `{is_sold: true}`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement**; `get_catalog_item` docstring rewritten for the new rule (the enumeration trade-off accepted by the owner, spec "Decisions").
- [ ] **Step 4: Run** `tests/test_catalog.py` and the new tests; `npx vitest run src/store`: pass.
- [ ] **Step 5: Commit** "Shop: sold pages stay up".

### Task 6: Etsy client

**Files:**
- Create: `backend/app/marketplaces/base.py`, `backend/app/marketplaces/etsy.py`, `backend/app/marketplaces/text.py`, `backend/tests/etsy_fake.py`
- Test: `backend/tests/test_etsy_client.py`

**Interfaces:**
- Produces in `base.py`: `MarketplaceError(Exception)` (safe text only), `SignedOut(MarketplaceError)`, `RateLimited(MarketplaceError)` with `retry_after: float`; dataclasses `ListingPayload(title: str, description: str, price: Decimal, quantity: int, year: int | None, photos: list[bytes])`, `RemoteListing(external_id: str, url: str)`, `RemoteOrder(external_order_id: str, status: str, paid: bool, cancelled: bool, listing_ids: list[str], item_total: Decimal, shipping: Decimal, tax: Decimal, fees: Decimal | None, updated_at: datetime)`, `ShopChoices(shipping_profiles, return_policies, readiness_states: list[tuple[str, str]])`; `class MarketplaceClient(Protocol)`: `create(payload: ListingPayload) -> RemoteListing`, `set_price(external_id: str, price: Decimal) -> None`, `set_quantity(external_id: str, quantity: int) -> None`, `withdraw(external_id: str) -> None`, `orders_since(since: datetime | None) -> list[RemoteOrder]`, `shop_choices() -> ShopChoices`, `search_categories(text: str) -> list[tuple[int, str]]`.
- `etsy.EtsyClient(connection: MarketplaceConnection, *, transport: httpx.BaseTransport | None = None, config: Settings = settings, now: Callable[[], datetime])`; it refreshes the access token when it expires within 60 s and writes new sealed tokens back onto the `connection` object (caller commits); a refused refresh raises `SignedOut` and sets `connection.signed_out = True`.
- `etsy.when_made(year: int) -> str` (Etsy bucket: `2020_2026`, `2010_2019`, `2007_2009`, `2000_2006`, decades `1990s`..`1900s`, `1800s`, `1700s`, `before_1700`); `etsy.TITLE_MAX = 140`.
- `text.plain_text(html: str) -> str`: paragraphs and `<br>` become line breaks, tags dropped, entities decoded, runs of blank lines collapsed.
- `etsy_fake.FakeEtsy`: an in-memory Etsy behind `httpx.MockTransport` with listings, receipts, token endpoint, and switches to refuse a call, return 429, or refuse refresh.

- [ ] **Step 1: Write failing tests**: `test_create_sends_required_fields` (who_made `someone_else`, when_made from year, taxonomy, shipping/return/readiness ids from `connection.settings`, `type=physical`, then images uploaded primary first, at most 10, then `state=active`); `test_title_over_140_refused_before_sending`; `test_no_year_refused`; `test_set_quantity_zero_and_back` (back to 1 reactivates a sold-out listing); `test_withdraw_sets_inactive`; `test_orders_since_maps_receipts` (paid, cancelled, listing ids, totals); `test_refresh_on_expiry_reseals`; `test_refresh_refused_signs_out` (Review Focus 3: `SignedOut`, `connection.signed_out`, message contains no token); `test_429_raises_rate_limited`; `test_when_made_buckets` (2026, 2007, 2006, 1999, 1801, 1700, 1650); `test_plain_text`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement.** Check every request and response field name against Etsy's OpenAPI document (`https://www.etsy.com/openapi/generated/oas/3.0.0.json`) and note any divergence from the spec in the module docstring. Price on update goes through the listing inventory endpoint.
- [ ] **Step 4: Run** the tests: pass.
- [ ] **Step 5: Commit** "Marketplaces: Etsy client".

### Task 7: Connecting Etsy

**Files:**
- Create: `backend/app/routers/marketplaces.py`, `backend/app/marketplaces/oauth.py`
- Modify: `backend/app/main.py` (router), `backend/app/schemas.py`
- Test: `backend/tests/test_marketplaces_api.py`

**Interfaces:**
- Produces routes (administrator only; 403 otherwise): `GET /api/marketplaces` (connections: venue, provider, shop, enabled, signed_out, last check, last error, chosen settings, needs-attention orders; never tokens); `POST /api/marketplaces` `{sales_venue_id, provider: "etsy"}` (refused 409 when the venue has an active listing: "end its listings first"); `POST /api/marketplaces/{id}/connect` -> `{authorize_url}`; `GET /api/marketplaces/etsy/callback?code&state` -> 303 to `/management/marketplaces`; `GET /api/marketplaces/{id}/choices`; `GET /api/marketplaces/{id}/categories?q=`; `PATCH /api/marketplaces/{id}` `{is_enabled?, settings?, version}`; `POST /api/marketplaces/{id}/check`; `POST /api/marketplace-orders/{id}/dismiss`.
- `oauth.start(user_id: int, connection_id: int, *, now) -> str` (authorize URL; state and verifier held in memory 10 minutes, bound to user); `oauth.finish(state: str, user_id: int, *, now) -> tuple[int, str]` (connection id, verifier) or raises.
- Redirect URI: `https://<CCWEB_SITE_DOMAIN>/api/marketplaces/etsy/callback` from runtime settings.

- [ ] **Step 1: Write failing tests**: `test_non_admin_forbidden`; `test_connect_refused_with_active_listings`; `test_callback_stores_sealed_tokens_and_shop` (FakeEtsy; response JSON of `GET /api/marketplaces` contains no token text); `test_callback_wrong_user_or_stale_state_refused`; `test_enable_requires_all_choices` (409 until shipping, return, readiness and taxonomy set).
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests: pass.
- [ ] **Step 5: Commit** "Marketplaces: connect an Etsy shop".

### Task 8: Sending listings after commit

**Files:**
- Create: `backend/app/marketplaces/sync.py`
- Modify: `backend/app/routers/offers.py` (after-commit calls)
- Test: `backend/tests/test_marketplace_sync.py`

**Interfaces:**
- Consumes: Tasks 3, 6, 7.
- Produces: `sync.push(db: Session, listing_ids: Sequence[int], *, client_for: Callable[[MarketplaceConnection], MarketplaceClient]) -> list[PushResult]` where `PushResult(listing_id: int, ok: bool, error: str | None)`. For each pending/failed listing, in its own short transaction: read the listing's **current** state (Review Focus 2), call create (no `external_id`), or set_price + set_quantity (active), or set_quantity 0 (ended sold) or withdraw (ended withdrawn); store `external_id`, `external_url`, `sync_state`, `sync_error`, `synced_at`. A `create` refused by Etsy ends that listing `withdrawn` with the refusal in `sync_error`. `SignedOut` stops pushing to that connection.
- The offer, price, end and end-everywhere routes call `push` after their commit and return the results with the response (`sync: list[PushResult]`).

- [ ] **Step 1: Write failing tests**: `test_offer_creates_on_etsy`; `test_create_refused_ends_etsy_listing_store_stands`; `test_failed_price_then_new_price_retry_sends_current` (Review Focus 2); `test_sold_elsewhere_sets_zero`; `test_withdraw_sets_inactive`; `test_signed_out_leaves_pending`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run**: pass.
- [ ] **Step 5: Commit** "Marketplaces: send listings to Etsy".

### Task 9: The order check

**Files:**
- Create: `backend/app/marketplaces/order_check.py`
- Modify: `backend/app/main.py` (`_lifespan`: start `order_check.run_checker(provide)` when `settings.marketplaces_on`), `backend/app/sales_writes.py` (`record_sale`/`record_sale_lines` gain `shipping: Decimal = Decimal(0)`, written to the order's `shipping_amount`)
- Test: `backend/tests/test_order_check.py`

**Interfaces:**
- Produces: `order_check.check_once(db_factory, connection_id: int, *, client_for, now: datetime) -> CheckResult` (`recorded: int`, `attention: int`, `retried: int`, `error: str | None`); `run_checker(provide)` loops every `MARKET_CHECK_MINUTES`.
- Per pass: push up to 20 pending/failed listings (Task 8), then `orders_since(orders_checked_until)`; each order in its own transaction: upsert `MarketplaceOrder`; skip if it names no listing ccweb made; if paid and not yet recorded: if the item is sold away or the listing's quantity is 0 or not active, mark `needs_attention` with note "already sold through listing #N" and mail `SHOP_OWNER_EMAIL`; otherwise `record_sale(listing, price=item_total, shipping=shipping, buyer_username=None, external_order_id=..., fees=[FeeLine("platform_fee", fees, ...)] or estimate, recorded_by=<the system user used by payment_sweep>)`, store `tax_amount`, link `sales_order_id`; if cancelled after recording: `needs_attention`, note "cancelled on Etsy after it was recorded", mail. Then advance `orders_checked_until`, set `last_checked_at`, clear or set `last_error`. `RateLimited` ends the pass for that connection; `SignedOut` marks it and ends the pass; any other exception is recorded in `last_error` (safe text) and the loop continues.

- [ ] **Step 1: Write failing tests**: `test_paid_order_recorded_once_across_two_passes` (Review Focus 4); `test_order_for_item_with_pending_store_order_needs_attention` (Review Focus 1: not recorded, mail queued); `test_cancelled_after_recorded_needs_attention`; `test_unknown_listing_ignored`; `test_signed_out_connection_skipped_no_exception` (Review Focus 3); `test_sale_ends_store_listing_sold_and_visible` (store page 200 afterward); `test_rate_limited_ends_pass`.
- [ ] **Step 2: Run, verify failure.**
- [ ] **Step 3: Implement.** Find the user `payment_sweep` records system actions as, and use the same.
- [ ] **Step 4: Run** new tests plus `tests/test_sales_writes.py tests/test_record_sale_api.py`: pass.
- [ ] **Step 5: Commit** "Marketplaces: find Etsy sales".

### Task 10: Console

**Files:**
- Create: `frontend/src/management/pages/Marketplaces.jsx` (+ `.test.jsx`)
- Modify: `frontend/src/management/pages/inventory/OfferDialog.jsx`, `frontend/src/management/pages/Listings.jsx`, the management router and Selling menu, `frontend/src/management/api.js` (or the module holding API calls), the help topics source
- Test: vitest beside each file

**Interfaces:**
- Consumes: Task 3, 7, 8 routes.
- Marketplaces page as spec "Console": per connection shop name, Signed in / Signed out, last check, last error, the four choices (selects from `/choices`; category search box from `/categories`), Enabled switch, Connect, Check now, Needs attention list with Dismiss.
- Offer dialog: platforms as check boxes (store plus enabled connected platforms) when every chosen one is store or connected; a hand-managed platform is a single choice that clears the others. Price column shows the suggested price `target / divisor` (from `GET /api/shop-status` or a new field on the titles response: `market_price_divisor`) and, per chosen platform, what the owner keeps (`platform-rates.js`). Division is written "/" in any text.
- `POST /api/offers` drops `venue_id` (backend schema, route and its tests) once the dialog sends `venue_ids`.
- Listings page: Sync column (ok / pending / failed with reason as title text), Retry (calls `POST /api/marketplaces/{id}/check`), End everywhere, and the set's other platforms named on the row; Record sale hidden for connected platforms.

- [ ] **Step 1: Write failing vitest tests** for each: Marketplaces renders a signed-out connection with Connect; Offer dialog allows store+Etsy together, refuses mixing a hand-managed platform, shows 117.65 for target 100 and divisor 0.85; Listings shows failed sync reason and End everywhere.
- [ ] **Step 2: Run, verify failure.** `cd frontend && npx vitest run src/management`.
- [ ] **Step 3: Implement**, with a help topic for every new field and control.
- [ ] **Step 4: Run** `npx vitest run` and `npm run lint`: pass.
- [ ] **Step 5: Commit** "Console: Marketplaces page and offering on several platforms".

### Task 11: Documentation and the full check

**Files:**
- Modify: `docs/specs/selling-design.md` (Rules table: several platforms for connected ones; outside sales on connected platforms recorded by ccweb; "Not built" drops API pushes for Etsy), `docs/specs/marketplace-listings-design.md` (only where the build differs), `docs/settings.md`, the owner's guide pages for selling if any mention one-platform-only, `docs/deployment-windows.md` and `docs/deployment-linux.md` if new keys need a deploy note.
- Delete: this plan, once merged (CLAUDE.md).

- [ ] **Step 1:** Update the docs to describe the built state.
- [ ] **Step 2:** Run the full check (`scripts\ccweb_check.cmd`): exit 0.
- [ ] **Step 3: Commit** "Docs: selling on connected marketplaces".

### Task 12: Etsy events (webhooks)

The owner asked (2026-12-21) for ccweb to receive Etsy's webhook events, registering every event type on Etsy's Webhook portal. The 5-minute order check stays: events make ccweb react within seconds, the check remains the safety net and the source of truth.

**Endpoint (fixed; the owner registers it on Etsy now):** `POST https://<CCWEB_SITE_DOMAIN>/api/marketplaces/etsy/events` — route path `{api_prefix}/marketplaces/etsy/events`. Owner's site: `https://classobjects.com/api/marketplaces/etsy/events`.

**Etsy's documented behaviour** (https://developers.etsy.com/documentation/essentials/webhooks):
- Events: `order.paid`, `order.canceled`, `order.shipped`, `order.delivered`, `listing.created`, `listing.updated`, `listing.deleted`, `inventory.created`, `inventory.updated`, `inventory.deleted`, `inventory.out_of_stock`; more may come.
- Body: JSON with `event_type`, `resource_url`, `shop_id` (a quoted string in Etsy's examples; accept string or number); listing events add `listing_id`; inventory events add `listing_id` and `product_id`. Order events carry only a pointer: the receipt id is the last path segment of `resource_url` (`.../shops/{shop}/receipts/{receipt_id}`).
- Headers `webhook-id`, `webhook-timestamp` (unix seconds), `webhook-signature`. Signed content = `webhook-id + "." + webhook-timestamp + "." + raw body bytes`. Key = base64-decode of the secret after removing its `whsec_` prefix. Expected = base64(HMAC-SHA256(key, signed content)). The header may hold several space-separated entries, each possibly prefixed `v1,` (Standard Webhooks format): accept the delivery if any entry's signature part matches, compared in constant time. Reject when |now − timestamp| > 300 s.
- Retries on failure: immediately, 5 s, 5 min, 30 min, 2 h, 5 h, 10 h, 10 h. Duplicates and out-of-order delivery must be assumed.

**Files:**
- Create: `backend/app/marketplaces/events.py` (verification + dispatch), `backend/tests/test_etsy_events.py`.
- Modify: `backend/app/config.py` (`ETSY_WEBHOOK_SECRET: str | None = Field(default=None, repr=False)`), `.env.example`, `docs/settings.md`, `backend/app/routers/marketplaces.py` (the route), the access-log filter if needed, `backend/app/marketplaces/order_check.py` (a way to run a pass for one connection soon, see below), `docs/specs/marketplace-listings-design.md` (replace the "Etsy webhooks may replace polling later" paragraph with an *Events* section), `docs/deployment-windows.md` / `docs/deployment-linux.md` (Marketplace settings: the events URL, where the signing secret comes from, `ETSY_WEBHOOK_SECRET` added only after deploy), `docs/system-administration.md` (Connecting a marketplace: registering the events URL and copying the signing secret).

**Behaviour:**
1. The route is public (no ccweb auth) and reads the raw body (cap 64 KiB; larger → 413). If `ETSY_WEBHOOK_SECRET` is unset → 503 "Etsy events are not set up" (Etsy will retry; nothing is processed). Bad, missing or stale signature → 401, nothing processed, a warning logged without the body or headers' values. Malformed JSON after a valid signature → 400.
2. A verified event answers 200 quickly; the work runs after the response (FastAPI BackgroundTasks, own session), never inside the request.
3. Find the connection by provider `etsy` and its stored shop id equal to `shop_id` (string compare). None, disabled, or signed out → 200 and ignore (logged at info).
4. `order.paid`, `order.canceled`: run that connection's order check now (`check_once`, same advisory try-lock). If a pass is already running, it must not be lost: set a per-connection "check again" flag (in-process is fine — production is one process) that the running pass's caller honours by running one more pass when it releases the lock, or equivalent. Order events need no receipt fetch of their own: `check_once` already fetches receipts modified since `orders_checked_until` and is idempotent (Review Focus 4).
5. `listing.deleted` for a listing ccweb made (match `listing_id` to the listing's stored external id on that venue) that is still active in ccweb: end that listing `withdrawn` with history note `ended: deleted on Etsy`, sync_state `ok`; do not touch the item's other listings. Not active, or not ccweb's → ignore.
6. All other event types (`order.shipped`, `order.delivered`, `listing.created`, `listing.updated`, `inventory.*`, unknown types): acknowledge 200 and do nothing beyond an info log naming the type. Rationale for the spec: ccweb is the source of truth for price and quantity, and its own pushes cause `listing.updated`/`inventory.updated` events, so reacting to them would loop; shipping is handled on Etsy.
7. Duplicates are harmless by construction (check is idempotent; ending an ended listing is a no-op). No event body, header value, secret or token is ever logged or stored.

**Tests (`test_etsy_events.py`, Etsy faked, signatures computed in the test with a known `whsec_` secret):** valid signature accepted (single entry, `v1,`-prefixed entry, and several entries with one valid); wrong signature, missing headers and a timestamp 301 s old → 401 and nothing run; secret unset → 503; body over 64 KiB → 413; `order.paid` for the connected shop runs a check that records the sale (end to end with the fake receipt), after the response; `order.paid` while a pass holds the lock leads to one more pass; unknown shop → 200, nothing run; `listing.deleted` for an active ccweb listing ends it withdrawn with the note and leaves the store listing active; `listing.updated` → 200, nothing changed; the same delivery twice → one sale.

**Commit:** "Marketplaces: receive Etsy events" (first paragraph ends `Refs #30`).
