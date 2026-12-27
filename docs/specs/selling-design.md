# Selling: platforms, offers, sales lots and auctions

The business sells through its own web store and through outside platforms:

- marketplaces (eBay, Whatnot);
- live auction shows;
- auction houses (Heritage, HiBid), through an agent.

Those venues run the bidding and the checkout; this system never does. What
it does is keep the owner's side of the ledger straight:

- **where each coin is offered right now**: on which platform, at what
  price. No coin is ever offered in two places at once, or sold twice.
- **groups of coins sold as one thing** (sales lots), which fall back into
  their coins if they do not sell;
- **an auction's bookkeeping**: which lots are in it, consignment of coins to
  an auction house and their return, and settlement of results into orders;
- **what an outside sale actually brought in**: buyer, price, the platform's
  actual fees, and each coin's share of the money. Gain reporting is
  computed from these.

The owner and managers work it in the management console:

- the **Platforms** page (`/management/platforms`);
- **Offer for sale...** and **Group into lot...** on the coin and currency
  pages;
- the **Selling** menu group: **Listings**, **Lots**, **Auctions**,
  **Sales**, **Platforms** and **Spot prices**.

An order carries `subtotal_amount` (the lines), `shipping_amount` and
`tax_amount`, and `total_amount` is their sum
(`store-payments-messages-offers-design.md`, `app.order_totals`). A store
order shipped to an address is charged shipping and sales tax by the shop's
settings, and priced again when its lines or address change. An order on an
outside platform, one with no address, and one from before the parts
existed carry the whole total as subtotal, with no shipping or tax (an
older order that has an address is priced as above once its lines or
address change). The
selling report's gross stays the items' prices.

The orders a sale produces appear on the **Sales** page
(`/management/sales`, `order-on-behalf-design.md`). The public shop sees
only web-store, fixed-price, active listings.

## Rules

| Question | Rule |
|---|---|
| "Resellers" | The **platforms we sell through** (web store, eBay, Whatnot, auction houses selling through an agent), not dealers who buy from us. |
| One item on several platforms at once | **Only the web store and the connected platforms** (Etsy, eBay), at one price: at most one active offer per item *per platform*, enforced by the database (`uq_offer_claim_active_venue`). A platform ccweb is not connected to keeps the one-place rule: the item is offered nowhere else, and its store listing is paused. [marketplace-listings-design.md](marketplace-listings-design.md) has the rules. |
| Outside sales | On a hand-managed platform, **entered by hand**, from the platform's own record of the sale. On a connected platform, **recorded by ccweb** from the marketplace's orders, which ends the item's listings everywhere. |
| Buyers on outside platforms | **Customer records marked by platform** (`whatnot:coinfan88`); one "undisclosed buyer" per platform that does not name buyers. |
| Fees | **Defaults per platform for estimates; actual fees recorded per sale.** The actuals are what count for tax. |
| An auction lot that does not sell | Its items **go back into the store** if they were there before, at their old price; otherwise to `held`. |
| Consignment custody | **A storage location** ("Consigned: Heritage"), through the ordinary location history. |
| Where platforms live | **`sales_venue`, with an optional link to `vendor`**, so eBay is one partner whether buying or selling. |
| Grouping items for sale | A **sales lot**: a temporary group offered as one thing, which **dissolves back into its items** if it does not sell. |
| A web-store item sold in person | **An order on the customer's behalf**, from the Sales page. Record sale refuses store listings: it would be a second way to sell a shop item, past the cart and checkout. |

Alternatives rejected:

- *Renaming `vendor` to a partner table with both roles.* It renames a table
  used by purchases, receiving, search and tests, for no gain.
- *A platform list with no link to `vendor`.* eBay, Whatnot and HiBid would
  exist twice, spelled differently.
- *A parallel "offering" table beside `listing`.* Checkout, the public
  catalog, sale snapshots and the for-sale warning all read `listing`;
  widening it keeps them working.
- *A sales lot as an inventory item.* It would be counted in inventory and
  cost basis beside its own members.
- *Cross-listing with manual delisting.* The first sale wins, and the second
  platform sells it again.

## Three kinds of lot

