# Store release 3: messages -- implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A buyer and the owner exchange plain-text messages, one
conversation per buyer, in the store and the console; a message may be about
a listing or an order; each new message mails the other side a notice with a
link; buyers are limited per day and can be blocked.

**Architecture:** Two tables (`conversation`, one per customer; `message`)
and one column (`customer.blocked_at`). One module, `app/messaging.py`, holds
every rule -- who may write, the daily limit, what a message may be about,
read markers, the mail notice -- and two thin routers expose it: the buyer's
`/api/messages` and the owner's `/api/conversations`. Read state is a
high-water mark per side (`buyer_read_to`, `owner_read_to`: the last message
id that side has seen), so "unread" is a count of the other side's messages
above it. Mail is a notice only, never the message text.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL; React + Vite store
and console, Vitest. No new dependency.

**Spec:** `docs/specs/store-payments-messages-offers-design.md`, *Release 3:
messages* (plus *Goals* 4, *Non-goals* on email replies and attachments,
*Constraints* on mail and settings, *Left to the builder*).

## Global Constraints

- **One conversation per buyer**, between that buyer and the owner (`uq_conversation_customer`). A buyer is a `customer` whose `user_id` is a store login (`UserRole.customer`); a customer with no login has no conversation.
- **Any buyer with a verified email may write**, before buying included. An unverified buyer can read but not send (403 `"Confirm your email address before sending messages"`).
- **Plain text, 1 to 4,000 characters** after trimming surrounding whitespace, counted in characters, not bytes. No attachments, no markup: the store and console render it as text (`white-space: pre-wrap`), never as HTML.
- **What a message is about:** at most one of a listing (`listing_id`) or an order (`sales_order_id`); release 4 adds the offer. A buyer may name only a listing on the store's own venue and only their own order; anything else is answered 404 `"Not found"` exactly as a missing id is, so a buyer learns nothing about other buyers.
- **Mail is a notice, not the message.** It names who wrote and links to the conversation; it never contains the message text. Buyer to owner goes to `SHOP_OWNER_EMAIL` (unset: no mail); owner to buyer goes to the buyer's login email, only when verified. One notice per unread run: no mail when the recipient already has an unread message from that side.
- **Limit:** a buyer sends at most `SHOP_MESSAGES_PER_DAY` (default 20, `ge=1, le=1000`) messages in any rolling 24 hours, counted from the database, under the conversation's row lock. Over it: 429 `"You can send at most N messages a day"`. The owner is not limited.
- **Block:** `customer.blocked_at`. A blocked buyer can still read; sending is refused with 403 `"Messages to the seller are turned off for this account"`. Release 4 uses the same column to refuse offers. The owner may still write to a blocked buyer.
- Mail never fails or rolls back the message it reports (`mail.queue_mail`, as releases 1 and 2).
- Store endpoints take `account.Buyer` (customers only); console endpoints take `deps.AdminUser`.
- Settings: `SHOP_MESSAGES_PER_DAY` in `config.Settings`, a line in `.env.example`, a row in `docs/settings.md` (`test_repo_contracts` requires the row).
- No horizontal scroll at 360 px (owner rule): a long unbroken word in a message wraps inside its bubble.
- Project rules (CLAUDE.md): no heredocs; LF endings; every public function has a docstring and annotations; no `noqa`, `type: ignore` or `eslint-disable`; `scripts\ccweb_check.cmd` must pass. No agent runs alembic, psql or any write against `ccwebdb`; tests use the 5433 test cluster only, one pytest session at a time.

## Review Focus

