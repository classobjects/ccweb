# Receiving purchases: logging what actually arrived

A package arrives. Somebody opens it, checks what is inside against what was
bought, puts the objects somewhere, and records that this happened.

Until then a purchase is only a promise:

- an item cannot be offered for sale until it is received;
- a parcel that never comes has to be closed out as missing, returned or
  canceled, rather than left outstanding forever.

The owner or a manager does this on the **Receiving** page
(`/management/receiving`, **Receive** in the console menu). They usually get
there by following **Receive these** from a purchase. The page finds the
outstanding items. A dialog per item records the outcome, the date it
arrived and where it was put, and optionally photographs, corrections and
errors. All of it goes through `POST /api/inventory/receive` and the item
endpoints.

## What receiving is here

Receiving does not create inventory. An item exists from the moment it was
bought: it is entered on Purchases, and `POST /api/inventory` defaults
`status` to `ordered`. An item awaiting arrival has `status = ordered`.

So receiving is a **state transition on a row that already exists**. The
design problem is *finding the right row*, not typing anything in.

It is also the first moment a person holds the object, so the receipt dialog
opens the item's fields for correction.

## Status and location have one door each

`lifecycle_writes` is the only writer of `inventory_item.status_id` and
`storage_location_id`, and records history with every write (the rule:
[Lifecycle, location and per-field state](../database-design.md#7-lifecycle-location-and-per-field-state)).
Its helpers:

- `set_status(session, item, to_status_id, *, user_id, note, arrived_on)`
  writes an `item_status_history` row with `from_status_id`, `changed_at`,
  `changed_by_id`, `note` and `arrived_on`. It is a no-op when the status is
  unchanged.
- `set_location(...)` writes `location_history`.
- `record_initial_status(...)` writes an item's opening row
  (`from_status_id` NULL). Every path that creates an item calls it.

`PATCH /api/inventory/{id}`, `POST /api/inventory/bulk` and the receive
endpoint all change status through `set_status`. So a correction is recorded
too, and "when did this actually arrive" survives it. An edit or bulk edit
that moves an item from Ordered to Received dates its arrival today, in the
local zone (`app.clock.local_today`), since it has none to ask for; any other
move an edit makes records no arrival date.

Two flushing details:

- Both helpers flush an unpersisted item first, so its history row gets a
  real id.
- `set_status` assigns without flushing. A caller that next calls a writer
  which re-reads the row with `populate_existing` must flush in between;
  `receive_items` does.

## `POST /api/inventory/receive`

```
{ "item_ids": [412, 413],
  "outcome": "received" | "missing" | "returned" | "canceled",
  "arrived_on": "2026-09-09",          // optional
  "storage_location_id": 3,            // optional; used only for received
  "note": "edge knock not in the listing photos",   // optional
  "acknowledge_for_sale": false }
```

- **All or nothing, in one transaction.** Every id is resolved and every code
  checked before anything is written.
- **`arrived_on` is a date, distinct from `changed_at`.** When a box sat
  unopened over a weekend, the day it arrived and the moment someone recorded
  it are different facts.
  - It is written only for `received`.
  - Omitted, it is stored as NULL. "We don't know when" is a real answer,
    different from "today".
  - The console sends one anyway, unless its date box is emptied.
- **A future date beyond `utc_today + 1 day` is refused (422).** The server
  knows only UTC, while "today" is local, and a caller's local date can lead
  UTC's by up to a day. The extra day accepts every timezone's honest today
  and still refuses a date two or more days out. A typo exactly one day ahead
  is not caught.
- **The four outcomes are the four codes.** A page that can only record
  success cannot close out a line that never showed up. `missing` means "paid
  for, not canceled, never arrived".
- **`received` twice is refused (409).** The refusal names the item and the
  date it arrived, so an operator can tell a double submission from the wrong
  row. A receipt is corrected with `PATCH`, which records the correction.
- **`ordered` and `missing` are both receivable.** A parcel written off as
  missing sometimes turns up.
- **Location** is set through `set_location`, and only for `received` with a
  `storage_location_id`. An unknown id is 422 whatever the outcome.
- **Unknown item id:** 422 naming the ids. **Unknown outcome:** 422 naming
  the four.
- **A for-sale item** (`missing`, `returned`, `canceled` only) is refused
  with 409 until `acknowledge_for_sale` is sent, and its live offers are then
  ended: see [Per path](for-sale-guards-design.md#guarded-endpoints) in the
  for-sale guards, and [lock-order-design.md](lock-order-design.md) for the
  row locks this takes before its first write.
- Returns `{"outcome": ..., "items": n}`.

## Other endpoints the page uses

All admin-only.

| Endpoint | Purpose |
|---|---|
| `GET /api/inventory/{view}/search` | the search; `view` is `coins` or `currency` |
| `GET /api/purchase-orders/{id}` | the purchase a `?order=` link names: order number, vendor, date, vendor page, seller |
| `GET /api/storage-locations`, `POST /api/storage-locations` | the *Storage location* choices, and adding one inline |
| `GET /api/inventory/{id}` | the item being received (kind, sale state) |
| `PATCH /api/inventory/{id}`, `PUT /api/inventory/{id}/errors` | save Identify, confirm or correct fields, record errors |
| `GET /api/defaults/note`, `GET /api/defaults/coin` | what the facts typed in Identify decide, shown beside them |
| `GET /api/friedberg`, `GET /api/friedberg/signatures`, `GET /api/friedberg/mule`, `POST /api/friedberg`, `PATCH /api/friedberg/{id}`, `POST /api/inventory/{id}/friedberg` | a banknote's catalog-number lookup |
| `POST /api/images` | photographs of the item being received |

The search filters Receiving uses:

| Kind | Filters |
|---|---|
| both | `order_number` (partial, case-insensitive, with or without its dashes, for a number typed off a packing slip), `status`, `denomination` |
| coins | `year_min`/`year_max`, and `mint` (the mint's code, which for a US mint is its mark) |
| currency | `serial_number` (partial) and `series_year` |

Rows carry `order_number`, `vendor` and `purchase_order_id`.

**Storage locations are never customer-visible**, an authorization boundary
enforced and tested as
[Views and access boundaries](../database-design.md#10-views-and-access-boundaries)
describes.

## The page

`Receiving.jsx` is one search form (`receiving/ItemFinder.jsx`) and a receipt
dialog. There is no separate order picker. Part of an order number does what
picking an order would, and the same form finds an item in hand whose order
is not known.

```
Receiving
  ( ) Any  ( ) Coins  ( ) Currency
  Order number [27-12    ]  Status [Not yet arrived v]  Denomination [Any v]
  (Coins: Year, Mint | Currency: Serial number, Series year)
  [Find]
  CC-000412 Dollar, Morgan Dollar 1881-S Morgan $1 · 27-1234 · eBay
  CC-000414 S/N B12345678* $2 1976 FRN · 27-1234 · eBay
```

- **Each result says what it is** before its description, because the
  description is often the same for every item split from one listing. It
  shows a note's serial number (or "no serial number"), and a coin's face
  value and series, whichever are recorded.
- **Search for:** Any, Coins or Currency.
  - Focus starts on Any when the page opens, so the help band explains the
    choice at once.
  - Any searches both views, since one parcel can hold coins and notes.
  - The kind-specific fields appear only once that kind is chosen, because
    the other view would refuse them as unknown filters.
- **Status:** *Not yet arrived* (the default: `ordered` and `missing`), *Any
  status* (no filter: a whole order, received lines included), or any single
  status. The endpoint filters one view and one status per request, so the
  page issues one request per view per status and merges the rows.
- **Searching:** Enter in the order number field searches; so does **Find**.
- **Help:** the form sits in a `HelpScope`. Focusing a field shows what it
  means in the console's help band at the bottom of the window
  (`management/fieldHelp.js`).
- **Page size:** each request asks for 200 rows, the endpoint's maximum.
  Anything beyond that is counted and shown ("N more match than are shown"),
  never dropped silently.

**`?order=<id>`** is the link from Purchases' *Receive these*. (The inventory
screens' Order column opens the purchase itself, `/purchases?order=<id>`, as
Order lookup does.) The page:

1. loads that purchase;
2. shows its header: purchase `#id`, order number, vendor, order date, a link
   to the vendor's page, and the seller, linked when their page is known;
3. runs the search at once **by the purchase's id** (the `purchase_order_id`
   filter), with the default *Not yet arrived* status.

It searches by id, not by order number. An order number is unique only per
vendor and is sometimes not recorded, so a number match would show other
orders' items, or none.

- The field shows the order's number, and the id stays in force while it
  does. Typing another number searches by number.
- The finder is keyed on the order id, so following a link to another order
  starts a fresh search.
- A failed link's error belongs to that order, and clears when the address
  changes.

**Receiving one item.** Choosing a row opens a dialog for that item:

- **Identify** comes first (`receiving/IdentifySection.jsx`): the facts that
  identify the piece, filled from the item and saved with **Receive** only.
  What it shows, how it saves and how it gives way to the full editor are in
  [Receiving](identify-first-entry-design.md#receiving) in the identify-first
  design.
- **The receipt fields:** *Arrived* (defaults to the operator's local today),
  *Storage location* (`LocationSelect`, which can add a location inline),
  *Note* and *Photo*.
- **Four buttons:** **Receive**, **Missing**, **Returned**, **Canceled**.
  Each sends its own code in one request.
- **Carried to the next dialog:** the location and date the previous receipt
  used, so a parcel of twenty into one location is not twenty identical
  picks. The note is not carried over: it describes one object.
- **Confirm or correct fields** opens `ReviewPane`, the inventory page's own
  review component. Editing in it writes `PATCH`.
  - While Identify has unsaved changes it opens nothing (see Identify above).
  - Saving the last item in it closes it, back to the receipt.
  - While it is closed, `ErrorsPanel` records mint or printing errors. Only
    one of the two is mounted at a time, because each replaces the item's
    whole error set: the editor's on its Save, this one on every change.
- **Look up Friedberg number** (banknotes only) opens a catalog-number lookup
  (`FriedbergLookup`). Here a number chosen is put on the note at once. The
  lookup -- what it offers, how the note's district, star and mule narrow it,
  **Save as proposed**, and **PMG cert** or **PCGS cert** -- is described in
  [Friedberg numbers](attribution-design.md#friedberg-numbers).
- ***Photo*** takes files from the file box, dropped onto it, or pasted into
  it with Ctrl+V. Anything that is not an image is refused with its name.
  - Photographs upload after the receipt, the first as primary, carrying the
    receipt's for-sale acknowledgement.
  - **A failed upload never rolls back the receipt.** The arrival is the
    fact; the photograph is evidence added to it.
  - On a failure the dialog stays open, with an error naming each failed
    file. The chosen files are cleared, since resending would resend the
    receipt. A photograph is added later from the item's own photographs.
- **A refused receipt** (409, 422, network) keeps every field as typed.
- **A for-sale refusal** opens `ForSaleConfirm`
  ([The console](for-sale-guards-design.md#the-console)).

After each receipt the dialog closes and **the search repeats**, so the item
just received leaves the *Not yet arrived* list. Closing the dialog any other
way repeats it too. A receipt whose photograph failed to upload is recorded
all the same, and must not stay listed as outstanding.

## Tests

Backend (`tests/test_receiving.py`, `tests/test_lifecycle_writes.py`,
`tests/test_for_sale_guards.py`, `tests/test_offer_races.py`):

- `set_status` writes one history row per change, with the previous status.
  A history mechanism nothing forces quietly stops working, so removing the
  history write must fail a test.
- A receipt of several items is atomic: one bad id writes nothing.
- Receiving an already-received item is refused and leaves its original
  history untouched.
- A `missing` item can later be received, and both history rows survive.
- `missing` records history exactly as `received` does.
- Location and `location_history` are written together, and only for
  `received`.
- The future-date bound: today and one day ahead of UTC are accepted.
- An unknown outcome is refused; the reply names the outcome; a shopper
  cannot receive.
- For-sale items: `missing` is refused until acknowledged. Then it ends the
  listing (a lot's listing included) and releases its claim.
- A receipt racing a checkout of the coin's lot has one clean winner.

Frontend (`Receiving.test.jsx`, `receiving/ItemFinder.test.jsx`,
`receiving/ReceiptPanel.test.jsx`):

- the default search asks for `ordered` and `missing` in both views;
- part of an order number finds a parcel;
- *Any status* drops the filter;
- kind-specific fields are sent only for their kind;
- a `?order=` link shows the header and searches by the order's id (an
  unnumbered order included);
- the search repeats whenever the dialog closes;
- more than a page of matches is reported;
- a failed link's error clears on the next link;
- a late response for an abandoned search is dropped;
- the help area explains the focused field;
- each outcome sends its own code;
- a dropped or pasted image is added like a chosen one;
- a failed upload keeps the receipt and the dialog open.

## Limits

- **One item per receipt, or the whole remainder.**
  - A line opens a dialog for that one item, seeded from the last.
  - On a linked order with two or more lines still `ordered`, **Receive all
    N still ordered** opens the same dialog over all of them. It takes one
    date, one location, and sends one all-or-nothing request. It offers no
    photograph or Friedberg lookup, which belong to one object.
  - With no order linked, a search whose rows all carry one
    `purchase_order_id` reads that purchase and offers the same button, named
    by its order number ("... still ordered on 49573"). The lines come from
    the purchase, not the rows shown, so a search showing part of the order
    still receives all of it.
  - Purchases offers the same button under an open purchase's items table
    (`NewPurchase.jsx`), with the same dialog and `ReceiptPanel`. It reads
    the purchase again when the dialog closes.
  - Rows from two purchases, or rows with no purchase, offer nothing.
  - A split shipment is still received line by line.
- **Each search request returns one page of 200 rows** per view and status.
  More than that is reported with its count. A larger order is narrowed with
  the other fields.

## Not built

- **Partial receipt of a lot** (twenty ordered, fifteen arrived). A
  short-shipped lot is received and then split.
- **Barcode or scanner input.**
- **Reconciling cost against an invoice.**
