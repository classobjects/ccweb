# Item pricing and grading population

*2026-12-13*

Small additions that let the owner record what an item should sell for, how
each listing is priced, and how scarce a graded note is.

## Intent

- The owner's early values are probably inflated. The owner wants to revise
  them over time from the item editor.
- A listing can carry up to four prices, each with its own job:
  - the **listing price**: what is asked;
  - a **Buy It Now** price: ends an auction at once;
  - a **minimum offer**: the lowest offer that will be accepted, so offers can
    be judged automatically;
  - a **discount price**: a sale in the store, for a set run of days.
  A listing price may be set above what the owner expects, to invite offers.
  A Buy It Now may be set high for the same reason.
- A search typed while the Coins or Currency page is still answering its first
  query showed an empty table, read as "nothing found". The page must show
  that it is still searching.
- PMG prints, for every cert, how many notes it has graded at that grade and
  how many higher. These figures say how scarce a note is, and they change as
  PMG grades more notes.

## Decisions

### Target price

- **The target price is `inventory_item.numismatic_value`.** No new column.
  The item editor shows it as **Target price**, editable. The reports keep
  using it as the reported value of a numismatic or manual item.
- Its history is the existing field-change log (`field_changes.py` already
  tracks `numismatic_value`). Nothing new is stored.

### Listing prices

`listing.price` keeps its meaning. On a fixed-price listing it is the listing
price asked. On an auction listing it is the starting bid. Two columns are
added, both `numeric(12,2)` and nullable:

| Column | Fixed-price listing | Auction listing |
|---|---|---|
| `buy_now_price` | never set | optional; empty means bid-only; above `price` |
| `minimum_offer` | optional; below `price` | never set (eBay takes no offers on an auction) |

- **Database checks:**
  - `ck_listing_buy_now_price`: `buy_now_price IS NULL OR (format = 'auction' AND buy_now_price > price)`
  - `ck_listing_minimum_offer`: `minimum_offer IS NULL OR (format = 'fixed_price' AND minimum_offer >= 0 AND minimum_offer < price)`

  The API checks the same rules first and answers a 422 with a plain message,
  so neither check is ever the one that refuses a request.
- **New `sales_venue.supports_buy_now`**, boolean, not null, default false. It
  is set on the Platforms page. A Buy It Now price is refused on a platform
  without it. Platforms are the owner's own records, not seeded, so every
  one starts false and the owner ticks it where it is true (eBay).
- **`sales_venue.supports_offers`**, boolean, not null, default false, ticked
  the same way: whether a buyer can make an offer on that platform. A recorded
  term only; ccweb's own Make an offer stays store-only.
- **Where the prices are typed:**
  - In the offer dialog, an Auction offer on a Buy It Now platform adds a
    **Buy It Now** column, and the Price column is headed **Starting bid**.
  - A fixed-price offer adds a **Minimum offer** column.
  - The Listings edit window carries the same fields for its listing's format.
  - The Listings page and the item's Offers panel show both prices where they
    are set.
- An ended listing's prices are frozen, as its price is today.
- The store's **Make an Offer** is a separate design that comes next. It will
  judge offers against `minimum_offer` and email the owner when one arrives.

### Discounted price

A fixed-price listing in the owner's own store may be put on sale for a
while, without changing its price.

- **Three nullable columns on `listing`:** `discount_price` `numeric(12,2)`,
  `discount_starts` and `discount_ends`, both `date`. The dates are whole
  days in the local zone (`TIME_ZONE`, Eastern), both inclusive. Either
  date may be empty: no start means on sale now, no end means until it is
  taken off.
- **Rules**, in `app.listing_prices` first (a 422 in words) and in the
  database as `ck_listing_discount`, except the store rule, which no row
  check can see:
  - only on a fixed-price listing, and only in the owner's store
    (`sales_venue.is_own_store`); other platforms run their own sales;
  - `0 < discount_price < price`;
  - a date without a discount price is refused;
  - `discount_starts <= discount_ends` when both are set;
  - a minimum offer must be below the discount price too, so it is below
    whatever price is in effect.
