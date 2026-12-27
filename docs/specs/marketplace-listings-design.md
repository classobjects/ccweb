# Marketplace listings: one item on the web store and connected marketplaces

Issue: classobjects/ccweb#30. Written 2026-12-20.

The owner picks items in the console and offers each one, at one price, on
the web store and on every **connected marketplace** at once: Etsy and eBay,
with Whatnot to follow. ccweb talks to each marketplace through its own
API: it creates the listing, keeps its price equal to the store's, and
learns of a sale from the marketplace's events and by checking it for new
orders. A sale
anywhere marks the item **Sold** everywhere. No page is taken down: a
buyer can always find what they bought, and the shop's "Hide sold items"
filter hides sold items for anyone who wants that.

This changes three rules of [selling-design.md](selling-design.md): an item
may now be on several platforms at once (only connected ones), a sale on a
connected marketplace is recorded by ccweb rather than by hand, and a sold
store listing stays public.

## Why

The web shop is one storefront among several. Buyers of coins and paper
money look on Etsy and eBay, and Whatnot holds live sales. Listing each
item by hand on each site, then remembering to end the others when one
sells, is slow and risks selling a one-of-a-kind coin twice.

## Goals

- **One action lists an item everywhere.** From the coin and currency pages
  and the item's Offers panel, the owner chooses the item and its price;
  ccweb creates the store listing and one listing on each connected
  marketplace, with the item's title, description and photographs.
- **One price everywhere.** Every active listing of an item has the same
  price. Changing it on one changes it on all, the marketplaces included.
- **Sold anywhere is sold everywhere,** within minutes. Pages stay up and
  say Sold; nothing is deleted.
- **What the marketplace sale brought in is recorded** as an outside sale is
  today: price, shipping, the marketplace's tax, its fees, the order
  number, an undisclosed buyer.

## Non-goals

- Auctions on marketplaces. Marketplace listings are fixed price.
- Shipping marketplace orders from ccweb, buying labels, or messaging
  marketplace buyers. The owner does those on the marketplace.
- Importing listings that already exist on a marketplace.
- Hand-managed platforms (auction houses, a marketplace with no connection)
  keep today's rules: one active offer, the store listing paused.

## Anti-goals

- **An item sold twice** because a sale went unnoticed. The order check runs
  every few minutes, and a sale found on an item already sold elsewhere is
  reported to the owner at once, never silently dropped.
- **Different prices on different sites.** The owner does not want to look
  as though one site is favored.
- **A buyer's address or name copied into ccweb from a marketplace.** The
  marketplace ships and keeps the buyer's details; ccweb records the sale
  against an undisclosed buyer of that marketplace (data minimization, see
  *Privacy*).
- **A marketplace token in a log, an error message, the repository or the
  console.**

## Decisions the owner made

| Question | Decision |
|---|---|
| How ccweb reaches a marketplace | **Directly, through its API.** Not a multichannel service. Changes are sent when the owner acts, and the owner sees the marketplace's answer. |
| Price | **The same on every site, the store included.** Suggested price = target price / `MARKET_PRICE_DIVISOR`, default 0.85, so the highest-fee site (eBay, about 15%) still returns the target. |
| A sale | **Marks the item Sold everywhere; nothing is removed.** Pages and web addresses stay. |
| Sold store pages | **Public.** They show the item, Sold and the price, never the buyer. The id-enumeration concern of `get_catalog_item` is accepted: those pages were public while for sale. |
| Order | Etsy, then eBay, then Whatnot. |
| Taxes | Marketplaces collect and remit sales tax as facilitators; ccweb records what they charged. The web store keeps charging Connecticut tax only. |

## Approaches considered

- **A. ccweb calls each marketplace when the owner acts, and a background
  task checks for orders (chosen).** The owner sees a rejection at once;
  the same order check makes "sold everywhere" work whichever site sells.
- **B. Every change queued, a background task sends it.** Survives outages
  better, but the owner learns minutes later that a listing was refused,
  and Etsy refuses for many small reasons.
