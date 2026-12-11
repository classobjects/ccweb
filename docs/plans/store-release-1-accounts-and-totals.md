# Store release 1: buyer accounts and order totals -- implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A store buyer's account holds a verified email, a phone and a US
shipping address, and every store order carries its subtotal, shipping,
sales tax and total, computed by one function from settings.

**Architecture:** One pure function, `app/order_totals.py`, prices an order
from its lines and ship-to state; checkout, a quote endpoint, console orders
and revisions all call it. Mail is queued in an outbox table in the same
transaction as the change it reports and sent after commit by a sender task
in the API's lifespan. Email verification uses a signed JWT of its own type.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, pydantic-settings,
`smtplib`, PyJWT; React + Vite store and console, Vitest.

**Spec:** `docs/specs/store-payments-messages-offers-design.md`, *Release 1*
(plus *Intent*, *Non-goals*, *Anti-goals*, *Constraints*).

## Global Constraints

- US shipping addresses only; a non-US address is refused with: `"The store ships to US addresses only. Message us about shipping elsewhere."`
- Every new setting: a field in `backend/app/config.py` with a default that charges nothing, and a line in `.env.example`. Secrets only in `.env`.
- Tax is rounded half-up to the cent **once**, on the whole taxable sum, never per line.
- Shipping is taxed in proportion to the taxable share of the items subtotal; a lot is exempt only when every member's kind is exempt.
- `total_amount = subtotal_amount + shipping_amount + tax_amount`, enforced by a check constraint.
- Existing users are marked email-verified by the migration; existing orders get `subtotal_amount = total_amount`, zeros elsewhere.
- Orders entered from the console skip the account checks.
- Mail never fails or rolls back the change it reports.
- Project rules (CLAUDE.md): no heredocs; LF line endings; access keys never D, E or F; every public function has a docstring and annotations; `scripts\ccweb_check.cmd` must pass.

## Review Focus

1. **A cart total that changes before the buyer confirms** (settings edited, address edited in another tab): checkout must refuse with 409 rather than charge an unseen figure -- test in Task 6 (`test_checkout_refuses_a_total_the_buyer_did_not_see`).
2. **A state typed in lowercase or with spaces** (`" ct "`): normalized to `CT` and taxed -- test in Task 5 (`test_the_state_is_normalized`).
3. **A misspelled exempt kind in `SHOP_TAX_EXEMPT_KINDS`**: the API refuses to start, naming it, instead of silently taxing bullion -- test in Task 1 (`test_an_unknown_exempt_kind_stops_startup`).
4. **The mail server down for hours**: the sale still commits; the notice is retried and sent later -- test in Task 3 (`test_a_failed_send_is_retried_later`).
5. **A verification link opened after the account's email changed**: refused, so the old address cannot verify the new one -- test in Task 4 (`test_a_link_for_an_old_address_is_refused`).

---

### Task 1: Shop settings and the totals function

**Files:**
- Modify: `backend/app/config.py` (new fields, validators), `.env.example`
- Create: `backend/app/order_totals.py`, `backend/app/shop_settings_check.py`
- Modify: `backend/app/main.py` (`_lifespan` calls the check)
- Test: `backend/tests/test_order_totals.py`, `backend/tests/test_shop_settings_check.py`

**Interfaces:**
- Produces, in `config.Settings`: `shop_shipping_flat: Decimal = 0`, `shop_shipping_insured: Decimal = 0`, `shop_insured_above: Decimal | None = None`, `shop_tax_state: str | None = None` (validated: two letters, uppercased), `shop_tax_rate: Decimal = 0` (`ge=0, le=1`), `shop_tax_shipping: bool = True`, `shop_tax_exempt_kinds: list[str] = []` (env value comma-separated; parse with `NoDecode` + a `field_validator`), `shop_owner_email: str | None = None`.
- Produces, in `order_totals.py`:
  - `@dataclass(frozen=True) class TotalsLine: amount: Decimal; taxable: bool`
  - `@dataclass(frozen=True) class Totals: subtotal: Decimal; shipping: Decimal; tax: Decimal; total: Decimal`
  - `def compute(lines: Sequence[TotalsLine], ship_to_state: str | None, *, config: Settings = settings) -> Totals`
  - `def line_taxable(db: Session, listing: Listing, *, config: Settings = settings) -> bool` (item listing: its item's kind code not exempt; lot listing: false only when every member's kind is exempt)