- **The price in effect** is worked out whenever a listing is read
  (`listing_prices.price_in_effect`): the discount price on the days it
  runs, the listing price otherwise. No job runs at midnight. Its state,
  for the console, is **scheduled**, **on sale** or **ended**.
- **The store** sells at the price in effect. On sale, the catalog card and
  the item page show the listing price struck through, the discount price,
  the percent off (whole percent, rounded down) and, when there is one,
  the last day ("Sale ends Dec 31"). The public catalog's `price` is the
  price in effect. `regular_price` and `sale_ends` are filled only while a
  sale runs.
- **Checkout and the quote** charge the price in effect, read under the row
  lock. A sale that ends while a buyer checks out is caught by the existing
  refusal of a price that differs from the one the buyer was shown.
- **Offers** (the store's Make an Offer, when built): an offer at or above
  the price in effect is a purchase at that price.
- **The console:**
  - the offer dialog, for a fixed-price offer in the store, takes
    **Discount price**, **Sale starts** and **Sale ends**;
  - the Listings edit window takes them too;
  - the Listings page and the item's Offers panel show the discount and its
    state.
  - An ended listing's discount is frozen with its other prices. A sale
    that has run its course can be cleared or replaced on a listing that
    is still on offer.

### Searching, shown

- Measured on classobjects (2026-12-10): a serial search, in the Serial box or
  the main Search box, finds its note even half a second after the page
  opens. A warm search answers in 0.1 to 0.2 seconds. The page already
  discards a stale answer (`useInventorySearch`). So the failure is a slow
  first answer on a cold server, shown as an empty table.
- While a search is outstanding, the results area says **Searching...** in
  place of the table, or above the previous results while a new query is
  out. It is announced to screen readers (`role="status"`).
- Inputs stay live while searching. A newer search replaces the outstanding
  one, so blocking them would only slow the owner down. This differs from the
  owner's first suggestion, and the reason is given to the owner.

### PMG population

- **New columns on `item_certification`:** `pop_at_grade` and `pop_higher`
  (integers, can be null, never negative) and `pop_as_of` (a date, can be null).
  A count without its date cannot be trusted later.
- They belong on the cert, not the item. They describe one service's grade,
  and a regrade or crossover is a new cert row.
- The owner types them in from the cert page. The software fetches nothing.
  This is the rule in `docs/reference-data.md`: a figure recorded for one's
  own piece is the owner's, and no population data ships.
- They are edited in a small panel under the certificate field in the item
  editor, one row per certificate number in the form. A saved certificate's
  row has its own Save. A number just typed shows its row at once; its counts
  are held and recorded right after the item's Save makes the certificate,
  and a failure is reported with the rest of that Save. With a grading
  service and no number, the panel asks for the number. They get their own
  endpoint, so the `cert_numbers` list that editing, bulk edit and sets
  share is unchanged.

### Price guide

- **Two more columns on `item_certification`:** `price_guide`
  (`numeric(12,2)`, can be null, never negative) and `price_guide_as_of` (a
  date, can be null): the grading service's own guide value for the piece,
  and the day it was read. On the cert for the same reason as the
  population: it describes one service's grade.
- It is the owner's reference only. It does not set the target price, a
  listing price or a reported value, and no public endpoint returns it.
  `docs/reference-data.md` says what may be recorded.
- It has its own endpoint and its own panel, under the population's, with
  the same rows and the same way of saving (`CertReadings`). The two are
  read at different times, so saving one leaves the other's date alone.

## Approaches considered

- **Target price as a new column beside `numismatic_value`.** Rejected: the
  owner confirmed they are one figure.
- **`listing.price` as the price wanted on every format, with the starting
  bid moved to its own column.** Rejected once the owner separated the three
  prices. That approach would have rewritten every existing auction listing
  and changed recording a sale and the selling reports, for no gain.
- **A "Buy It Now offered" checkbox.** Rejected: a Buy It Now price that is
  present says it is offered. Which platforms allow it is a platform setting.
- **A population history table.** Rejected for now. A dated pair on the cert
  answers "how scarce is it". History is only worth building if the owner
  wants to chart it.

## Non-goals

- The store's Make an Offer, and its email (next design).
- A reserve for platform (non-auction-house) auctions.
- Fetching population figures or guide values from a grading service's site.
- Changing how the reports value an item.
