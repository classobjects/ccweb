# Store release 2: PayPal payments -- implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A store buyer pays at checkout by PayPal, Venmo or card; a
successful capture makes the order `paid`; buyers keep saved payment
methods in their account; the owner refunds from the console and sees
payments, refunds and disputes made on PayPal's side on the order.

**Architecture:** One module, `app/paypal.py`, speaks PayPal's REST API
through `httpx` (no new dependency) and is faked in tests with
`httpx.MockTransport`. Checkout places the store order (`pending`, stock
taken) and creates the PayPal order in one transaction; the buyer approves
in PayPal's JavaScript SDK; the server captures and marks the order paid.
A lifespan sweeper cancels abandoned checkouts. Webhooks are verified by
PayPal's own signature check, stored once per event id, and reconcile
captures, refunds and disputes. All status moves, by hand or by PayPal, go
through one extracted function so the stock rules live in one place.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, `httpx`,
pydantic-settings; React + Vite store and console, Vitest; PayPal JS SDK
(loaded from PayPal, never bundled).

**Spec:** `docs/specs/store-payments-messages-offers-design.md`, *Release 2*
(plus *Intent*, *Anti-goals*, *Constraints*, *Left to the builder*).

## Global Constraints

- **No card number, CVV or bank detail ever reaches ccwebdb.** Card entry is PayPal's hosted card fields; the server stores only PayPal ids, a kind (`paypal`, `venmo`, `card`) and a display hint (`"Visa ending 4242"`, a PayPal email, a Venmo username).
- **No silent money state.** Every capture, denied capture, refund and dispute is a row on its order and a line in the order's history; the console shows them.
- **Venmo is optional everywhere.** Where PayPal does not offer it, its button is absent and nothing else changes.
- An order holding a PayPal capture becomes `paid` and `refunded` only from PayPal: by capture, the console's Refund, or a webhook. Its status dropdown does not offer them. Every other order sets them by hand, as today.
- Orders entered from the console (`routers.customers`) never go through PayPal.
- Settings: `PAYPAL_ENV` (`sandbox` | `live`, default `sandbox`), `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, `PAYPAL_WEBHOOK_ID`, `SHOP_PAYMENT_TIMEOUT` (minutes, default 30). Unset client id = payments off: the shop behaves exactly as release 1. The secret only in `.env`, `repr=False`.
- Every PayPal call that moves money or creates state sends a `PayPal-Request-Id` derived from our own row ids, so a retried request is never a second charge or refund.
- No external HTTP call is made while holding listing row locks for longer than the one create-order call in checkout (timeout 10 s).
- Mail never fails or rolls back the change it reports (`mail.queue_mail`, as release 1).
- Project rules (CLAUDE.md): no heredocs; LF endings; every public function has a docstring and annotations; `scripts\ccweb_check.cmd` must pass. No agent runs alembic, psql or any write against `ccwebdb`; tests use the 5433 test cluster only.

## Review Focus

1. **The buyer approves in PayPal but the capture request is lost** (tab closed, network drop): the sweeper must ask PayPal before canceling, and mark the order paid instead when PayPal holds a completed capture -- test in Task 6 (`test_the_sweep_marks_paid_what_paypal_captured`).
2. **The same webhook delivered twice, or a webhook for a refund the console just made**: recorded once; no second refund row, no second stock return -- tests in Task 8 (`test_a_repeated_event_is_handled_once`, `test_the_webhook_for_our_own_refund_adds_nothing`).
3. **A forged webhook** (bad signature, or `PAYPAL_WEBHOOK_ID` unset): refused before its body is read for anything, nothing stored -- test in Task 8 (`test_an_unverified_event_changes_nothing`).
4. **A card declined at capture** (`INSTRUMENT_DECLINED`): the order stays `pending` with its stock, the buyer is told to choose another method, and the SDK restarts -- test in Task 5 (`test_a_declined_capture_leaves_the_order_pending`).
5. **Canceling a paid PayPal order from the status dropdown**: refused with "Refund it instead", since a cancel would leave the buyer's money taken -- test in Task 4 (`test_a_captured_order_cannot_be_canceled_by_hand`).

---

### Task 1: PayPal settings, the shop's public payment config, CSP

**Files:**
- Modify: `backend/app/config.py`, `.env.example`, `backend/app/shop_settings_check.py`, `backend/app/schemas.py` (`ShopStatus`), `backend/app/routers/catalog.py` (`shop_status`)
- Modify: `deploy/Caddyfile` and the copy in `docs/deployment-windows.md` (both shop CSP lines; not the `@ocr` one)
- Test: `backend/tests/test_shop_settings_check.py`, `backend/tests/test_catalog.py` (or the file holding `/api/shop` tests)

**Interfaces:**
- Produces, in `Settings`: `paypal_env: Literal["sandbox", "live"] = "sandbox"`, `paypal_client_id: str | None = None`, `paypal_client_secret: str | None = Field(default=None, repr=False)`, `paypal_webhook_id: str | None = None`, `shop_payment_timeout: int = Field(default=30, ge=5, le=1440)`, and the property `payments_on -> bool` (client id set).
- Produces: `ShopStatus` gains `paypal_client_id: str | None` and `paypal_env: str`; `/api/shop` returns them (the client id is public by PayPal's design; the secret never).

- [ ] **Step 1: Failing tests:** `test_a_client_id_without_a_secret_stops_startup` (and the reverse), `test_payments_off_by_default` (`payments_on` False), `test_shop_status_names_the_client_id_not_the_secret` (response JSON has the id, and no key or value equal to the secret), `test_a_missing_webhook_id_is_logged_not_fatal` (caplog warning naming `PAYPAL_WEBHOOK_ID`).
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement.** The settings check refuses id-without-secret and secret-without-id with `RuntimeError`. CSP, both shop lines: add `https://*.paypal.com` to `script-src`, `connect-src` and a new `frame-src https://*.paypal.com https://*.venmo.com`; `https://*.paypal.com https://*.paypalobjects.com` to `img-src`. `.env.example`: the five lines, commented (sandbox first; where the ids come from: developer.paypal.com → Apps & Credentials; webhook id from the app's Webhooks page).
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Payments: PayPal settings, public client id, CSP for PayPal`.

### Task 2: `app/paypal.py`, the REST client

**Files:**
- Create: `backend/app/paypal.py`
- Test: `backend/tests/test_paypal.py`, `backend/tests/test_paypal_sandbox.py` (opt-in)

**Interfaces:**
- `class PayPalError(Exception)`: `status: int`, `issue: str | None` (first `details[].issue`, e.g. `INSTRUMENT_DECLINED`), `debug_id: str | None`; message never contains the secret or an access token.
- `class PayPalClient` built from `Settings` and an optional `httpx.Client` (tests pass one over `MockTransport`); base URL `https://api-m.sandbox.paypal.com` or `https://api-m.paypal.com` by `paypal_env`; timeout 10 s; caches the OAuth token (`POST /v1/oauth2/token`, client credentials) until 60 s before it expires; on a 401 refreshes once and retries.
- `def client() -> PayPalClient` (module-level, built lazily from `settings`; tests override).
- Methods, each returning the parsed JSON `dict[str, Any]` unless stated:
  - `create_order(*, request_id: str, total: Totals, reference: str, vault: VaultRequest | None) -> dict` → `POST /v2/checkout/orders`, `intent: CAPTURE`, one purchase unit with `reference_id`, `amount` USD with `breakdown` (`item_total`, `shipping`, `tax_total`). `VaultRequest(kind: Literal["paypal","venmo","card"], paypal_customer_id: str | None)` adds `payment_source.<kind>.attributes.vault.store_in_vault = "ON_SUCCESS"` (and `customer.id` when known).
  - `get_order(order_id: str) -> dict`; `capture_order(order_id: str, *, request_id: str) -> dict`.
  - `create_setup_token(*, kind: Literal["paypal","venmo","card"], paypal_customer_id: str | None, request_id: str) -> dict` → `POST /v3/vault/setup-tokens`; `create_payment_token(setup_token_id: str, *, request_id: str) -> dict` → `POST /v3/vault/payment-tokens`; `delete_payment_token(token_id: str) -> None` (404 counts as done).
  - `refund_capture(capture_id: str, *, amount: Decimal | None, request_id: str) -> dict` → `POST /v2/payments/captures/{id}/refund` (no body for a full refund).
  - `verify_webhook(headers: Mapping[str, str], raw_body: bytes) -> bool` → `POST /v1/notifications/verify-webhook-signature` with the five `PAYPAL-*` transmission headers, `webhook_id`, and `webhook_event` spliced in **as the raw bytes received** (build the request body as a string around `raw_body`; re-serializing the parsed JSON can change it and fail the check). True only for `verification_status == "SUCCESS"`. False, not an exception, when `paypal_webhook_id` is unset.