| Term | Direction | Lifetime | Relationship |
|---|---|---|---|
| **Purchase lot** | how it came in | permanent; decomposed by splitting | `inventory_item.parent_item_id` |
| **Sales lot** | how it goes out | while offered; then sold or dissolved | `sales_lot_item` |
| **Auction lot** | a sales lot in an auction | the auction | `auction_lot`, detail of a lot's auction listing |

An item can be in one purchase lot and one open sales lot at once, and the
two say nothing about each other. A single item offered at auction is a
sales lot of one.

## How things move

- **Offer** an item or lot (platform, format, price, public text, external
  id).
  - Refused if any affected item:
    - is deleted, split, or not `received`;
    - is already sold (`sold`, `shipped`, `delivered`) or held by an
      unshipped order;
    - is a member of an offered lot;
    - is on offer on a hand-managed platform ("end it first"), or is
      offered on one while active on a connected platform;
    - is already on offer on the platform asked for.
  - Also refused if the platform is retired.
  - An active **store** listing of an affected item is **paused**, with
    `paused_by_listing_id` set. The exception: offering an item on the store
    while it is already there is refused.
  - The new listing and its claims are `active`; items become `listed`; a
    lot becomes `offered`.
  - A batch is all or nothing. It lists every refused item with its reason,
    and refuses an item named twice.
- **Edit** a listing: price, public title and description, external id.
  - A web-store lot's title cannot be blanked: it is the only name a buyer
    sees.
  - Once a listing has ended, only its external id may change (through the
    API; the console edits active rows only). Its terms are part of the
    sale's record.
- **End** a listing.
  - The listing becomes `ended`, and its claims `released`.
  - Store listings it paused **resume**.
  - A lot listing's lot **dissolves** with its last listing (members released).
  - Items nothing else offers go back to `held`.
  - Ending an ended listing changes nothing.
  - A listing that is a lot of an auction is refused: it ends only through
    its auction.
  - A listing whose stock an unshipped, uncanceled order still holds is
    refused, naming the order. Ending it would leave nothing to return that
    stock to, so the order could never be canceled. Ship or cancel the order
    first.
- **Record a sale** on an outside listing.
  - It makes one order on that platform: buyer, price, `external_order_id`,
    fee lines, shares, snapshot. The buyer is matched case-insensitively, or
    created; a blank buyer is the platform's undisclosed buyer.
  - The listing ends **sold**: claims released, the lot `sold`, members'
    paused store listings **ended** rather than resumed, items `sold`.
  - Refused for a store listing, and for a listing that is a lot of an
    auction, which sells through settlement.
- **Add to an auction** (`draft` or `scheduled`).
  - Offers the lot, or wraps one item in a new lot of one titled by the
    item's source title, with `format = auction`. Creates its `auction_lot`.
  - Same refusals and pausing as Offer.
- **Remove from an auction** (`draft`, `scheduled` or `consigned`).
  - Ends the listing as for End, and deletes the `auction_lot` row.
  - If the house holds coins, they return to the chosen location first.
- **Schedule**: `draft` → `scheduled`.
- **Mark consigned** (auction houses only, from `scheduled`).
  - Sets `consigned_on`, and status `consigned`.
  - Every member moves to the house's consigned location.
- **Close** (from `scheduled` or `consigned`).
  - Status `closed`; lot results may now be entered.
  - A `draft` auction is canceled, not closed.
- **Cancel** (any status but `settled` or `canceled`).
  - Removes every lot as above, in lot id order.
  - Consigned coins return to the chosen location, and `consigned_on` is
    cleared.
  - Status `canceled`.
- **Settle** (from `closed`), in one transaction.
  - **Sold** lots: one order per buyer, holding that buyer's lots, with that
    buyer's fees and the shares, as Record a sale. Usernames are compared
    case-insensitively, and the first spelling is kept.
  - Every buyer's order carries the auction's sale number as
    `external_order_id`. The house's statement is reconciled against it.
  - **Unsold / withdrawn** lots: coins return from the house first if it
    holds them. Then, as End: the lot dissolved, paused store listings
    resume at their old price, other members `held`.
  - `consigned_on` cleared, status `settled`.

**Custody is `consigned_on is not None`, not the status.** `close` accepts a
`consigned` auction and keeps the date. So a `closed` auction may still have
coins at the house.