- Produces: `shop_settings_check.check_at_startup(provide: Callable[[], Iterator[Session]]) -> None`, raising `RuntimeError` naming any exempt kind code the `item_kind` table lacks.

- [ ] **Step 1: Write the failing tests** in `test_order_totals.py`, with a `Settings` built per test (`flat=5.00, insured=12.00, insured_above=500.00, state="CT", rate=0.0635, tax_shipping=True`):
  - `test_no_lines_costs_nothing`: `compute([], "CT")` == `Totals(0, 0, 0, 0)`.
  - `test_flat_shipping_at_or_below_the_threshold`: one taxable line 500.00, state `NY` → shipping 5.00, tax 0, total 505.00.
  - `test_insured_shipping_above_the_threshold`: line 500.01 → shipping 12.00.
  - `test_in_state_taxes_items_and_shipping`: line 100.00 taxable, `CT` → tax `Decimal("6.67")` (`105.00 × 0.0635 = 6.6675` → 6.67), total 111.67.
  - `test_shipping_taxed_in_proportion`: lines 60.00 taxable + 40.00 exempt, `CT` → taxable sum `60 + 5×0.6 = 63.00`, tax 4.00 (`4.0005`).
  - `test_all_exempt_pays_no_tax`: one exempt line → tax 0.
  - `test_shipping_untaxed_when_the_setting_is_off`: `tax_shipping=False`, line 100.00 → tax 6.35.
  - `test_no_tax_state_means_no_tax` and `test_no_insured_threshold_means_flat_always`.
  - `test_half_up_rounding`: rate 0.05, line 0.10 with zero shipping → tax 0.01 (0.005 rounds up).
  - `test_line_taxable_for_an_item_and_a_lot` (DB): exempt kinds `["bullion"]`; a coin listing → True; a bullion listing → False; a lot of two bullion → False; a lot of bullion + coin → True.
  - In `test_shop_settings_check.py`: `test_an_unknown_exempt_kind_stops_startup` (`["bullon"]` → `RuntimeError` mentioning `bullon`), `test_known_exempt_kinds_start` and `test_comma_separated_env_is_parsed` (`"bullion, coin"` → `["bullion", "coin"]`).
- [ ] **Step 2: Run them** with the scratch `pt.cmd tests/test_order_totals.py tests/test_shop_settings_check.py`. Expected: import errors.
- [ ] **Step 3: Implement** the settings, `order_totals.py` and the check; quantize with `Decimal("0.01")`, `ROUND_HALF_UP`; call the check from `_lifespan` beside `default_kind_check`. Add the eight `SHOP_*` lines to `.env.example`, commented with their meaning and defaults.
- [ ] **Step 4: Run them.** Expected: all pass.
- [ ] **Step 5: Commit** `Shop: shipping and sales tax settings, and the totals function`.

### Task 2: Schema -- verified email, order totals, mail outbox

**Files:**
- Create: `backend/alembic/versions/<rev>_store_accounts_and_totals.py` (revises `c3f7a2d9e5b1`)
- Modify: `backend/app/models/scaffold.py` (`User`), `backend/app/models/sales.py` (`SalesOrder`), new model `OutboundMail` in `backend/app/models/mail.py` (exported from `app.models`)
- Test: `backend/tests/test_migrations.py` (add cases)

**Interfaces:**
- Produces: `User.email_verified_at: datetime | None`; `SalesOrder.subtotal_amount`, `shipping_amount`, `tax_amount` (`Numeric(12,2)`, not null, server default 0); check `ck_sales_order_total_is_sum`.
- Produces: `OutboundMail` (`outbound_mail`): `id`, `to_address` (255), `subject` (255), `body` (Text), `created_at`, `next_attempt_at` (timestamptz, default now), `attempts` (int, default 0), `sent_at` (null), `last_error` (Text, null). Index on `next_attempt_at` where `sent_at is null`.