- `def display_hint(payment_source: Mapping[str, Any]) -> tuple[str, str]` → `(kind, hint)`: card → `("card", f"{brand.title()} ending {last_digits}")`; paypal → `("paypal", email_address)`; venmo → `("venmo", user_name or email_address)`.

- [ ] **Step 1: Failing tests** (MockTransport, a recorder of requests): `test_token_is_fetched_once_and_reused`, `test_a_401_refreshes_the_token_once`, `test_create_order_sends_the_breakdown` (asserts `item_total` 100.00, `shipping` 5.00, `tax_total` 6.67, `value` 111.67, currency `USD`, the `PayPal-Request-Id` header), `test_save_during_purchase_asks_to_vault_on_success`, `test_error_carries_the_issue` (422 body with `INSTRUMENT_DECLINED`), `test_errors_never_contain_the_secret`, `test_verify_sends_the_body_unchanged` (a raw body with `1.10` and key order preserved appears byte-for-byte in the request), `test_verify_is_false_without_a_webhook_id`, `test_display_hints` (three sources).
- [ ] **Step 2: Run them**; import errors.
- [ ] **Step 3: Implement.** Amounts as strings with two decimals (`f"{d:.2f}"`), never floats.
- [ ] **Step 4: Opt-in sandbox test**, `pytest.mark.skipif(not os.environ.get("PAYPAL_SANDBOX_TEST"))`: token, create an order, get it, refuse a capture of an unapproved order (`ORDER_NOT_APPROVED`). Never runs in the gate.
- [ ] **Step 5: Run the unit tests**; pass. **Commit** `Payments: PayPal REST client`.