- `remove_lot` and `cancel` then require a location to return the coins to.
- `settle` requires one when any lot is coming back.
- `cancel` and `settle` clear the date once every coin is back. Removing one
  lot never does.

The console asks for that location with the storage-location picker
(`LocationSelect.jsx`). Its "+ Add a location..." records one not yet on
file.

**Removing a lot deletes its `auction_lot` row**, so its `lot_number` is free
again at once. Lot numbers and reserves stay editable until the auction
closes.

- A removed lot leaves no auction-side record. If its coins were consigned,
  their `location_history` is the only trace.
- An ended auction-format listing may have no `auction_lot` row.
- A lot pulled *after* the sale closed is the settlement result `withdrawn`,
  recorded on a row settlement keeps. That is why `remove_lot` refuses a
  `closed` auction.

An auction-format listing need not belong to an auction. The Offer dialog
can put a coin on eBay by auction directly, and it is ended and sold like
any other outside listing.

## Data model

### Reference vocabularies

- **`sales_venue_kind`**:
  - `own_store`;
  - `marketplace` (fixed price on eBay, Whatnot);
  - `live_auction` (eBay Live, Whatnot shows);
  - `auction_house` (Heritage, HiBid through an agent).
- **`sales_fee_kind`**: `commission`, `processing`, `listing`,
  `shipping_label`, `promotion`, `other`.

Both are small, closed vocabularies the product defines. So the baseline
migration (`backend/alembic/baseline.sql`) seeds them with `INSERT`s. The
only other rows it inserts are the own-store `sales_venue` and the six
`strike_type` rows.

**`storage_location_kind.consigned`** is a row in
`backend/data/reference/operations.json`, loaded by
`python -m app.seeding load`. Marking an auction consigned on a database
without it fails, with a message naming that command.

### `sales_venue` -- the platforms

Platforms are installation data, not shipped: another installation has
different accounts. Only the web store is created by the migration. The
rest are entered on the Platforms page.

| Column | Notes |
|---|---|
| `id`, `code`, `name` | `code` unique and immutable |
| `sales_venue_kind_id` | FK, not null |
| `is_own_store` | true on the web store only; `uq_sales_venue_own_store` allows one |
| `vendor_id` | FK `vendor`, nullable, **unique**: at most one platform per purchase source |
| `account_handle` | the owner's username or seller id there |
| `listing_url_template` | e.g. `https://www.ebay.com/itm/{external_id}` |
| `commission_rate`, `processing_rate` | `numeric(6,4)`, nullable, a fraction between 0 and 1 |
| `processing_fixed`, `listing_fee` | `numeric(12,2)`, nullable, not negative |
| `terms_as_of` | when the defaults were read; shown on the Platforms page |
| `notes`, `is_active`, `version`, timestamps | retired, never deleted |

The web store is protected:

- its kind cannot change;
- it cannot be retired;
- no other platform can be given the `own_store` kind.

**No fee figures are seeded**: terms change and differ by account.

Estimated fees for a price `p`: `p * commission_rate + p * processing_rate +
processing_fixed + listing_fee`, with nulls as zero. They are shown to staff
only, and never stored on a sale.

### `listing` -- one offer of one thing on one platform

| Column | Meaning |
|---|---|
| `sales_venue_id` | FK, not null |
| `format` | `fixed_price` \| `auction` |
| `status` | `active` \| `paused` \| `ended` |
| `is_active` | `GENERATED ALWAYS AS (status = 'active') STORED`, read by `ix_listing_active` and the `public_catalog` view; nothing writes it |
| `inventory_item_id` / `sales_lot_id` | nullable FKs; `ck_listing_item_xor_lot` requires **exactly one** |
| `paused_by_listing_id` | FK `listing`: the offer this store listing is paused for, and so which ending resumes it |
| `external_id`, `external_url` | the platform's id and page. Nothing writes `external_url`, so the page shown is always derived from the platform's URL template and `external_id` |
| `price` | what is asked; for an auction listing, the **starting bid** (0 if none) |
| `buy_now_price` | an auction's Buy It Now, which ends it at once: above the starting bid, and only on a platform marked `supports_buy_now`. Null when it is bid-only |
| `minimum_offer` | a fixed-price listing's floor: the lowest offer that will be accepted, below `price`, which may be set high to invite offers. Null when there is none |
| `quantity_available` | an offer opens at 1: an item is one record with one cost, and gain reporting counts that cost against every order line's share, so several units of one item would count it several times. Never above 1 on a lot listing (`ck_listing_lot_quantity_one`) |
| `title`, `description` | the public wording of the offer |
| `listed_at`, `ended_at` | when it opened and ended |