- [ ] **Step 1: Write the failing tests:** `test_store_accounts_upgrade_marks_existing_users_verified` (a user inserted at `c3f7a2d9e5b1` has `email_verified_at` not null after upgrade), `test_store_accounts_upgrade_fills_subtotals` (an order of total 42.50 reads `42.50, 0, 0, 42.50`), `test_the_total_must_be_the_sum` (an update breaking the sum raises `IntegrityError`), and the downgrade round trip, following the existing cases in `test_migrations.py`.
- [ ] **Step 2: Run** `pt.cmd tests/test_migrations.py`. Expected: the new cases fail.
- [ ] **Step 3: Write the migration and models.** Upgrade: add columns with server defaults, `UPDATE users SET email_verified_at = now()`, `UPDATE sales_order SET subtotal_amount = total_amount`, then the check, then the table.
- [ ] **Step 4: Run** `pt.cmd tests/test_migrations.py`. Expected: pass.
- [ ] **Step 5: Commit** `Schema: verified email, order subtotal/shipping/tax, mail outbox`.

### Task 3: Mail outbox and sender

**Files:**
- Create: `backend/app/mail.py`
- Modify: `backend/app/config.py` (`smtp_host: str | None = None`, `smtp_port: int = 587`, `smtp_username: str | None`, `smtp_password: str | None`, `mail_from: str | None = None`; with `smtp_host` set and `mail_from` unset, the API refuses to start, naming `MAIL_FROM`), `backend/app/main.py`, `.env.example`
- Test: `backend/tests/test_mail.py`

**Interfaces:**
- Produces: `def queue_mail(db: Session, to: str, subject: str, body: str) -> OutboundMail` -- adds, never commits.
- Produces: `def send_due(db: Session, transport: Callable[[EmailMessage], None], *, now: datetime) -> int` -- sends every unsent row whose `next_attempt_at <= now`, oldest first, at most 50; marks `sent_at`; on an exception records `last_error`, `attempts += 1`, `next_attempt_at = now + min(2**attempts minutes, 6 hours)`; commits per row; returns the count sent.
- Produces: `def smtp_transport(config: Settings) -> Callable[[EmailMessage], None]` (STARTTLS, login when a username is set).
- Produces: a lifespan task, started only when `smtp_host` is set, running `send_due` every 30 seconds on its own session; cancelled on shutdown.

- [ ] **Step 1: Write the failing tests:** `test_queued_mail_is_part_of_the_transaction` (queue, roll back → no row), `test_due_mail_is_sent_once` (fake transport records messages; second call sends nothing), `test_a_failed_send_is_retried_later` (transport raises; row unsent with `attempts == 1`, `next_attempt_at == now + 2 min`; a call at `now + 1 min` sends nothing; at `now + 2 min` with a working transport, sent), `test_backoff_is_capped_at_six_hours`, `test_no_smtp_host_starts_no_sender` (lifespan with `smtp_host=None` leaves rows unsent).
- [ ] **Step 2: Run.** Expected: import errors.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `Mail: an outbox sent after commit, with retries`.

### Task 4: Email verification

**Files:**
- Modify: `backend/app/security.py` (`TokenType` gains `"verify_email"`), `backend/app/routers/auth.py`, `backend/app/schemas.py` (`UserOut.email_verified: bool`), `backend/app/throttle.py` (`VERIFICATION_MAILS_BY_USER = Limit(attempts=3, window_seconds=60 * 60)`), `backend/app/mail.py` (`def shop_link(path: str) -> str`: `https://{CCWEB_SITE_DOMAIN}{path}` from `runtime_settings`, or the first `cors_origins` entry when the domain is empty, as in development)
- Test: `backend/tests/test_email_verification.py`

**Interfaces:**
- Produces: `def create_verification_token(user: User) -> str` (sub = user id, `em` = normalized email, 48-hour expiry) and `def verified_user(db: Session, token: str) -> User` (raises `HTTPException(400, "This link has expired or is not valid. Request a new one from your account.")` on a bad, expired, wrong-type token or an `em` that no longer matches).
- Produces: `POST /api/auth/verify-email` `{token}` → `UserOut`, setting `email_verified_at` once; `POST /api/auth/verify-email/resend` (signed in, throttled) → 204, queueing the mail; `register` queues the mail in its transaction.
- Mail: subject `Confirm your email for Class Objects`; body names the link `shop_link("/verify-email?token=...")` and its 48 hours.