- **C. A paid multichannel service.** Least to build, but a monthly fee,
  another account, and such services end sold listings rather than keeping
  their pages.

## Rules

### Several platforms at once

- A platform (`sales_venue`) is **connected** when it has a marketplace
  connection (below) that is enabled and signed in.
- An **item** (never a lot) may hold one active listing on the web store
  **and** one on each connected platform at the same time. It still may not
  hold two active listings on one platform, nor an active listing on a
  hand-managed outside platform alongside any other.
- The database rule moves from "one active claim per item" to "one active
  claim per item per platform", and offering on a hand-managed platform
  still pauses the store listing and refuses when the item is active
  anywhere else. `check_claim_invariant` keeps holding: a claim's state
  equals its listing's status.
- The listings of one item that are active together are its **listing
  set**. Nothing new names the set: it is the item's active listings.

### One price

- Every listing in a set has the same `price`. Offering an item that is
  already active elsewhere takes that price; the dialog shows it and does
  not let it differ.
- Editing the price of any listing in a set sets it on all of them, in one
  transaction, and sends the new price to each connected marketplace after
  the commit. A marketplace that refuses is reported on the listing (see
  *Sync state*); the store keeps the new price.
- `buy_now_price`, `minimum_offer`, `discount_*` and `accepts_offers` stay
  store-only, as today. A store discount shows a lower price on the store
  for its dates; that is the owner's explicit choice and is allowed.