The shop and checkout accept only listings that are `own_store`,
`fixed_price` and `active`. `offering_writes.sellable_in_shop` and
`shop_listing_filters` are that rule's one home. A re-offer is always a
**new** listing row.

**`listing_status_history`** mirrors `item_status_history`. It holds the
opening row and every pause, resumption and ending, written by
`offering_writes` in the same flush. Each row has a note ("offered", "sold",
"withdrawn", "paused for listing #12", "unsold at auction #3"), because
status alone cannot tell a sale from a withdrawal.

### `sales_lot` and `sales_lot_item`

- **`sales_lot`** has:
  - `title`, `description`: the working name and text, shown in the office.
    The shop shows the listing's own wording.
  - `status`: `assembling` → `offered` → `sold` | `dissolved`.
  - `version`.
- **`sales_lot_item`**: `sales_lot_id`, `inventory_item_id`, `released_at`.
  - The partial unique index `uq_sales_lot_item_open` on
    `inventory_item_id` where `released_at IS NULL` keeps an item in at
    most one open lot.
  - `released_at` is set only when the lot is sold or dissolved. A member
    dropped during assembly is deleted.
- Wording and membership are editable, and the lot deletable, only while
  `assembling`.
  - Once offered, the lot is frozen: the buyer is looking at that exact
    group.
  - A member of an offered lot cannot be offered on its own anywhere
    (`offering_writes._refuse_grouped`), and cannot be split. The owner ends
    the lot's offer first.
  - A dissolved lot never comes back. Re-offering its coins starts a new
    lot. A lot its marketplaces refused, never seen by a buyer, returns to
    `assembling` instead.
- A lot has its own asking price, formatted sales description, year and
  photographs (`sales_lot_image`): its pieces' own, or ones added to it. A
  piece taken out takes its photographs along. Its cost is its pieces' costs,
  summed when read and never stored.