1. **Two sends at once from a buyer at 19 of 20**: exactly one is stored, the other is 429 -- the count is taken after `SELECT ... FOR UPDATE` on the conversation. Test in Task 2 (`test_the_daily_limit_holds_for_parallel_sends`, two sessions in two threads, as `test_account_payment_methods`' race test does).
2. **Awkward text**: a NUL byte (PostgreSQL text cannot hold one) is 422, not 500; whitespace only is 422; 4,001 characters is 422; 4,000 emoji are accepted (characters, not bytes). Test in Task 2 (`test_message_text_rules`).
3. **A buyer naming another buyer's order, or a listing that is not the store's**: 404 `"Not found"`, nothing stored, identical to a missing id. Test in Task 3 (`test_a_buyer_cannot_name_what_is_not_theirs`).
4. **Markup in a message** (`<script>`, `<b>`): stored as typed, shown literally in store and console, and absent from every mail. Tests in Task 2 (`test_the_mail_never_carries_the_message`), Task 5 and Task 6 (`renders a message as text`).
5. **A burst of ten buyer messages** sends the owner one mail; once the owner reads, the next message mails again. Test in Task 2 (`test_one_notice_per_unread_run`).

---

### Task 1: Tables, models and the setting

**Files:**
- Create: `backend/alembic/versions/a4c8e2f6b1d3_store_messages.py` (`down_revision = "e3b7d1a9c5f2"`; confirm the id is unused)
- Modify: `backend/app/models/sales.py` (or a new `backend/app/models/messages.py` exported the way the others are), `backend/app/config.py`, `.env.example`, `docs/settings.md`, `docs/database-design.md`
- Test: `backend/tests/test_messages_schema.py`, the migration round-trip test the project already runs

**Interfaces:**
- Produces `Conversation` (`conversation`): `id`, `customer_id` (FK `customer.id`, `ON DELETE RESTRICT`, unique `uq_conversation_customer`), `created_at` (server default `now()`), `last_message_at` (nullable, indexed), `buyer_read_to: int | None`, `owner_read_to: int | None` (message ids, no FK), relationship `messages` ordered by id.
- Produces `Message` (`message`): `id`, `conversation_id` (FK, `ON DELETE RESTRICT`, indexed), `from_owner: bool`, `sent_by_id` (FK `users.id`, `ON DELETE SET NULL`, nullable), `body: Text`, `listing_id` (FK `listing.id`, nullable, `ON DELETE SET NULL`), `sales_order_id` (FK `sales_order.id`, nullable, `ON DELETE SET NULL`), `created_at` (server default `now()`). Checks: `ck_message_body_length` (`char_length(body) BETWEEN 1 AND 4000`), `ck_message_one_subject` (`num_nonnulls(listing_id, sales_order_id) <= 1`). Index `ix_message_conversation_id_id` on `(conversation_id, id)`.
- Produces `Customer.blocked_at: datetime | None`.
- Produces `Settings.shop_messages_per_day: int = Field(default=20, ge=1, le=1000)`.

- [ ] **Step 1: Failing tests:** `test_one_conversation_per_customer` (second insert raises `IntegrityError`), `test_a_message_names_at_most_one_subject`, `test_the_body_length_check` (empty and 4,001 refused by the database itself), `test_messages_per_day_defaults_to_20`, and the migration upgrade/downgrade round trip leaving no table, column or check behind.
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement.** `.env.example`: `# SHOP_MESSAGES_PER_DAY=20` with one line saying what it limits. `docs/settings.md`: the row. `docs/database-design.md`: the two tables and the column, in the style of the payment tables.
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: conversation and message tables, blocked buyers, daily limit setting`.

### Task 2: `app/messaging.py`, the rules

**Files:**
- Create: `backend/app/messaging.py`
- Test: `backend/tests/test_messaging.py`

**Interfaces:**
- `class MessageRefused(Exception)` with `status: int` and `detail: str`; the routers turn it into `HTTPException(status, detail)`.
- `public_listing_title(listing: Listing) -> str`: `listing.title`, else its item's `source_title`, else its lot's `title` -- the catalog's own rule (`routers/catalog.py:283`). Not `routers.orders._listing_title`, which can differ.
- `conversation_for(db: Session, customer: Customer, *, lock: bool = False) -> Conversation`: find or create; a lost insert race is retried in a savepoint and re-read, as `order_writes.customer_for_user`; `lock=True` re-reads with `FOR UPDATE`. Refuses a customer with no store login (`MessageRefused(409, "This customer has no store account")`).
- `clean_body(text: str) -> str`: trims; refuses with `MessageRefused(422, ...)` an empty result, more than 4,000 characters, or any `\x00`.
- `send(db: Session, conversation: Conversation, *, sender: User, from_owner: bool, body: str, listing_id: int | None = None, sales_order_id: int | None = None) -> Message`: locks the conversation; for a buyer checks verified email, block, then the limit (buyer messages with `created_at > now() - interval '24 hours'`); checks the subject (`_subject_allowed`, below); adds the message; sets `last_message_at`; moves the sender's own read marker to the new id; queues the notice; never commits.
- `_subject_allowed(db, conversation, from_owner, listing_id, sales_order_id) -> None`: both set is 422 `"A message is about a listing or an order, not both"`; a buyer's listing must exist on the store venue (the venue `routers.catalog` sells through), a buyer's order must belong to their customer; otherwise 404 `"Not found"`. The owner may name any listing and only that customer's orders (404 otherwise).
- `mark_read(db: Session, conversation: Conversation, *, by_owner: bool, through: int) -> None`: moves that side's marker to `min(through, newest id)`, never backwards.
- `unread_for(conversation: Conversation, *, owner: bool) -> int` (messages from the other side above that side's marker) and `buyer_unread_total(db: Session, customer: Customer) -> int`.
- Notice wording (plain text, as `store_checkout`'s mails): to the owner, subject `"New message from {customer.display_name}"`, body naming them and the link `shop_link(f"/management/messages/{conversation.id}")`; to the buyer, subject `"New message from the seller"`, body with `shop_link("/messages")`. Neither includes the message text.

- [ ] **Step 1: Failing tests** (all through a real test-cluster session): `test_a_buyer_message_is_stored_and_marks_the_sender_read`, `test_an_unverified_buyer_cannot_send`, `test_a_blocked_buyer_cannot_send_but_the_owner_can`, `test_the_daily_limit` (20 pass, the 21st is 429 with the exact text, a message 25 hours old does not count), `test_the_daily_limit_holds_for_parallel_sends`, `test_message_text_rules`, `test_the_mail_never_carries_the_message` (a body containing `<script>` and a unique marker; no queued mail's subject or body contains the marker), `test_one_notice_per_unread_run`, `test_no_owner_mail_without_shop_owner_email`, `test_no_buyer_mail_to_an_unverified_address`, `test_mark_read_never_moves_backwards`, `test_a_customer_without_a_login_has_no_conversation`, `test_public_listing_title_follows_the_catalog`.
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement** `app/messaging.py` with the interfaces above.
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: the rules -- who may write, limits, read markers, notices`.

### Task 3: The buyer's API, `/api/messages`

**Files:**
- Create: `backend/app/routers/messages.py`; register it in `backend/app/main.py` with the other routers
- Modify: `backend/app/schemas.py`
- Test: `backend/tests/test_messages_api.py`

**Interfaces:**
- `MessageOut`: `id`, `from_owner: bool`, `body`, `created_at`, `listing_id`, `listing_title: str | None` (`public_listing_title`), `sales_order_id`. Never the sender's email or user id.
- `MessageIn`: `body: str` (`max_length=8000` at the edge so a huge body is cheap to refuse; `clean_body` applies the real rule), `listing_id: int | None`, `sales_order_id: int | None`.
- `ThreadOut`: `messages: list[MessageOut]` (oldest first, at most the newest 200), `older: bool` (more before the first), `can_send: bool`, `cannot_send_reason: Literal["email_unverified", "blocked"] | None`, `unread: int`.
- `ReadIn`: `through: int` (`ge=1`). `UnreadOut`: `unread: int`.
- Routes (all `Buyer`): `GET /api/messages?before=<id>` -> `ThreadOut` (no conversation yet: empty thread, nothing created); `POST /api/messages` -> 201 `MessageOut`; `POST /api/messages/read` -> 204; `GET /api/messages/unread` -> `UnreadOut`. Reading never marks read: only `POST /read` does.

- [ ] **Step 1: Failing tests:** `test_an_empty_thread_creates_nothing`, `test_send_and_read_back`, `test_older_messages_page_by_before`, `test_a_buyer_cannot_name_what_is_not_theirs` (another buyer's order, a listing on another venue, and a missing id: all 404 `"Not found"`, no row), `test_a_manager_is_refused` (403), `test_signed_out_is_401`, `test_unread_counts_only_the_sellers_messages`, `test_the_thread_carries_no_sender_identity` (no key or value in the JSON equal to the owner's email).
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement**; `MessageRefused` becomes its `HTTPException`; the router commits on success and rolls back on a refusal.
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: the buyer's API`.

### Task 4: The owner's API, `/api/conversations`, and blocking

**Files:**
- Create: `backend/app/routers/conversations.py`; register it in `backend/app/main.py`
- Modify: `backend/app/routers/customers.py`, `backend/app/schemas.py`
- Test: `backend/tests/test_conversations_api.py`

**Interfaces:**
- `ConversationSummaryOut`: `id`, `customer_id`, `customer_name`, `customer_email: str | None`, `last_message_at`, `preview: str` (newest message's first 120 characters), `unread: int` (buyer messages the owner has not read), `blocked: bool`.
- `ConversationOut`: the summary's fields plus `messages`, `older` as in `ThreadOut`.
- Routes (all `AdminUser`): `GET /api/conversations` -> list, those with `unread > 0` first, then `last_message_at` newest first (conversations with no message last); `GET /api/conversations/{id}?before=<id>`; `POST /api/conversations/{id}/messages` -> 201 `MessageOut`; `POST /api/conversations/{id}/read` -> 204; `POST /api/customers/{customer_id}/conversation` -> `{"id": int}` (find or create; 409 for a customer with no store login); `PUT /api/customers/{customer_id}/blocked` with `{"blocked": bool}` -> 204 (sets or clears `blocked_at`, writes nothing else).

- [ ] **Step 1: Failing tests:** `test_unread_conversations_come_first`, `test_owner_reply_mails_the_buyer` (one queued mail to the buyer's address, no body text), `test_owner_can_name_only_that_customers_orders`, `test_open_a_conversation_from_the_customer`, `test_no_conversation_for_a_customer_without_a_login`, `test_block_and_unblock` (the buyer's next send is 403 with the exact text, then allowed again), `test_a_buyer_is_refused_every_console_route` (403).
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: the owner's API and blocking`.

### Task 5: Store screens

**Files:**
- Create: `frontend/src/store/pages/Messages.jsx`, `frontend/src/store/pages/Messages.test.jsx`
- Modify: `frontend/src/store/StoreApp.jsx` (route `/messages`, a `Messages` nav link for a signed-in customer showing `Messages (N)` when `N > 0`, re-read on each route change), the store's API module (`getThread(before)`, `sendMessage(body)`, `markMessagesRead(through)`, `getUnreadMessages()`), `frontend/src/store/pages/CoinDetail.jsx` (*Ask a question* link to `/messages?listing=<id>`; signed out, to `/login`), `frontend/src/store/pages/Orders.jsx` (*Message the seller* on each order to `/messages?order=<id>`), `frontend/src/store/styles.css`, their tests
- Test: the files above

**Behavior:**
- The thread oldest first; the buyer's own messages labeled "You", the owner's "Seller"; each with its time and, when it has one, its subject as a link (`/coins/<id>` titled with `listing_title`, or "Order #<id>" to `/orders`). *Show earlier messages* loads `before`.
- Opening the page, and after a send, posts `read` through the newest id shown.
- The composer: a textarea with a live `n / 4000` count, *Send* disabled when empty or over; a `?listing=` or `?order=` from the address shows "About: ..." above it, removable, sent with the message. `cannot_send_reason` replaces the composer with "Confirm your email address to send messages" (link to `/account`) or the blocked sentence.
- A refusal from the server is shown above the composer in the page's usual error style, the typed text kept.

- [ ] **Step 1: Failing tests:** `shows the thread oldest first`, `renders a message as text` (a body of `<b>bold</b>` appears literally; no `b` element), `marks read through the newest message`, `sends with the subject from the address`, `keeps the text when the send is refused`, `counts characters and stops at 4000`, `the nav shows the unread count`, `Ask a question links to the listing's thread`, `Message the seller on each order`.
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement**; message bubbles use `white-space: pre-wrap; overflow-wrap: anywhere`.
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: the store's Messages page, Ask a question, Message the seller`.

### Task 6: Console screens

**Files:**
- Create: `frontend/src/management/pages/Messages.jsx`, `frontend/src/management/pages/Messages.test.jsx`
- Modify: `frontend/src/management/ManagementApp.jsx` (routes `/messages` and `/messages/:id`), `frontend/src/management/ConsoleMenu.jsx` (`['/messages', 'Messages']` under *Selling*, after *Sales*), the console API module, `frontend/src/management/pages/AdminPeople.jsx` (customers tab: a *Messages* link for a customer with a store account, which opens or creates their conversation and goes to it), `frontend/src/management/styles.css`, their tests

**Behavior:**
- `/messages`: the conversations as the table/stacked-row pattern of `docs/ui-guide.md`, unread first, each with name, email, last time, preview and an "N unread" badge; a row opens `/messages/:id`.
- `/messages/:id`: the thread as in the store, the buyer's messages labeled with their name, the owner's "You"; subject links go to `/sales` (order) or `/listings` (listing); reply composer as in the store; *Block messages* / *Unblock messages* button with a one-line explanation that blocking also stops offers; opening it posts `read`.

- [ ] **Step 1: Failing tests:** `lists unread conversations first`, `renders a message as text`, `marks read on opening`, `replies and shows the reply`, `blocks and unblocks`, `People opens a customer's conversation`, `the Selling menu links to Messages`.
- [ ] **Step 2: Run them**; expected failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them**; all pass.
- [ ] **Step 5: Commit** `Messages: the console's Messages pages and blocking`.

### Task 7: Documentation, phone width and the full check

**Files:**
- Modify: `docs/ui-guide.md` (store Messages, Ask a question, Message the seller; console Messages, block), `docs/system-administration.md` (what `SHOP_OWNER_EMAIL` now receives; the daily limit; blocking), `docs/specs/store-payments-messages-offers-design.md` (*Release 3* describes what was built, current state only), `backend/app/config.py` (the `shop_owner_email` comment "Nothing sends to it yet" is no longer true)

- [ ] **Step 1: Docs** as above.
- [ ] **Step 2: Phone width.** With the dev server and faked API responses, measure at 360 px: store `/messages` (a thread holding a 300-character unbroken word, a subject, the composer), console `/messages` and `/messages/:id`. `document.documentElement.scrollWidth` is 360 on each.
- [ ] **Step 3: Full check.** `scripts\ccweb_check.cmd` exits 0 with "All checks passed.".
- [ ] **Step 4: Commit** `Docs: store messages`.
