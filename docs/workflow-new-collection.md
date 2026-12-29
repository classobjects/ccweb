# Acquiring, cataloging and selling an item

How an item goes from a purchase to a sale in the management console. The
console is at `/management` on your site; in development, use the console
address that `ccweb_status` lists.

This is the path **every acquisition takes**, whether it is the first item
in a new installation or one more purchase added to an established
collection. It is written for the person running the business. Each step
says what it is for and which screen does it; the screen's fields are in
[ui-guide.md](ui-guide.md).

Every step works on the `ccwebdb` database directly
([the system of record](project-purpose.md#the-database-is-the-system-of-record)).

- Read [project-purpose.md](project-purpose.md) first, for why any of this
  matters.
- See [system-administration.md](system-administration.md) for the rules
  behind each screen.

## The starting state

A new installation is not empty. `python -m app.seeding load` fills the
reference vocabularies -- the lists of allowed values -- from versioned JSON
in `backend/data/reference/`: grades, denominations, issuers and mints,
design series, note issues, signatures, compositions, attributes, error
types and the rest. It does not create inventory.

That split is deliberate:

- Vocabularies are knowledge about numismatics, shared between
  installations. Foreign keys travel between installations as codes, not
  ids.
- Inventory is what *you* own.
- Only facts are shipped ([reference-data.md](reference-data.md)), so the
  Friedberg numbers in the system are ones the owner records.

**Vocabularies grow with use.**

- A value missing from a picker is added from the picker
  ("+ Add a new value..."). It is marked `manual`, which keeps one
  installation's additions out of what is shipped.
- [Vocabularies](ui-guide.md#vocabularies) adds, renames, retires, merges
  and aliases any vocabulary's values.
- [Lists](ui-guide.md#lists) keeps the owner's lists that are not
  vocabularies: Friedberg numbers, sellers, vendors and storage locations.

## The rhythm

```
purchase -> receive -> [split] -> attribute -> photograph -> offer -> sell
```

Only a purchase lot you mean to break up takes the bracketed step.

### 1. Enter the purchase

*Purpose: every item's cost basis traces to what was actually paid, on a
known order from a known vendor.*

**Screen:** [Purchases](ui-guide.md#purchases) (`/management/purchases`)
starts a purchase from its vendor -- where it was bought (ebay.com, a
dealer) -- or adds to one already recorded. Its **New item** row adds each
item and opens it in the [item editor](ui-guide.md#the-item-editor);
**Add another like** starts the next item from what items on one order
share (`docs/specs/entry-panels-design.md`).

No item is entered outside a purchase: a single buy is a purchase holding
one item. Each item carries its own item cost and shipping, and is entered
`ordered`, or `received` if it is already in hand. An item entered on the
wrong purchase is moved with **Move to another purchase** in the editor; a
repeat order from the same seller is copied with **Clone this purchase**.

**Sales tax** is stamped onto each item when it is created -- the
configured default (`SALES_TAX_RATE`), the purchase's own **Tax rate**, or
none -- so a later change to the setting rewrites nothing already recorded
([Sales tax on acquisitions](system-administration.md#sales-tax-on-acquisitions)).

**Suggested values.** Facts that follow from what you entered -- a note's
type, seal, signatures, district and series; a coin's metal and series --
are shown as *suggested* while you type, and filled in on Save. They never
replace a value you chose.

Two shapes of purchase:

- **A standalone item** -- one thing you can describe now: a graded 1881-S
  Morgan in a PCGS slab. Most purchases are this. Do not create a lot of
  one.
- **A purchase lot** -- a container bought for one price: a roll of 20
  Morgan dollars, a dealer's box. Enter it as one item with **Pieces**
  above 1. It can stay that way, or be split later. A tube of identical
  rounds is fine as one row with a piece count; weight and value multiply
  by it.

### 2. Receive it

*Purpose: know what actually arrived and where it is kept -- only a received
item can be offered.*

**Screen:** [Receive](ui-guide.md#receive) (`/management/receiving`) finds
what has not arrived. For each line it records **Receive**, **Missing**,
**Returned** or **Canceled**, with an arrival date and a storage location,
in one transaction (`POST /api/inventory/receive`); **Receive all** does
the same for a whole parcel. The receipt dialog first confirms the facts
that identify the piece, and saves them with the receipt.

**Friedberg number.** For a banknote, the dialog records the Friedberg
number. The owner reads it off the note or looks it up, and types it in.
The dialog can open a Google AI Mode search with the note's facts in a
window beside it. Nothing is fetched or stored automatically.

Receipt is the best moment to record what only the object shows -- seal,
signatures, district, plate numbers, errors -- but nothing there is
required.

### 3. Split a lot (optional)

*Purpose: give each piece of a lot its own record and its own share of the
cost, so each can be sold and its gain reported separately.*

**Split into pieces...** in the [item editor](ui-guide.md#the-item-editor)
(`POST /api/inventory/{id}/split`, `app/splitting.py`) divides a lot into
one child per piece. It divides the cost `equal`ly, for identical pieces
-- nine proof sets, a tube of rounds -- or `relative` to a value per piece,
when they differ (a mint set's cent and half dollar). Every piece keeps the
lot's seller's title, purchase, listing link and seller's item id.

**When to use it.** Only once the lot will not be sold whole. A split
retires the lot, which can then no longer be offered. **Undo split...** brings
it back, but only until one of its pieces is offered. A set that may still sell as a set stays one item, its
coins counted in **Pieces**.

**When it can be used.** It splits the saved record, so unsaved edits must
be saved first. It is not offered for a lot already split, or for a piece
of one. It is refused for a lot that appears in an order or sits in an
offered sales lot.

**How the money adds up.** `item_cost` and `shipping_cost` reconcile to the
penny. `sales_tax` is generated per row, so the pieces' rounded tax can
differ from the lot's by a cent or two. That difference is reported, not
absorbed.

**What happens to the lot.** The lot is kept, marked `split_at`, and
excluded from every count, so a lot and its pieces are never both counted.
Its editor names the pieces it became.

**A roll used a piece at a time.** Rather than split a roll of rounds into
twenty items up front, **Take out...** in the item editor
(`POST /api/inventory/{id}/take-out`) makes the pieces taken out one new
item, with their share of the cost, and leaves the roll an item holding the
rest, under its own code and label. What is left can still be split later.

### 4. Attribute

*Purpose: establish what each item actually is -- year, mint mark, grade,
variety, serial -- because a misdescribed coin is a refund and a reputation.*

**Screens:** [Coins and Currency](ui-guide.md#coins-and-currency)
(`/management/inventory/coins`, `/management/inventory/currency`) and the
[item editor](ui-guide.md#the-item-editor):

- **Diagnostics** (`app/issues.py`) are filters with counts and row badges
  that show what an item still lacks: no year, no grade, a malformed
  serial, and the rest.
- **Bulk edit** sets what selected rows share in one action.
- **Review** walks a result one item at a time.
- **The item editor** records errors, suggests a description composed from
  the record, and shows the item's history in one timeline.

The usual approach: bulk-set what a run of similar items shares, then
review the exceptions.

### 5. Photograph

*Purpose: a buyer sees the item, and the owner has a record of the object
itself.*

Photographs can be added at any time after receipt:

- **In the [item editor](ui-guide.md#the-item-editor)'s photographs
  panel**, from a file or from a web address the server fetches. There a
  photograph is also made primary -- the one the shop shows -- given a
  role, moved to another item or detached.
- **On [Photos](ui-guide.md#photos)** (`/management/photos`), which files
  photographs not yet filed to an item.
- **In bulk**, with `python -m app.photo_import`, which files a directory
  by the `CC-000412_01.jpg` naming convention and leaves what it cannot
  place for **Photos**
  ([Filing photographs](system-administration.md#filing-photographs-the-photo-import-pass)).

Metadata is stripped on the way in
([why](project-purpose.md#constraints-that-apply-everywhere)).

### 6. Offer and sell

*Purpose: sell each item once, wherever it is offered, and record every
sale with its buyer, price and fees.*

An item must be `received` to be offered. It has at most one active offer
on each platform, and may be on the web store and the connected
marketplaces together at one price; a platform ccweb is not connected to
holds it alone ([why](project-purpose.md#the-rule-that-connects-the-channels)).

| To | Use |
|---|---|
| Offer items on the store and the connected marketplaces together, or on one other platform (eBay, Whatnot, an auction house), at a price | **Offer for sale...**, from the [bulk bar](ui-guide.md#the-bulk-bar) for a selection, or from the item editor's Offers panel |
| See every offer, edit or end it, and record a sale made on an outside platform | [Listings](ui-guide.md#listings) (`/management/listings`) |
| Group items into a **sales lot** | [Lots](ui-guide.md#lots) (`/management/lots`) |
| Assemble, schedule, consign, close and settle auctions | [Auctions](ui-guide.md#auctions) (`/management/auctions`) |
| Keep the platforms themselves, with their default fees | [Platforms](ui-guide.md#platforms) (`/management/platforms`) |
| Connect a platform to its marketplace, and see the sales ccweb found there | [Marketplaces](ui-guide.md#marketplaces) (`/management/marketplaces`) |
| Work store sales, which arrive as orders, and place an order on a customer's behalf | [Sales](ui-guide.md#sales) (`/management/sales`) |

[specs/selling-design.md](specs/selling-design.md) has the full model.

Changing an item that is on offer warns first, since the buyer sees what was
listed ([specs/for-sale-guards-design.md](specs/for-sale-guards-design.md)).

[Reports](ui-guide.md#reports) (`/management/reports`) answers questions over the whole
collection, grouped as Collection, Data quality, Purchasing and receiving,
Selling and Money. Any report can be exported as a workbook
([specs/reporting-design.md](specs/reporting-design.md)).

## What does not happen here

What the system leaves out on purpose -- bidding, payments, deleting
history -- is in
[What this system does not do](project-purpose.md#what-this-system-does-not-do).
In the console, that means:

- **A mistake is soft deleted.** A row entered by mistake leaves search. An
  item that has ever been offered cannot be deleted. A lot with pieces, or
  an item in a sales lot, cannot be deleted until the pieces are detached
  or the item is taken out of the lot.
- **No regrouping into a lot.** Existing separate items cannot be gathered
  under a new parent in the console. Notes can be grouped into a currency
  set in the editor's **Set** panel, but each stays its own item
  ([specs/currency-set-design.md](specs/currency-set-design.md)).