### Task 3: Schema -- payments, refunds, disputes, saved methods, webhook events

**Files:**
- Create: `backend/alembic/versions/<rev>_paypal_payments.py` (revises `d9a4e6b1c8f3`)
- Modify: `backend/app/models/sales.py` (new models; `SalesOrderChangeKind` gains `payment`, `refund`, `dispute`, `attention`), `backend/app/models/__init__.py`
- Test: `backend/tests/test_migrations.py` conventions (upgrade/downgrade round trip), `backend/tests/test_payment_models.py`

**Interfaces (tables; all `id` serial PK, timestamps `timestamptz`):**
- `payment`: `sales_order_id` FK (RESTRICT), `paypal_order_id` unique not null, `capture_id` unique null, `method` enum `payment_method_kind` (`paypal`,`venmo`,`card`) null until captured, `amount` numeric(12,2) not null, `status` enum `payment_status` (`created`,`captured`,`denied`,`voided`), `created_at`, `captured_at` null, `save_method` bool default false. Check: `capture_id` not null ⇔ status `captured`.
- `payment_refund`: `payment_id` FK, `paypal_refund_id` unique not null, `amount` numeric(12,2) > 0, `source` enum (`console`,`paypal`), `refunded_at`, `refunded_by_id` FK users null.
- `payment_dispute`: `payment_id` FK, `paypal_dispute_id` unique, `reason` text, `status` text, `opened_at`, `resolved_at` null.
- `saved_payment_method`: `customer_id` FK (CASCADE), `paypal_token_id` unique, `kind` `payment_method_kind`, `display_hint` varchar(255), `is_default` bool, `created_at`; partial unique index: one default per customer.
- `paypal_webhook_event`: `event_id` unique, `event_type`, `resource_id` null, `received_at`.
- `customer.paypal_customer_id` varchar(64) unique null; `sales_order.attention` text null (why the owner must look; cleared by hand in Task 10).
- Model properties: `Payment.refunded_total -> Decimal`, `Payment.refundable -> Decimal` (captured amount less refunds, never below 0).