- The Offer dialog's **suggested price** is the item's target price
  (`numismatic_value`) / `MARKET_PRICE_DIVISOR`, rounded to the cent, and
  shown beside the per-platform estimate of what the owner keeps
  (`platform-rates.js`, from each platform's fee fields). Division is
  written "/" in the console.

### Sales lots

A sales lot is listed as an item is, as one thing with a quantity of 1. Its
listings are its set: the store and each connected platform together, at one
price, a sale on any ending the rest and selling the lot. A platform can join
a lot already on offer, at the set's price.

- **What is sent is the lot's own**: the listing's title, the lot's sales
  description, and its photographs in order, ten at most. eBay gets the
  description as formatted HTML with links removed, since it refuses links
  away from eBay; Etsy gets plain text.
- **Year**: `sales_lot.year_made`, else the newest of its pieces' years where
  every piece has one.
- **Category** (`categories.lot_group`): the finer category of the group
  every piece is in, where one is chosen -- coins and notes only when they
  also share a grade, which the marketplace asks for there; else the one
  chosen for **Sales lots** (key `sales_lot`); else the Type every piece has.
- **Item specifics** are what is true of every piece. What differs is left
  out, and a lot of several never carries a certificate number.
- **Refused by the marketplace**, the listing ends as an item's does. A lot
  no buyer ever saw then goes back to `assembling` with its pieces.
- Ended on one platform, the lot stays offered on the others; members' store
  listings it paused resume when the last one ends.

### Sold everywhere, pages kept

Two ways an item sells, each keeping its present mechanism:

- **In the store.** Checkout (`order_writes.place_order`) takes the stock
  when the order is placed, before payment, and leaves the store listing
  active at quantity 0, which the shop shows as sold. At that same moment
  every other listing in the set drops to quantity 0 too and each
  connected marketplace is told (Etsy: inventory quantity 0, which keeps
  the page and shows it sold out). They stay `active` at quantity 0, as the
  store listing does. If the order is cancelled and `return_stock` hands
  the stock back, the set returns to quantity 1 together, marketplaces
  included (Etsy: quantity 1, and a sold-out listing made active again,
  which Etsy renews for its listing fee). A pending store order therefore
  counts as sold for every other site.
- **On a marketplace.** The order check records the sale through
  `record_sale`, which ends that listing as sold (as today) and ends every
  other listing in its set as **sold through listing #N**; a connected
  marketplace listing ended this way is set to quantity 0 on the
  marketplace, never deleted.
- **First sale wins.** Whichever sale ccweb records first stands. A later
  order for the same item, from any marketplace, is not recorded: it goes
  to **Needs attention** and the owner is mailed (*A sale found on a
  marketplace*). The owner cancels it on that marketplace.

The owner's own ending of a listing:

- **End** on the Listings page ends that one listing, withdrawn; the rest
  of the set stays for sale. **End everywhere** ends the whole set,
  withdrawn (Etsy: `state=inactive`).
- Offering an item on a hand-managed platform is refused while it is
  active on any connected one ("end it everywhere first"); there is no
  pausing of marketplace listings. The store listing's pause and resume
  for hand-managed platforms works as today.
- A listing records **why it ended**: new column `listing.end_reason`,
  `sold` or `withdrawn`, written by `offering_writes._end` with
  `ended_at`. Existing ended listings are filled by the migration from
  their status history (`sold` where the last note starts "sold" or
  "ended: sold through", else `withdrawn`).
- The public shop shows a store listing that is active, or ended with
  `end_reason = sold`. Withdrawn, paused and other platforms' listings
  stay 404/410 as today. `sellable_in_shop` keeps meaning "can be bought";
  a new `visible_in_shop` (and its SQL twin) means "may be shown".
- `list_catalog` shows sold listings unless `in_stock` ("Hide sold items")
  is set; the shop's existing SOLD band and `isSold` treat an ended-sold
  listing as sold (quantity 0 is already shown that way).
- A sold page shows the item, Sold and its price. It never shows the
  buyer, the platform it sold on, or the date. It offers no "Ask a
  question": a question is about something for sale.

### A sale found on a marketplace

The order check (below) finds a paid marketplace order for a listing ccweb
made. It records it through `sales_writes.record_sale` exactly as the
Record sale dialog does: one order per marketplace order
(`external_order_id` = the marketplace's receipt or order number), the
marketplace's undisclosed buyer (`buyers.venue_buyer`), the item price and
shipping as charged, the marketplace's tax shown on the order as collected
by the marketplace, and the actual fees when the marketplace reports them
(otherwise the platform's estimate, marked as an estimate in the fee note).
`record_sale` ends the set.

- An order for a listing whose item is **already sold** elsewhere is not
  recorded. The owner is mailed at once (`SHOP_OWNER_EMAIL`, the shop's
  existing mailer) and the order appears on the Marketplaces page under
  **Needs attention**, until the owner dismisses it after cancelling it on
  the marketplace.
- An order for a listing ccweb did not make (one the owner made by hand
  on the marketplace) is ignored and not stored.
- Each marketplace order for a listing ccweb made is kept in a new table
  `marketplace_order` (connection, `external_order_id` unique per
  connection, the marketplace's status, the `sales_order` it became if any, `needs_attention`, a note,
  `dismissed_at`). An order is recorded at most once.
- An order **cancelled on the marketplace after ccweb recorded it** comes
  back on a later check (it was modified); ccweb marks it Needs attention
  and mails the owner, who records the cancellation or return by hand, as
  today. ccweb does not reverse a sale by itself.

## Connections

New table `marketplace_connection`, one row per connected platform:

| Column | Meaning |
|---|---|
| `sales_venue_id` | The platform (unique). The owner creates the platform first, as today, on the Platforms page. |
| `provider` | `etsy` or `ebay`: a key of `marketplaces/providers.py`. |
| `is_enabled` | Off stops listing and the order check without forgetting the tokens. Turning it off while ccweb's listings are still for sale there (on the marketplace and active, or with their ending not yet sent) is refused (409, "12 listings are still for sale on Etsy; ccweb will stop finding their sales", with `still_for_sale`) unless the request says `confirm_active: true`. |
| `shop_id`, `shop_name` | The marketplace's own shop id and name, read at sign-in. |
| `refresh_token_enc`, `access_token_enc`, `access_expires_at` | Tokens, encrypted (below). |
| `settings` | JSON of the marketplace's own choices the owner made, Etsy's `shipping_profile_id`, `return_policy_id`, `readiness_state_id`; eBay's `fulfillment_policy_id`, `return_policy_id`, `payment_policy_id`, `postal_code`; and for both `categories`, item kind code to category id, or a group within a kind: `coin/` and a series code, `currency/` and a note type code, `bullion/` and a metal code. The group's category wins over its kind's (`marketplaces/categories.py`). |
| `orders_checked_until` | The newest order time handled. |
| `last_checked_at`, `last_error` | For the Marketplaces page. `last_error` never holds a token. |

Each listing ccweb sends gets sync columns on `listing`: `external_id` and
`external_url` (exist), and new `sync_state` (`ok`, `pending`, `failed`),
`sync_error` (text, no tokens) and `synced_at`.

### Secrets

- The app's own marketplace keys are settings in `.env`, following the
  PayPal pattern (`config.py`, `.env.example`, `docs/settings.md`,
  `shop_settings_check.py` pairing): `ETSY_API_KEY` (keystring),
  `ETSY_SHARED_SECRET`, `ETSY_WEBHOOK_SECRET` (the signing secret of
  Etsy's events, *Events (Etsy)*), `EBAY_ENV`, `EBAY_CLIENT_ID`,
  `EBAY_CLIENT_SECRET`, `EBAY_RUNAME`, `EBAY_VERIFICATION_TOKEN` (*eBay*),
  and `MARKET_TOKEN_KEY`, the key that
  encrypts tokens in the database (Fernet, from `cryptography`). The
  secrets are `repr=False`.
- Tokens are never logged, returned by the API, or put in an error.
  Without `MARKET_TOKEN_KEY` no connection can be signed in and the order
  check does not start.
- `MARKET_PRICE_DIVISOR` (default 0.85, 0.5 to 1) and
  `MARKET_CHECK_MINUTES` (default 5, 1 to 60) are ordinary settings.
- New `.env` keys reach the server only after the code that reads them is
  pulled: the server's `.env` forbids unknown keys.

### Signing in (Etsy)

1. The owner registers a Seller App for the shop in Etsy's developer
   portal, with the callback address
   `https://<site domain>/api/marketplaces/etsy/callback`, and puts its
   keystring and shared secret in `.env` on the server.
2. On the console's **Marketplaces** page (Selling menu), **Connect Etsy**
   for a platform starts OAuth 2 with PKCE (S256), scopes `listings_r
   listings_w listings_d shops_r transactions_r` (`listings_d` lets ccweb
   delete a draft a failed create leaves). The state and verifier are kept
   in the API process's memory for 10 minutes, bound to the signed-in
   administrator, and each state is used once. Etsy's return is a plain
   browser navigation with no bearer token, so Connect also sets a
   10-minute cookie, signed with the app's JWT key and good for nothing
   else, on the callback's path only; the callback is refused unless it
   names the administrator who started that state.
3. The callback exchanges the code, stores the tokens encrypted, reads the
   shop (`shop_id`, name), and returns to the Marketplaces page.
4. The page then offers the shop's shipping profiles, return policies and
   processing profiles (readiness states) to choose from, and a category
   (taxonomy node) from Etsy's seller taxonomy, searched by name. Listing
   is refused until each is chosen.
5. Access tokens last an hour and are refreshed when needed; the refresh
   token lasts 90 days and is renewed on use. A refused refresh marks the
   connection **signed out** and the page asks the owner to connect again;
   listing and order checks stop for that platform until then. Becoming
   signed out, on whichever path found the refusal (the order check, a
   send, a page's call), mails `SHOP_OWNER_EMAIL` once per signed-out
   spell -- not again until it has been signed in again: the platform
   needs reconnecting on the Marketplaces page, and how many listings are
   still for sale there. No token or error text is in the mail. The mail
   is queued in the transaction that writes `signed_out`
   (`app/marketplaces/notices.py`).

Only an administrator sees the page or starts any of this.

## Sending a listing (Etsy)

- **Create**: `createDraftListing` with quantity 1, the listing's title
  (Etsy's 140-character limit: longer titles are refused before sending,
  with the length shown), description, price, `who_made = someone_else`,
  `when_made` = the period of Etsy's `when_made` list that holds the
  item's year (`2020_2026`, `2010_2019`, ... `1800s`, `1700s`,
  `before_1700`; one table in `etsy.py`, where the newest period runs to
  the current year), refused before sending when the item has no year
  or a year after the current one, `taxonomy_id`, `shipping_profile_id`,
  `return_policy_id`, `readiness_state_id`, `type = physical`. Then the
  photographs (below), then `updateListing state=active`.
- **Description**: the item's `sales_description` HTML converted to plain
  text (paragraphs and line breaks kept, tags dropped), else the listing's
  description. Etsy shows plain text.
- **Photographs**: the item's photographs, primary first then by
  `sort_order`, at most 10, uploaded as the bytes of each `web` derivative
  (1600 px). No public URL is needed.
- **Price change**: the listing's inventory offering price is updated.
- **Sold elsewhere**: inventory quantity set to 0 (sold out). Etsy's
  documentation allows only a positive quantity, so when Etsy refuses 0
  (a 400), ccweb makes the listing `inactive` instead; either way the page
  stays. A quantity of 1 or more sets the listing active again.
- **Stock back** (a store order cancelled): inventory quantity set to 1,
  and the listing made active again when Etsy had marked it sold out.
- **Withdrawn**: `updateListing state=inactive`.
- Each call happens after ccweb's own transaction commits, never while a row
  lock is held (the `payment_sweep` rule). A failure leaves the listing
  `sync_state = failed` with the reason; **Retry** on the Listings page and
  the order check's pass both retry `pending` and `failed` listings.
- Creating: the store listing and the marketplace listings are created in
  one ccweb transaction with `sync_state = pending`; the calls follow. If
  Etsy refuses the listing -- its content, or a 4xx answer to a listing
  call itself -- the store listing stands and the Etsy listing row is ended
  `withdrawn` with the refusal shown to the owner in the dialog's result;
  its `sync_state` is `ok` (nothing is on Etsy to send to) and the
  refusal stays in `sync_error`. A draft Etsy refuses over its
  `when_made` is not such a refusal: that is ccweb's period table gone
  stale, so the listing stays active and `failed` with "Etsy's list of
  year periods has changed; ccweb needs updating", and is retried.
  Anything else -- Etsy keys not set, tokens ccweb cannot read, a refused
  token renewal, a 401 or 403, a 5xx, no answer -- leaves the Etsy listing
  active and `failed`, for a retry. A failed create makes one attempt to
  delete the draft it left (hence `listings_d`); a draft it could not
  delete is named in `sync_error` whichever way the create failed ("Etsy
  draft N was left behind; delete it on Etsy"); the next create makes a
  new one.
- What is sent is the listing as it stands when it is sent, not the change
  that marked it: a price whose send failed and was then changed again goes
  out at the newer price. A listing that changes while its send is under
  way stays `pending` for the next send. A withdrawn or paused listing is
  only ever made inactive, never sent a price or quantity.
- Offering on a connected platform is refused (409) before anything is
  written, the store's part of the same request with it, while that
  platform is not ready -- no shop signed in, or a shipping profile, return
  policy, processing profile or category not chosen -- and for anything it
  cannot take: an item or lot with no year, no photograph or a title over
  its limit. So nothing is made on Etsy only to be ended.
- The Offer, price edit, End, End everywhere and Record sale routes send
  during the request, after their commit, and report each listing in the
  answer's `sync`. The store's order routes (checkout, an order placed in
  the console, an accepted offer, cancel, refund, revision, abandoning a
  checkout) send the item's other listings once their answer has gone, as
  a background task with a session of its own: a buyer never waits on a
  marketplace, and an unreachable one never fails or reverses an order.
  Changes made by the background sweeps wait for the order check's pass,
  as do endings from an item's own status: marking it missing or
  damaged, a split, a take-out, removal from an auction.

The provider code lives in `app/marketplaces/`: a `MarketplaceClient`
protocol (`create`, `set_price`, `set_quantity`, `withdraw`,
`orders_since`, `shop_choices`, `search_categories`, `category_paths`),
`api_client.py` (HTTP, sealed tokens and safe errors, shared by the
clients), `etsy.py`, `ebay.py` with `ebay_item.py`, `providers.py` (the one
list of marketplaces: each one's client, settings, choices and limits), and
`sync.py`, which sends pending and failed listings (`push`).

A platform is connected only when it holds no active listing: one with
listings recorded by hand must end them first, so every active listing on a
connected platform is one ccweb made and whose sale it will see. (The
owner's Etsy shop is new and holds none.)

## The order check

An asyncio task started in `main._lifespan` beside the payment sweeper,
when `MARKET_TOKEN_KEY` is set. Every `MARKET_CHECK_MINUTES`, for each
enabled, signed-in connection:

1. retry listings whose `sync_state` is `pending` or `failed` (at most 20 a
   pass, oldest first). An ended listing that was never on the
   marketplace has nothing to send and never takes a place, whatever its
   state;
2. fetch paid orders modified since `orders_checked_until` (Etsy:
   `getShopReceipts` with `was_paid=true`, `min_last_modified`, sorted by
   update time, paged by 100);
3. handle each order in its own transaction (*A sale found on a
   marketplace*), then advance `orders_checked_until`.

A connection's first sign-in sets `orders_checked_until` to that moment,
so the first pass reads only receipts changed since the shop was
connected, not the shop's whole history. A connection with none set
reads every paid receipt.

Errors are recorded on the connection and the pass moves on; a rate limit
(429), a refused sign-in or no answer ends the pass for that connection,
and the next pass reads again from `orders_checked_until`. An order that
fails unexpectedly is logged and read again on the next pass:
`orders_checked_until` stops before it. **Check now** on the Marketplaces
page (`POST /api/marketplaces/{id}/check`, administrator only) runs one
pass for one connection and answers what it recorded, flagged and sent.
The periodic pass and Check now never run for one connection at once: each
holds a PostgreSQL advisory lock on the connection id, and Check now is
refused (409, "A check is already running") while it is held.

What the check records:

- **Who**: the marketplace's undisclosed buyer; the buyer's name, address
  and email in the marketplace's order are never read into ccweb. The
  order is placed by no one (the system), as the payment sweep acts.
- **Tax**: the marketplace's tax (Etsy: `total_tax_cost` plus
  `total_vat_cost`) is kept on the `marketplace_order` row as reported.
  The marketplace collects and remits it as marketplace facilitator, so it
  never enters ccweb's own sales tax: the order's `tax_amount` is 0.
- **Fees**: Etsy reports none with a receipt, so the order carries the
  platform's estimate from its rates on the Platforms page, one line per
  kind -- commission (`commission_rate`), payment processing
  (`processing_rate` plus `processing_fixed`) and listing fee
  (`listing_fee`) -- each on the item price, to the cent, noted "estimate
  from <platform>'s rates". A rate nobody recorded gives no line.
- **Cancelled or refunded**: a receipt cancelled or fully refunded (Etsy
  status `canceled` or `fully refunded`) before ccweb recorded it is kept
  and never recorded, with no mail. A partial refund does not count.
- **Needs attention** mails the owner once per order, when the order is
  first flagged: already sold, refused by `record_sale` (a store order
  came first), cancelled after it was recorded, or naming more than one
  listing ccweb made (record it by hand).

## Events (Etsy)

Etsy's webhook events make ccweb react within seconds; the order check
stays, as the safety net and the source of truth. The owner registers
every event type in Etsy's developer portal for the address
`https://<site domain>/api/marketplaces/etsy/events` and puts the signing
secret Etsy shows for it (`whsec_...`) in `.env` as `ETSY_WEBHOOK_SECRET`.

**Receiving** (`routers.marketplaces.etsy_events`, `marketplaces/events.py`).
The address is public: Etsy's signature is the proof, as Standard
Webhooks sign. The signed content is `webhook-id`, `.`,
`webhook-timestamp`, `.`, and the raw body; the key is the secret's
base64 after `whsec_`; the signature is the base64 HMAC-SHA256.
`webhook-signature` may hold several space-separated entries, bare or
`v1,`-prefixed: one that matches, compared in constant time, is enough.

| Delivery | Answer |
|---|---|
| `ETSY_WEBHOOK_SECRET` unset, or not a `whsec_` secret | 503 "Etsy events are not set up"; Etsy sends it again |
| Body over 64 KiB | 413, unread |
| Signature headers missing, no entry matching, or the timestamp more than 300 s from the server's clock | 401, nothing done, a warning naming the reason |
| Signed, but not a JSON object | 400 |
| Anything else | 200 at once; the work runs after the answer, in sessions of its own |

**Acting.** The event's `shop_id` (a quoted string or a number) names the
connection: provider `etsy` with that `shop_id`. None, off, or signed out:
ignored.

- `order.paid`, `order.canceled`: that connection's order check runs now.
  The event only points at a receipt (`resource_url`); the check reads the
  receipts changed since `orders_checked_until`, which includes it. If a
  pass of the connection is already running, the event marks the
  connection first and the running pass's caller runs one more pass when
  it releases the lock, so the event is never lost. The mark is held in
  the API process's memory, which is why the API runs one process.
- `listing.deleted` for an active listing ccweb made (its `listing_id` is
  the listing's `external_id` on that platform): that listing ends
  `withdrawn`, noted "ended: deleted on Etsy", with `sync_state` `ok`,
  since there is nothing left on Etsy to tell. The item's other listings
  stay for sale. Not active, or not ccweb's: ignored.
- Everything else (`order.shipped`, `order.delivered`, `listing.created`,
  `listing.updated`, `inventory.*`, and types Etsy adds later):
  acknowledged and left. ccweb is the source of truth for price and
  quantity, and its own sends cause `listing.updated` and
  `inventory.updated`, so reacting to them would loop; shipping is done on
  Etsy.

Etsy retries a failed delivery (immediately, then after 5 s, 5 min, 30
min, 2 h, 5 h, 10 h and 10 h) and may deliver twice or out of order. Both
are harmless: the check is idempotent, and an ended listing is not ended
again. An event's body, its header values and the secret are never
logged or stored; a log line names at most the event's type.

## Console

- **Marketplaces** page (`/management/marketplaces`, Selling menu): per
  connected platform, its shop, signed-in state, last check and error,
  the choices its marketplace needs and the category per Type, each shown
  by the marketplace's own name for it and never by its id (a name not
  known says why: loading, not readable, or no longer offered), **Connect**, **Check now**, an **Enabled** switch, and
  **Needs attention** orders. Turning Enabled off while listings are
  still for sale there shows the refusal and offers **Turn off anyway**.
- **Offer dialog**: platforms become check boxes when the items can go to
  several (the store plus connected platforms); a hand-managed platform
  stays a single choice, as today. The price column shows the suggested
  price and what the owner keeps on each chosen platform.
- **Listings page**: a sync column (ok, pending, failed with the reason;
  ok with the reason on a listing ended because the marketplace refused it)
  and **Retry**; the item's other listings in its set are named on the
  row. Record sale stays hidden for connected platforms: ccweb records
  those.
- Every new field and control gets a help topic (CLAUDE.md).

## Returns and the EU

The Etsy shop is set up as a trader complying with EU returns: EU buyers
may withdraw within 14 days and are refunded the price and standard
shipping within 14 days of the request. Etsy requires a return policy on
every active physical listing; ccweb sends the one the owner chose on the
Marketplaces page and does not create policies. A marketplace return is
handled on the marketplace; the owner then records it in ccweb as today.

## Privacy

Marketplace sales add no personal data to ccweb: the buyer is the
platform's undisclosed buyer and the order number is the marketplace's.
The web store's own duties (a copy of a customer's data, its deletion, and
how long it is kept) are in
[customer-data-design.md](customer-data-design.md).

## eBay

`marketplaces/ebay.py`, over eBay's REST APIs for the US site. `EBAY_ENV`
picks the sandbox or the live eBay; the two never mix. Everything above holds
for eBay as for Etsy except as said here.

**Signing in.** OAuth 2 with the app's own secret (eBay documents no PKCE);
`redirect_uri` is the RuName, whose accept address in eBay's portal is
`https://<site domain>/api/marketplaces/ebay/callback`. Scopes: the base
scope, `sell.inventory`, `sell.account.readonly`,
`sell.fulfillment.readonly`, `commerce.identity.readonly`. The access token
lasts two hours; eBay does not replace the refresh token, so the owner
connects again when it runs out. Only `invalid_grant` marks the connection
signed out: a wrong app secret does not. Category calls use the app's own
token.

**A listing is known by its SKU**, `CCWEB` and the ccweb listing's id, kept as
`external_id`; `external_url` is the item's page. The SKU outlives an item
number, which changes when a listing is put up again, and makes a create safe
to repeat: a create whose answer was lost finds its offer by SKU and carries
on from it.

- **Create**: the photographs (Media API, as bytes), `createOrReplaceInventoryItem`,
  the ship-from location (`ccweb-<ZIP>`, made once), `createOffer`,
  `publishOffer`. Fixed price, good till cancelled, dollars. The description is
  the plain text escaped, with line breaks.
- **Refused before sending**: a title over 80 characters, no photograph. A year
  is not needed.
- **Condition**: read from eBay's condition policy for the category. A coin a
  grading service graded is Graded, with grader ("Other" where eBay does not
  list it), letter, number and certificate number; any other, the owner's own
  grade included, is Ungraded with one of eBay's four conditions, from its
  grade number. Every id is matched **by eBay's name for it at the time**:
  eBay's numbering is not kept in ccweb ([reference-data.md](../reference-data.md)).
  A coin with no grade, or a required fact ccweb lacks, is refused naming it;
  nothing is made up.
- **Item specifics**: those the category lists and ccweb knows (year, grade,
  certification, mint, metal, country, ...), in eBay's wording where it takes
  only its own. The token fineness of a coin with no precious metal
  (`TOKEN_FINENESS`) is not sent.
- **A refused create** deletes the inventory item and its offer. One whose
  answer never came deletes nothing, since the listing may be up.
- **Sold elsewhere**: quantity 0, which keeps the listing up, out of stock and
  out of search. Where eBay refuses 0, the listing is ended; stock coming back
  publishes the offer again and `external_url` becomes the new page.
- **Withdrawn**: `withdrawOffer`, then the offer is deleted and made again,
  unpublished. eBay can go on answering that an ended listing's offer is
  published; a resume would then change it, publish nothing and be told all
  went well. The fresh offer is always published anew.
- **Orders**: Fulfillment API, by last-modified time, at most two years back.
  Paid, partly and fully refunded orders are read; a canceled or fully refunded
  one counts as cancelled. Shipping and item price are after eBay's discounts,
  the tax is what eBay collects and remits, and the fee is eBay's own
  `totalMarketplaceFee`, recorded as the actual fee. The buyer is never read.
- **No events**: the order check alone finds eBay's sales.

**Account-deletion notices.** eBay switches on production keys only for an app
that answers them, or that declares it keeps no eBay data; ccweb keeps order
and item numbers, so it answers. `GET
/api/marketplaces/ebay/account-deletion?challenge_code=` returns the SHA-256 of
the code, `EBAY_VERIFICATION_TOKEN` and the address (503 with no token); `POST`
is acknowledged unread, since ccweb holds nothing about an eBay buyer.

## Whatnot

Whether a seller API exists is not yet known. If there is none, Whatnot stays
a hand-managed platform.

## Left to the builder

- Exact Etsy request and response field names, checked against Etsy's
  OpenAPI document; the `when_made` period table (check it against
  Etsy's document each New Year).
- The migration's numbering and the backfill of `end_reason`.
- How the Marketplaces page lays out its choices, following the console's
  existing pages.
- Fake Etsy and eBay servers for tests (`etsy_fake.py`, `ebay_fake.py`): no
  test calls a real marketplace.