- [ ] **Step 1: Write the failing tests:** `test_registering_queues_a_verification_mail`, `test_the_link_verifies_the_account`, `test_verifying_twice_keeps_the_first_time`, `test_an_expired_link_is_refused`, `test_an_access_token_is_not_a_verification_link`, `test_a_link_for_an_old_address_is_refused`, `test_resend_is_throttled` (4th within the hour → 429), `test_me_reports_verified`.
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** plus `tests/test_auth*.py`. Expected: pass.
- [ ] **Step 5: Commit** `Accounts: verify the email by a mailed link`.

### Task 5: The buyer's account

**Files:**
- Create: `backend/app/routers/account.py` (prefix `/api/account`, registered in `main.py`), `backend/app/account_state.py`
- Modify: `backend/app/schemas.py`
- Test: `backend/tests/test_account.py`

**Interfaces:**
- Produces: `class AccountOut(BaseModel)`: `full_name`, `email`, `email_verified: bool`, `phone: str | None`, `shipping_address: ShipToOut | None`, `missing: list[Literal["email_verified", "phone", "shipping_address"]]`.
- Produces: `class ShipToIn(BaseModel)` (`extra="forbid"`): `line1`, `line2`, `city`, `state` (normalized: stripped, uppercased; one of the 50 states + `DC`), `postal_code` (`^\d{5}(-\d{4})?$`), `country: str = "US"` (anything else → 422 with the Global Constraints message). `ShipToOut` the same fields, read back.
- Produces: `GET /api/account`, `PATCH /api/account` (`full_name`, `phone` -- 7 to 20 characters of digits, spaces, `+-().`), `PUT /api/account/shipping-address` (writes through the same supersede-the-default logic as `routers.customers.add_address`, moved into `account_state.add_shipping_address(db, customer, body) -> Address` and called from both).
- Produces: `def missing_for_purchase(db: Session, user: User) -> list[str]` and `def default_ship_to(db: Session, customer: Customer) -> Address | None`.

- [ ] **Step 1: Write the failing tests:** `test_a_new_account_is_missing_everything` (after register: missing == `["email_verified", "phone", "shipping_address"]`), `test_completing_the_account` (verify, PATCH phone, PUT address → missing == []), `test_the_state_is_normalized` (`" ct "` → `CT`), `test_an_unknown_state_is_refused`, `test_a_non_us_address_is_refused` (message exact), `test_a_bad_zip_is_refused`, `test_a_new_address_supersedes_the_old` (old row gets `valid_to`, not deleted), `test_a_manager_has_no_store_account` (403).
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement**; move the address logic out of `routers/customers.py` without changing its behavior (its tests must still pass).
- [ ] **Step 4: Run** plus `tests/test_customers*.py`. Expected: pass.
- [ ] **Step 5: Commit** `Accounts: phone and US shipping address, and what a purchase still needs`.

### Task 6: Orders carry their totals

**Files:**
- Modify: `backend/app/order_writes.py` (`place_order`, `revise_order`), `backend/app/routers/orders.py` (`create_order`, new `quote`), `backend/app/routers/customers.py` (`place_order_for_customer`), `backend/app/routers/offers.py:876-878`, `backend/app/schemas.py` (`OrderCreate.expected_total: Money | None`, `OrderOut` gains `subtotal_amount`, `shipping_amount`, `tax_amount`, `shipping_address: ShipToOut | None`; new `QuoteOut`)
- Modify: `backend/tests/conftest.py` (`customer_user` becomes complete: verified, phone, a shipping address in `NY` so existing tests see no tax)
- Test: `backend/tests/test_order_totals_api.py`

**Interfaces:**
- Consumes: Task 1 `compute`, `line_taxable`; Task 5 `missing_for_purchase`, `default_ship_to`.
- Produces: `place_order(..., ship_to: Address | None = None)`: a shop order (venue None) prices `Totals` from its lines and `ship_to.region`, sets the three amounts, `total_amount` and `shipping_address_id` in the INSERT (see the version-bump comment there); an outside-platform order keeps shipping and tax 0.
- Produces: `revise_order` recomputes shipping and tax when the order has a `shipping_address_id`; otherwise keeps them and sets `total = subtotal + shipping + tax`. A changed total is recorded as today.
- Produces: `POST /api/orders/quote` (`OrderCreate` body, signed-in customer) → `QuoteOut {subtotal, shipping, tax, total, missing}`.
- `create_order`, for a customer: 409 `{"detail": "Complete your account first", "missing": [...]}` when anything is missing; 409 `"The total has changed to {total}; review your cart"` when `expected_total` is sent and differs.
- `place_order_for_customer` passes the customer's `default_ship_to`, or None (no shipping or tax).
- `offers.py`: `net_amount = order.subtotal_amount + order.shipping_amount - fee_total`; tax is never revenue.