- A lot is offered on several platforms together, as an item is
  ([marketplace-listings-design.md](marketplace-listings-design.md#sales-lots)).
- An item cannot join a lot while it is on an item listing with
  `quantity_available > 1`, or while an unshipped order holds units of it:
  a claim covers a whole item. The same refusals as Offer apply (deleted,
  split, not received, already sold).

### `offer_claim` -- the one-active-offer-per-platform rule

`offer_claim(inventory_item_id, listing_id, sales_venue_id, state)`, with
`state` in `active` | `paused` | `released`.

- An item listing has one claim; a lot listing has one per member.
- **Partial unique index `uq_offer_claim_active_venue` on
  `(inventory_item_id, sales_venue_id)` where `state = 'active'`.** This is
  the database guarantee that no item is offered twice on one platform;
  `offering_writes` keeps a hand-managed platform apart from every other. It lives here, not on `listing`, because a lot listing
  offers several items. An offer that loses a race to it is answered 409
  "was offered somewhere else a moment ago".
- Claims are written only by `offering_writes`, in the same transaction as
  the listing each mirrors. A claim's state always equals its listing's
  status (`ended` → `released`).

### `auction` and `auction_lot`

- **`auction`** has:
  - `sales_venue_id`: `live_auction`, `auction_house`, or `marketplace` for
    a single timed eBay auction;
  - `title`, `external_id` (sale number), `starts_at`, `ends_at`;
  - `status`: `draft` → `scheduled` → [`consigned`] → `closed` →
    `settled`, or `canceled`;
  - `consigned_on`, `notes`, `version`.

  `consigned` applies only to auction houses: an eBay or Whatnot auction
  never leaves the premises.
- **`auction_lot`** is one row per auction listing (`listing_id` unique). It
  has `auction_id`, `lot_number` (text, unique within the auction),
  `reserve`, `result` (`sold` | `unsold` | `withdrawn`, null until settled),
  `hammer_price` and `buyer_customer_id`. Its listing offers a sales lot and
  has `format = auction`.

### Sales

- **`sales_order`** carries `sales_venue_id` (not null) and
  `external_order_id`.
- **`sales_order_fee`**: `sales_order_id`, `sales_fee_kind_id`, `amount`,
  `note`. These are actual fees, as the platform's statement shows them.
  Net payout is `total_amount - sum(fees)`, computed, never stored.
- **`sales_order_item_share`**: `sales_order_item_id`, `inventory_item_id`,
  `amount`, `fee_amount`.
  - Every line is divided among the items it carried -- one row for an item
    listing, one per member for a lot -- with `app/allocation.py`. So shares
    sum to the line to the cent.
  - `amount` is weighted by each item's `total_cost` (equally when every
    cost is zero).
  - An order's fees are divided once across every item on every line: by
    cost or, when `equal_shares` is asked for, equally.
  - **Every line gets shares, a single-item store sale included.** This
    table is the one permanent answer to "which items did this order
    carry". `sale_state` and gain reporting
    ([`sl_sales`](reporting-design.md#selling----what-is-on-offer-and-what-has-sold))
    depend on it.
- **Sale snapshots** (`app/sale_snapshot.py`) have two shapes, by
  `snapshot_version`:

  | Version | Keys |
  |---|---|
  | **1** | `item` and `listing` |
  | **2** | `listing`, plus **either** `item` (as version 1) **or** `lot` and `items` |

  Never both. `lot` is id, title and description. `items` is the per-item
  detail, one per member, in item id order. Snapshots are never rewritten,
  so a reader asks for `lot` and branches. The lot half is the whole record
  of which coins the group held, since selling a lot releases every
  membership.
- **Order status on an outside sale**:
  - `marketplace` and `live_auction` sales are created `paid` (the owner
    ships from the Sales page);
  - `auction_house` sales are created `delivered` (the house ships).

  `sales_writes._STATUS_BY_VENUE_KIND` has no `own_store` key. So a store
  sale cannot be recorded this way, even past the explicit refusal.

### Buyers

`customer` carries `sales_venue_id` and `venue_username`.

- Where the username is set, it is unique per platform, case-insensitively
  (`uq_customer_venue_username`).
- Each platform has one **undisclosed buyer** (username null,
  `uq_customer_venue_undisclosed`), shown as "Undisclosed buyer (Heritage)".
- The customer record keeps the spelling the owner typed.
- A store customer has neither column.

### Consignment custody

Each auction-house platform has a `consigned` storage location
(`institution` = the platform's name, no identifier). It is created on first
use with an upsert, so two first consignments racing read one row. Items
move there and back only through `lifecycle_writes.set_location`, noted with
the auction. Storage locations are never shown to customers.

## Who writes what

| Module | Sole writer of |
|---|---|
| `offering_writes` | `listing.status`, `listing_status_history`, `offer_claim`, `sales_lot.status`, `sales_lot_item.released_at`, and the `inventory_item.disposition` changes these cause |
| `lot_writes` | assembling a lot: create, edit, delete, add and remove members |
| `order_writes` | `sales_order` (placing and revising), its lines, stock, share rows with their `amount`, and `sales_order_change` |
| `sales_writes` | `sales_order_fee` and the `fee_amount` half of shares; orchestrates a sale through `order_writes.place_order` and `offering_writes.end_offer(sold=True)` |
| `auctions` | auction transitions, which `auction_lot` rows exist, and the consigned `storage_location` |

Some fields are written by the routers themselves:

- `routers.auctions` creates a `draft` auction, and edits its wording and
  dates, and a lot's number and reserve (after
  `auctions.refuse_unless_lot_editable`). These fields have no consequence
  for the writers above.
- `routers.orders.update_order_status` writes
  `sales_order.sales_order_status_id` itself.
  `order_writes.record_status_change` records the change row beside it, and
  `order_writes.return_stock` puts the stock back when the change cancels or
  refunds an unshipped order.

`sales_writes` has one implementation with two doors:

- `record_sale`: one listing; the Listings page's Record sale.
- `record_sale_lines`: several listings on one order; auction settlement,
  one call per buyer, because an auction house bills per buyer, not per lot.

Shop checkout calls `order_writes.place_order` directly and never touches
either.

**Concurrency.**

- Every multi-row write takes its locks through
  `offering_writes.lock_for_sale` -- lot rows, then items, then listings --
  after any `auction` or `sales_order` row above them
  (`lock-order-design.md`).
- The `offer_claim` partial unique index is the backstop if two requests
  still race.
- Platform, listing, lot, auction and order details are optimistic
  (`version`, 409 on mismatch).
- An auction lot's number and reserve have no version of their own. Their
  PATCH carries the auction's `version`, and a lot edit moves it.
- Checkout refuses a listing that is not `active`. So a store listing paused
  while in a cart cannot be bought.

**The for-sale warning** (`app.sale_state`) counts active *and* paused
listings, and open orders through shares. So an item in an unsettled auction
or an offered lot warns like a listed one (`for-sale-guards-design.md`).

## Console

All pages use the console's patterns: modal dialogs, Alt-key accelerators,
and the version token sent back on save. Cost basis, value, fees and margin
are staff-only.

1. **Platforms** (`/management/platforms`): add, edit, retire. The fields
   are name, kind, purchase source, account handle, URL template with an
   example link, and default fees with their as-of date. The purchase
   source is a `vendor` picker whose "+ Add a vendor..." makes one not yet
   recorded. The store's kind is fixed.
2. **Offer from inventory.** The coin and currency pages' bulk bar has
   **Offer for sale...** and **Group into lot...**. Group into lot makes the
   selection a new lot, or adds it to an assembling one.
   - The offer dialog takes platform and format. The web store takes Fixed
     price only, which is said on pressing Offer.
   - Then, per item: price, public title (suggested by
     `GET /api/offers/titles`) and description, and external id. Each row
     shows cost basis, value, estimated fees and net, and margin.
   - **Fill blank prices** sets each price not yet typed to the lowest that
     leaves the margin entered beside it (20% to begin with), after the
     chosen platform's fees and the item's cost. It uses `priceForMargin`
     in `platform-rates.js`, the inverse of the margin the row shows. A
     typed price is never replaced. An item with no cost recorded is left
     blank and counted.
   - The **item editor** has an **Offers** panel beside its sales history.
     It shows current and past listings, lot memberships included, with
     Offer and End.
3. **Listings** (`/management/listings`): every listing, filterable by
   platform, format and status.
   - **Edit** on active rows: price, public text, external id.
   - **End** on any row not yet ended.
   - **Record sale...** on active non-store rows. It takes the buyer (by
     platform username, or undisclosed), sale price, order number, and
     actual fees by kind, and shows net and margin before confirming.
   - A paused row names the listing it is paused for.
4. **Lots** (`/management/lots`):
   - **New lot...**.
   - Each assembling lot, with its members and a remove for each, its
     running cost basis and value, **Offer for sale...**, **Edit
     wording...** (title and description) and **Discard...**. Coins go in
     from the coin and currency pages' **Group into lot...**, not from here.
   - An assembling lot enters an auction from the Auctions page's **Add
     lot...**.
   - History of offered, sold and dissolved lots, newest page first. A
     dissolved one has **Re-offer as a lot**, which pre-fills a new
     assembling lot.
5. **Auctions** (`/management/auctions`): a list by platform, title, status
   and lot count.
   - Detail: platform, sale number, dates, status; **Schedule**, **Mark
     consigned...**, **Close**, **Cancel...**.
   - A lot table with editable lot numbers and reserves, and **Add lot...**
     (an assembling lot, or one item as a lot of one).
   - The settlement grid takes each lot's result, hammer price and buyer,
     and the fees per buyer order. For an auction house it also takes the
     location to return unsold and withdrawn items to, required when the
     house holds coins. It shows gross, fees, net and cost-basis totals.
   - **Settle** applies it all. A refused grid marks every offending lot at
     once.

## API

Admin-only unless noted. The console's calls live in `management/api.js`.

| Endpoint | Purpose |
|---|---|
| `GET/POST /api/sales-venues`, `PATCH /api/sales-venues/{code}` | platforms; the list puts the store first and includes retired ones |
| `GET /api/offers/titles?item_ids=...` | suggested public titles for items about to be offered |
| `POST /api/offers` | offer one or many items (`items`), or one lot (`lot_id`); all or nothing |
| `GET /api/listings` | listings by `venue`, `format`, `status` (default active and paused; `all` adds ended), `item_id` (lot memberships and ended offers included) and `ids` (repeated, `?ids=1&ids=2`: those listings in any status unless `status` is given); paged (`limit` ≤ 1000, default 200; `offset`), the body a JSON array and the match count in the `X-Total-Count` header |
| `PATCH /api/listings/{id}` | price, title, description, external id; `version` |
| `POST /api/listings/{id}/end` | end (withdraw) |
| `POST /api/listings/{id}/sale` | record an outside sale: price, buyer username, order number, fees, `equal_shares` |
| `GET/POST /api/sales-lots`, `GET/PATCH/DELETE /api/sales-lots/{id}` | lots; `PATCH` changes wording and membership (`add_item_ids`, `remove_item_ids`) together while assembling; the list is paged (`limit` ≤ 500, default 200; `offset`; `total`) and filterable by `status` |
| `GET/POST /api/auctions`, `PATCH /api/auctions/{id}` | auctions; the list filters by `venue` and `status` and is paged (`limit` ≤ 1000, default 200; `offset`; the match count in the `X-Total-Count` header); `PATCH` never changes platform or status |
| `POST /api/auctions/{id}/lots`, `PATCH`/`DELETE .../lots/{lot_id}` | add, renumber or re-reserve (`version`: the auction's), remove (`returned_to_location_id` as a query parameter) |
| `POST /api/auctions/{id}/{schedule\|consign\|close\|cancel\|settle}` | transitions; `consign` takes `on_date`, `cancel` and `settle` take `returned_to_location_id` |

`GET /api/catalog` (public) returns a store lot as one entry, whose members
carry their public descriptions. The catalog has no write endpoints.

**Errors.**

- **409** for conflicts with other work. It names what is in the way, or
  reports a stale version.
- **422** for bad input:
  - an unknown platform, format or fee kind;
  - an empty lot;
  - a negative or sub-cent amount;
  - a quantity above 1 on any offer;
  - a store lot offered with no title, or edited to none;
  - an auction on the web store (an auction created there, or an offer in
    the auction format).

Refusal bodies:

- an offer refusal answers `{detail, refused: [{item_code, reason}]}`;
- refusals from `sales_writes` and `auctions` answer `{detail, refused: [{reason,
  lot_number}]}`.

Settle refuses an auction that is not `closed`, on that alone. On a closed
one it reports every problem at once:

- a lot with no result, or two;
- a sold lot with no hammer price, or with no buyer -- except at an auction
  house, where a blank buyer is the undisclosed buyer;
- a price on a lot that did not sell;
- fees given twice, or for someone who bought nothing;
- coins with nowhere to return to.

It answers 422 only when every problem is a bad amount, and 409 otherwise.

## Invariants checked after every test

`backend/tests/conftest.py`'s autouse fixture runs five checks after every
test that has a database session. The cleanup of `tests/test_offer_races.py`
and `tests/test_settlement_race.py` calls them by hand
(`check_all_invariants`); `tests/test_order_revision_race.py` does not.

| Rule | Check | Raises |
|---|---|---|
| A claim's state equals its listing's status | `check_claim_invariant` | `ClaimInvariantViolation` |
| An open lot membership implies its lot is `assembling` or `offered` | `check_lot_invariant` | `LotInvariantViolation` |
| A held claim implies its item is `listed` or already sold away | `check_disposition_invariant` | `DispositionInvariantViolation` |
| A listing's latest history row names its current status | `check_listing_history_invariant` | `HistoryInvariantViolation` |
| An auction agrees with its lots, and each lot with its listing | `check_auction_invariant` | `AuctionInvariantViolation` |

The auction rules:

- from `draft` through `closed`, no lot has a result, and every lot's
  listing is `active`;
- once `settled`, every lot has a result and an `ended` listing;
- a `canceled` auction has no lots;
- a `sold` lot has a hammer price and a buyer, and any other lot has
  neither;
- a lot details an auction-format listing;
- `consigned_on` is set on every `consigned` auction, may be set on a
  `closed` one, and is set on no other.

**Five exception types, and the separation is load-bearing.** A few tests
build deliberately inconsistent claim scaffolding. They carry the
`claim_invariant_waiver` marker, which absorbs any `ClaimInvariantViolation`.
Had another rule raised that type, or been folded into the claim check,
those tests would be silently exempt from it too. So:

- only the claim half consults that waiver;
- the auction check has its own `auction_invariant_waiver`;
- both waivers require a `reason=`, and fail when they stop biting;
- each `xfail(strict=True, raises=...)` proof in
  `tests/test_claim_invariant.py` narrows on its own type.

Each rule is **one direction only**:

- An `assembling` lot need not have members: lots are built a coin at a
  time.
- A `listed` item need not have a claim: `build_listing` makes claimless
  listings.
- The disposition check allows `offering_writes.SOLD_AWAY`. A checkout that
  takes the last unit marks the item `sold` while its store listing stays
  active.

## Other tests

- **Races** run on real threads behind a barrier, a session each
  (`TestClient` serializes requests and cannot show a race):
  `tests/test_offer_races.py`, `tests/test_settlement_race.py`,
  `tests/test_order_revision_race.py`.
- **Settlement** (`tests/test_auction_settlement.py`):
  - shares sum to the line to the cent;
  - resumed store listings keep their price;
  - a settlement run without autoflush leaves each returned coin at the
    chosen location, with the move out to the house and the move back both
    in its location history;
  - a sold lot's paused store listings end rather than resume;
  - a failure part way leaves nothing written.
- **Migrations**: `test_migrations_match_models` and
  `test_the_baseline_views_and_functions_are_the_apps`.
- **Shop boundary**: the public catalog never exposes cost, storage
  location or non-store listings; the bundle-isolation check stays green.

## Known limits

- **An unshipped order holding an ended listing cannot be canceled or
  refunded.** This is an outside sale, or a lot bought in the shop. There is
  nothing to return the stock to.
  - Once shipped it can be canceled (no stock moves), which is how a refund
    is recorded.
  - The Sales page disables both options where the server would refuse them
    (`listing_ended`).
  - End refuses a listing while such an order holds its stock. So ending a
    listing by hand never strands an order this way.
- **A recorded outside sale's quantities cannot change.** Raising a line
  needs a store listing on sale. Lowering one hands stock back to a listing
  that ended with the sale. Both are refused. Its prices, customer and notes
  can still be revised. There is no console path that re-opens such a sale.
- **Ending a lot's offer dissolves the lot.** There is no "withdraw but keep
  the group". It is also the only way to sell one of its coins on its own.
- **A lot listing's `piece_count` is the sum of its members'**, since a
  member may itself be several pieces (a roll, a mint set).
- **No equal-shares control in the console.** `record_sale` takes
  `equal_shares`; the Record sale dialog always sends `false`.
- **The console offers End and Record sale on an auction lot's listing.**
  The server refuses them with a message pointing at the auction.
- **A lot's snapshot costs one `item_detail` per member inside checkout's
  lock window.** That is harmless for two- or three-coin lots. A very large
  lot would hold its locks while the snapshot is built.
- **`SettlementInputInvalid` (422) is unreachable through the settle
  endpoint.** The request schema already refuses negative or sub-cent money.
  It guards callers that bypass the schema.
- **`order_writes._refuse` rolls back the whole session**, even inside
  `auctions.settle`'s savepoint. It errs safe, and is unreached: settlement
  always passes a `venue` and asks for exactly the quantity each lot listing
  offers.

## Not built

- Importing platform sales reports (the Whatnot CSV, an eBay export) into
  the same order, fee and customer rows.
- A tax-return form of realized gain
  ([Out of scope](reporting-design.md#out-of-scope) in the reports).
- Customers registering interest in an item held by an auction; this needs
  email.
- Pushing listings to eBay or Whatnot through their APIs. Offers on them
  record what the owner listed by hand. Etsy is connected
  ([marketplace-listings-design.md](marketplace-listings-design.md)).
- Sales tax on outside sales. Marketplaces collect it as facilitators, so it
  is not part of the recorded total.
- Price suggestions from a valuation feed.