- [ ] **Step 1: Failing tests:** round trip; `test_one_default_method_per_customer` (IntegrityError on a second default); `test_a_capture_id_needs_captured_status`; `test_refundable_is_amount_less_refunds`.
- [ ] **Step 2: Run**; fail. **Step 3: Implement** (enum values added with `ALTER TYPE ... ADD VALUE`, which the migration runs outside a transaction block -- `op.get_context().autocommit_block()`). **Step 4: Run**; pass. **Step 5: Commit** `Payments: schema for payments, refunds, disputes, saved methods`.

### Task 4: One function for every status move

**Files:**
- Modify: `backend/app/order_writes.py`, `backend/app/routers/orders.py` (`update_order_status` becomes a thin caller)
- Test: `backend/tests/test_order_admin.py` (existing tests stay green, unchanged), `backend/tests/test_order_status_moves.py`

**Interfaces:**
- `order_writes.change_status(db: Session, order_id: int, new_status: str, by: User | None, *, version: int | None = None, from_paypal: bool = False, keep_stock: bool = False) -> SalesOrder` -- everything `update_order_status` does today (lock and re-read with items, version check when `version` is given, `returns_stock`, `_no_stock_to_return`, the canceled/refunded guards, `committing`, `record_status_change`, `return_stock`), moved verbatim; raises the same `HTTPException`s. Does not commit beyond what `committing` does today. `keep_stock=True` makes a stock-returning move return none (a refund made on PayPal's site, Task 8).
- New rules inside it: when the order has a `payment` with status `captured` and `from_paypal` is False: `paid` and `refunded` are refused, 422 `"Paid through PayPal: use Refund"`; `canceled` is refused, 409 `"Paid through PayPal: refund it instead"` unless the payment's `refundable` is 0.
- `_change(..., by: User | None, ...)`: `changed_by_id` None means PayPal or the system.
- `order_writes.has_capture(db, order_id) -> bool` for the console's dropdown (Task 10 reads it through `OrderOut.paid_by_paypal: bool`).

- [ ] **Step 1: Failing tests** in the new file: `test_a_captured_order_cannot_be_canceled_by_hand`, `test_paid_and_refunded_are_paypals_for_a_captured_order`, `test_an_order_without_a_capture_sets_paid_by_hand`, `test_a_system_move_records_no_user`.
- [ ] **Step 2: Run**; fail. **Step 3: Extract and add the rules**; keep every comment that explains a rule beside the rule it explains. Add `paid_by_paypal` to `OrderOut`. **Step 4:** run the new file and `test_order_admin.py`, `test_orders.py`, `test_order_revision_race.py`; all pass. **Step 5: Commit** `Orders: one status-change function; PayPal-paid orders move only by PayPal`.

### Task 5: Checkout pays through PayPal

**Files:**
- Create: `backend/app/store_checkout.py`, `backend/app/routers/payments.py` (prefix `/payments`, registered in `main.py`)
- Modify: `backend/app/routers/orders.py` (`create_order` uses the helper; refuses buyers when payments are on)
- Test: `backend/tests/test_checkout_payments.py`

**Interfaces:**
- `store_checkout.place_checkout_order(db, user, items: Sequence[OrderLineIn], expected_total: Decimal | None) -> SalesOrder` -- the body of today's `create_order` up to, not including, `db.commit()` (account checks returning the same 409 with `missing`, `refuse_too_many_pending`, `place_order` with `us_ship_to`, the expected-total refusal). Raises `CheckoutIncomplete(missing: list[str])` for the account case; the routes turn it into today's JSON 409.
- `POST /api/payments/checkout` body `CheckoutPayIn {items, expected_total, save_method: bool = False, method: Literal["paypal","venmo","card"] = "paypal"}` → `{order_id, paypal_order_id}`. 503 `"Payments are not set up"` when `payments_on` is False. Places the order, flushes, inserts `payment` (`created`, amount = order total), calls `create_order(request_id=f"order-{payment.id}", reference=f"ccweb-{order.id}", vault=VaultRequest(method, customer.paypal_customer_id) if save_method else None)`, stores `paypal_order_id`, commits. A `PayPalError` rolls everything back: 502 `"PayPal could not start the payment; nothing was charged"`.
- `POST /api/payments/checkout/{order_id}/capture` → `OrderOut`. Buyer must own the order. Locks the order; if already `captured`, returns it (idempotent). Calls `capture_order(request_id=f"capture-{payment.id}")`. `COMPLETED` → payment `captured` (capture id, method and display hint from `payment_source`, `captured_at`), `change_status(..., "paid", by=user, from_paypal=True)`, a `payment` history row, a vaulted token in the response (`payment_source.<kind>.attributes.vault.id` with status `VAULTED`) saved as a `saved_payment_method` (default if the customer has none) and `customer.paypal_customer_id` set from `...vault.customer.id`; mail: receipt to the buyer (order number, four figures, method hint), notice to `SHOP_OWNER_EMAIL` when set. `PayPalError` with issue `INSTRUMENT_DECLINED` → 422 `{"detail": "That payment method was declined. Choose another.", "issue": "INSTRUMENT_DECLINED"}`, order stays `pending`. Capture status `DECLINED` / `FAILED` → payment `denied`, 422, order stays pending.
- `POST /api/payments/checkout/{order_id}/abandon` → 204. The buyer's own `pending` order with an uncaptured payment is canceled now (`change_status(..., "canceled", by=user, from_paypal=True)`, stock back) and the payment `voided`. Anything else: 204, no change.
- `POST /api/orders` by a non-manager when `payments_on`: 409 `"Pay at checkout with PayPal"`. Managers and payments-off unchanged.

- [ ] **Step 1: Failing tests** (PayPal faked by overriding `paypal.client`): `test_checkout_creates_the_order_and_the_paypal_order`, `test_a_paypal_failure_writes_nothing` (no order, stock unchanged), `test_capture_marks_paid_and_mails_both_sides`, `test_capture_twice_is_harmless`, `test_a_declined_capture_leaves_the_order_pending`, `test_save_during_purchase_keeps_the_token` (hint `Visa ending 4242`, default, customer id stored), `test_abandon_returns_the_stock`, `test_another_buyers_order_is_404`, `test_buyers_cannot_skip_payment` (POST /api/orders 409), `test_payments_off_keeps_release_one_checkout`, `test_checkout_refuses_a_total_the_buyer_did_not_see` (still 409 through the new route).
- [ ] **Step 2: Run**; fail. **Step 3: Implement.** **Step 4: Run** these and `test_orders.py`; pass. **Step 5: Commit** `Payments: checkout creates and captures a PayPal order`.

### Task 6: The abandoned-checkout sweep

**Files:**
- Create: `backend/app/payment_sweep.py`
- Modify: `backend/app/main.py` (`_lifespan` starts it when `payments_on`, cancels it on shutdown like the mail sender)
- Test: `backend/tests/test_payment_sweep.py`

**Interfaces:**
- `sweep_once(db: Session, *, now: datetime, paypal: PayPalClient) -> SweepResult(canceled: int, marked_paid: int)` -- every `payment` with status `created` whose order is `pending` and `created_at` older than `shop_payment_timeout` minutes: `get_order`; status `COMPLETED` with a completed capture → record the capture and mark paid exactly as Task 5's capture does (share the function: `store_checkout.record_capture(db, order, payment, paypal_order: dict, by: User | None) -> None`); `APPROVED` → capture it now; anything else, or 404 → `voided` and `change_status(..., "canceled", by=None, from_paypal=True)`. One order's failure is logged and skipped, never stops the sweep.
- `async def run_sweeper(provide) -> None`: every 60 s.

- [ ] **Step 1: Failing tests:** `test_an_abandoned_checkout_is_canceled_after_the_timeout`, `test_a_young_checkout_is_left_alone` (29 minutes), `test_the_sweep_marks_paid_what_paypal_captured`, `test_an_approved_order_is_captured_by_the_sweep`, `test_one_failure_does_not_stop_the_sweep`.
- [ ] **Step 2–4:** run (fail), implement, run (pass). **Step 5: Commit** `Payments: cancel abandoned checkouts, reconciling with PayPal first`.

### Task 7: Saved payment methods

**Files:**
- Modify: `backend/app/routers/account.py`, `backend/app/schemas.py`
- Test: `backend/tests/test_saved_methods.py`

**Interfaces (all the signed-in buyer's own; 409 with `missing` while `missing_for_purchase` is non-empty, as checkout; 503 when payments are off):**
- `GET /api/account/payment-methods` → `list[SavedMethodOut {id, kind, display_hint, is_default}]`.
- `POST /api/account/payment-methods/setup-token {kind}` → `{setup_token_id}` (`request_id=f"setup-{customer.id}-{uuid4().hex}"`).
- `POST /api/account/payment-methods {setup_token_id}` → `SavedMethodOut`; creates the payment token, stores kind and hint via `display_hint`, sets `paypal_customer_id` if unset, default if first. A token id already stored returns the existing row.
- `PATCH /api/account/payment-methods/{id} {is_default: true}` → the list; `DELETE /api/account/payment-methods/{id}` → 204, deleting at PayPal first (a PayPal 404 still deletes ours; another PayPal error keeps ours and is 502). Deleting the default makes the newest remaining one default.

- [ ] **Step 1: Failing tests:** `test_add_a_card_without_a_purchase`, `test_first_method_is_default_and_default_moves`, `test_remove_deletes_at_paypal_too`, `test_a_paypal_error_on_remove_keeps_ours`, `test_another_buyers_method_is_404`, `test_an_incomplete_account_cannot_save_a_method`, `test_nothing_but_ids_and_hint_is_stored` (the row's columns are exactly the interface's).
- [ ] **Step 2–4.** **Step 5: Commit** `Payments: buyers save, list and remove payment methods`.

### Task 8: Refunds and webhooks

**Files:**
- Create: `backend/app/paypal_events.py`
- Modify: `backend/app/routers/payments.py` (webhook), `backend/app/routers/orders.py` (refund)
- Test: `backend/tests/test_refunds.py`, `backend/tests/test_paypal_webhooks.py`

**Interfaces:**
- `POST /api/orders/{order_id}/refund` (admin) body `RefundIn {amount: Money | None, version: int}` → `OrderOut`. 409 without a captured payment; 422 when `amount` > `refundable` or ≤ 0. Calls `refund_capture(request_id=f"refund-{payment.id}-{n}")` where `n` = refunds so far + 1; records `payment_refund` (`console`, by admin) and a `refund` history row (`to_value` the amount). When `refundable` reaches 0: `change_status(..., "refunded", by=admin, version=None, from_paypal=True)` -- which returns the stock of an unshipped order by the existing rules. Mail to the buyer.
- `POST /api/paypal/webhook` (no auth; a second router, prefix `/paypal`, in `routers/payments.py`). Reads the raw body; `verify_webhook` false → 400, nothing stored, nothing parsed beyond what verification sends. Verified: an `event_id` already stored → 200, nothing else; otherwise store the event and dispatch in the same transaction, `paypal_events.handle(db, event: dict) -> None`:
  - `PAYMENT.CAPTURE.COMPLETED`: the payment by `supplementary_data.related_ids.order_id`; not yet captured → `record_capture` (Task 6).
  - `PAYMENT.CAPTURE.DENIED`: payment `denied`; order `attention = "PayPal denied the payment"`; mail owner.
  - `PAYMENT.CAPTURE.REFUNDED`: the refund id already stored → nothing. Otherwise record it (`source paypal`, by None), `refund` history row; if `refundable` reaches 0 set status `refunded` **without returning stock** (`change_status(..., from_paypal=True, keep_stock=True)`); `attention = "Refunded on PayPal: decide about the stock"`; mail owner.
  - `CUSTOMER.DISPUTE.CREATED` / `.UPDATED` / `.RESOLVED`: upsert `payment_dispute` by dispute id (the payment by `disputed_transactions[].seller_transaction_id` = capture id); open → `attention = "Dispute opened on PayPal"` and mail owner; resolved → `resolved_at`, attention left for the owner to clear.
  - Other types: stored, ignored. An event naming an unknown payment: stored, logged, 200.
- Throttle the webhook per IP with `app.throttle` at the sign-in rate, so a flood cannot make us call PayPal's verify endlessly.

- [ ] **Step 1: Failing tests:** refunds -- `test_a_partial_refund_keeps_the_status`, `test_a_full_refund_marks_refunded_and_returns_unshipped_stock`, `test_a_refund_above_what_is_left_is_refused`, `test_a_refund_after_shipping_returns_no_stock`, `test_refund_request_ids_differ_per_refund`. Webhooks -- `test_an_unverified_event_changes_nothing`, `test_no_webhook_id_refuses_every_event`, `test_a_repeated_event_is_handled_once`, `test_the_webhook_for_our_own_refund_adds_nothing`, `test_a_refund_on_paypal_flags_the_order_and_keeps_stock`, `test_a_dispute_flags_the_order_and_mails_the_owner`, `test_a_missed_capture_is_recorded_by_webhook`, `test_an_unknown_event_type_is_stored_and_ignored`.
- [ ] **Step 2–4.** **Step 5: Commit** `Payments: console refunds and verified PayPal webhooks`.

### Task 9: Store screens -- pay at checkout, saved methods

**Files:**
- Create: `frontend/src/store/paypal.js` (+ test)
- Modify: `frontend/src/shared/api.js` (wire calls), `frontend/src/store/pages/Cart.jsx`, `frontend/src/store/pages/Account.jsx`, `frontend/src/store/pages/Orders.jsx` (+ their tests)

**Interfaces:**
- `loadPayPal({clientId, purpose: "checkout" | "vault"}) -> Promise<window.paypal>`: injects PayPal's `/sdk/js` script once per parameter set (removes the old script and `window.paypal` when the set differs); `checkout` = `components=buttons,card-fields&enable-funding=venmo&currency=USD&intent=capture`; `vault` = the parameters PayPal's save-without-purchase guide gives for the JS SDK (confirm against the current guide; Venmo appears only if PayPal offers it there). Rejects with a readable error when the script fails to load (blocked, offline).
- api.js: `getShop` already returns the client id; add `startCheckout`, `captureCheckout`, `abandonCheckout`, `listPaymentMethods`, `createSetupToken`, `savePaymentMethod`, `setDefaultPaymentMethod`, `removePaymentMethod`, each with a wire-contract test, as release 1's.
- Cart: payments on → the quote's four figures, a **Save this payment method** checkbox, then PayPal's buttons and card fields (`createOrder` → `startCheckout` → `paypal_order_id`; `onApprove` → `captureCheckout`, on success clear the cart and go to Orders with "Paid. Thank you."; a 422 with `INSTRUMENT_DECLINED` → `actions.restart()` and the message; `onCancel`/`onError` → `abandonCheckout`). Payments off → release 1's Place order, unchanged. Missing account details → today's link to Account, no buttons.
- Account: a **Payment methods** section listing hints with Default / Make default / Remove (Remove asks to confirm), and **Add a payment method** showing PayPal's button and card fields in vault mode. Hidden while payments are off.
- Orders: a paid order shows "Paid by {hint}".

- [ ] **Step 1: Failing tests** with `window.paypal` faked: loader injects once and reloads on a different set; Cart calls start → capture → clears cart; declined restarts and shows the message; cancel abandons; payments off shows Place order; Account lists, adds, sets default, removes after confirm.
- [ ] **Step 2–4:** run (`npx vitest run src/store src/shared`), implement, run. Follow `docs/ui-guide.md` and the no-horizontal-scroll rule. **Step 5: Commit** `Store: pay with PayPal, Venmo or card; saved payment methods`.

### Task 10: Console -- payments on the order, Refund, attention

**Files:**
- Modify: `backend/app/schemas.py` + `routers/orders.py` (`OrderOut` gains `payments: list[PaymentOut]` with refunds and disputes, `attention: str | None`, `paid_by_paypal`; `PATCH /api/orders/{id}/attention {version}` clears it, admin, an `attention` history row from the old text to none)
- Modify: the console order view and History modal (`OrderFigures.jsx` and its siblings), the orders list, `frontend/src/shared/api.js`
- Test: backend `test_order_attention.py`; frontend tests beside the changed components

**Interfaces:**
- `PaymentOut {method, display_hint, amount, status, captured_at, refunds: [{amount, source, refunded_at}], disputes: [{reason, status, opened_at, resolved_at}], refundable}`.
- Order view: a **Payment** block (method, amount, refunds, disputes); a **Refund** button (admin; full by default, or an amount; confirm dialog stating the amount and that it goes back to the buyer through PayPal); an attention banner with **Mark handled**. Status dropdown omits `paid` and `refunded` when `paid_by_paypal`. Orders list: a flag beside an order needing attention, and a filter for it.

- [ ] **Step 1: Failing tests:** backend clear-attention (version 409, history row); frontend: dropdown omits the two statuses; Refund sends the amount and version; banner clears.
- [ ] **Step 2–4.** **Step 5: Commit** `Console: payments, refunds and attention on orders`.

### Task 11: Reports, documentation, full check

**Files:**
- Modify: `backend/app/reports/selling.py` (an item's net subtracts its order's refunds, once per order, beside shipping charged), its tests
- Modify: `docs/system-administration.md` (replace "nothing in ccwebdb moves money"; a **PayPal** section: sandbox and live apps, the four settings, the webhook URL `https://<domain>/api/paypal/webhook` and the events to subscribe -- `PAYMENT.CAPTURE.COMPLETED`, `.DENIED`, `.REFUNDED`, `CUSTOMER.DISPUTE.CREATED`, `.UPDATED`, `.RESOLVED`; the CSP change; what the sweep does), `docs/ui-guide.md` (store checkout, Account payment methods, console Payment block, Refund, attention), the spec's Release 2 where the build chose (Venmo save-without-purchase as PayPal offers it; `attention`), `docs/database-design.md` (new tables)
- Test: the report test; then `scripts\ccweb_check.cmd`

- [ ] **Step 1: Failing test** `test_net_subtracts_refunds_once_per_order`. **Step 2–4.** **Step 5:** `scripts\ccweb_check.cmd` exits 0. **Step 6: Commit** `Reports and docs: refunds in net; PayPal setup`; then delete this plan in its own commit when merged (CLAUDE.md).