- [ ] **Step 1: Write the failing tests:** `test_checkout_stores_the_four_figures` (CT buyer, flat 5, rate 0.0635, 100.00 item → 100.00 / 5.00 / 6.67 / 111.67, and `shipping_address` set), `test_checkout_refuses_an_incomplete_account` (missing listed), `test_checkout_refuses_a_total_the_buyer_did_not_see`, `test_the_quote_matches_checkout`, `test_an_outside_sale_has_no_shipping_or_tax`, `test_a_console_order_without_an_address_has_none`, `test_a_revision_recomputes_shipping_and_tax`, `test_an_old_order_revised_keeps_zero_shipping`, `test_the_item_net_excludes_tax` (offers panel).
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new file plus `tests/test_orders.py tests/test_order_admin.py tests/test_order_writes.py tests/test_catalog.py`. Expected: pass.
- [ ] **Step 5: Commit** `Orders: subtotal, shipping and sales tax at checkout`.

### Task 7: Store screens

**Files:**
- Create: `frontend/src/store/pages/Account.jsx`, `frontend/src/store/pages/VerifyEmail.jsx` (+ tests)
- Modify: `frontend/src/store/StoreApp.jsx` (routes `/account` behind sign-in, `/verify-email` open; an Account link in the header), `frontend/src/store/pages/Cart.jsx`, `frontend/src/store/pages/Orders.jsx`, `frontend/src/store/pages/Register.jsx` (after registering: "Check your email to confirm your address"), the store's api module (`getAccount`, `updateAccount`, `setShippingAddress`, `verifyEmail`, `resendVerification`, `quoteOrder`)
- Test: `Account.test.jsx`, `VerifyEmail.test.jsx`, `Cart.test.jsx`, `Orders.test.jsx`

- [ ] **Step 1: Write the failing tests:**
  - Account: shows what is missing; saves phone; saves an address with a State select of the 50 states + DC; shows the server's refusal text; Resend confirmation calls the API once and says `Sent`.
  - VerifyEmail: reads `token` from the query, posts it once, shows `Your email is confirmed.` or the server's message.
  - Cart: shows Subtotal, Shipping, Sales tax, Total from `quoteOrder`; with `missing` non-empty, Checkout is replaced by `Complete your account to check out` linking `/account`; checkout sends `expected_total`; a 409 total change shows its message and re-quotes.
  - Orders: each order shows the four figures.
- [ ] **Step 2: Run** with the scratch `vt.cmd` on those files. Expected: fail.
- [ ] **Step 3: Implement**, following the store's existing page and form patterns; no table widens the page.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `Store: account, email confirmation, and order totals`.

### Task 8: Console screens

**Files:**
- Modify: the console order detail and editor under `frontend/src/management/pages/orders/` (show Subtotal, Shipping, Sales tax, Total, and the ship-to address), `frontend/src/management/fieldHelp.js`, `docs/ui-guide.md`
- Test: the matching `*.test.jsx`, and `helpCoverage.test.jsx` if a field is added

- [ ] **Step 1: Write the failing tests:** an order detail shows the four figures and the address; an order with no address reads `No shipping address: no shipping or tax charged`.
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `Console: order subtotal, shipping and tax`.

### Task 9: Documentation and the gate

**Files:**
- Modify: `docs/database-design.md` (`users.email_verified_at`, the order amounts and their check, `outbound_mail`), `docs/specs/selling-design.md` (store orders carry shipping and tax), `docs/system-administration.md` (the `SHOP_*` and `SMTP_*` settings, the outbox and how to read it, that mail is unsent without `SMTP_HOST`), `docs/specs/store-payments-messages-offers-design.md` (reports: the selling report's gross stays the items' prices, per share; the item net is subtotal plus shipping less fees; tax is never revenue)
- Delete: nothing yet; this plan is deleted after release 1 merges.

- [ ] **Step 1: Write the docs.**
- [ ] **Step 2: Run** `scripts\ccweb_check.cmd`. Expected: `All checks passed.`
- [ ] **Step 3: Commit** `Docs: store accounts, order totals and mail`.
