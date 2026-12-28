# Attribution: finding what is wrong and fixing it

Attribution establishes what each item actually is -- year, mint mark, grade,
variety, serial. It finds the rows where that is missing or contradictory,
and repairs them. Nothing downstream works without it: a coin whose year is
unknown cannot be listed, described or valued.

It is staff work in the management console's inventory pages
(`/management/inventory/coins` and `/management/inventory/currency`). Staff
search for a named problem, then walk the results one at a time or fix a
selection in bulk.

The worked case: a lot of fifty Morgan dollars bought as "supposed to be BU"
(Brilliant Uncirculated). After splitting, each of the fifty needs its own
year, mint mark, grade and variety, and each is a separate act of
examination. That sets three requirements:

1. Every item is editable, whether or not it is on offer.
2. A piece created by a split has a detail row to hold a mint mark or serial.
3. It is visible which values are the seller's claim about the lot.

## Editing any item

`PATCH /api/inventory/{id}` edits an item regardless of its sale state.

- Classifiers cross the API as codes; an unknown code is a 422 naming the
  field.
- The inventory API speaks the item's own column names (`source_title`,
  `item_cost`).

**The edit is optimistic.** With `base` (each changed field's value where the
edit began), the edit is merged field by field. It is refused only where
someone else changed one of those fields since: a 409 whose `conflicts` name
each field with `was`, `theirs` and `yours`. Without `base`, a stale
`version` is a 409.

The editor sends `base`, checks for changes made elsewhere while it is open,
and shows conflicts for a choice (`management/pages/inventory/fieldMerge.js`,
`ConflictList.jsx`). A new status or disposition on an offered item,
acknowledged, ends its offers (`for-sale-guards-design.md`).

**Bulk edit.** `POST /api/inventory/bulk` sets the same fields across selected
ids in one transaction, all or nothing. Every id is resolved and every code
checked before anything is written, because a partial bulk edit leaves a
state nobody can describe. Some fields are refused in bulk (422):

- Attributes: they are a per-item set, and one set across many items would
  wipe what each carried.
- `no_date`, `mint`, `variety`, `cert_numbers` and `base`: fields only a
  single edit writes.

Neither edit path filters out soft-deleted ids: correcting a row that should
never have existed is still a correction.

## Splitting creates detail rows

Every item has exactly one detail row, `coin_detail` or `currency_detail`,
according to its `item_kind`. A change of kind swaps it
(`app.item_kinds.match_detail_to_kind`).

`POST /api/inventory/{id}/split` (`app.splitting`, the console's
`SplitDialog`):

- Creates an empty detail row for each piece rather than copying the lot's,
  because the lot's detail row describes the lot, not any one piece.
- Divides cost equally, or in proportion to a value given per piece, so the
  pieces sum exactly to the lot.
- Keeps the parent, marked with `split_at`. The parent leaves every view.

## Provenance is per field

A piece inherits its lot's values -- all fifty Morgans say BU. That is the
seller's claim, not a verified grade for coin 37. The row-level
`source = derived` says only that the row was produced by a split.

`GET /api/inventory/{id}` returns, beside the item:

- `lot_claims` -- for each field in `LOT_CLAIM_FIELDS`, what the parent
  holds, omitted where the parent says nothing;
- `derived` -- fields a pass filled (`classifier-defaults-design.md`);
- `last_changes`.

The edit form shows the claim beside the field
(`Grade [AU58] · lot says BU`). The claim is derived from the parent every
time, so it cannot go stale.

## Repair operations

| Operation | Endpoint | Effect | Guard |
|---|---|---|---|
| Split | `POST /api/inventory/{id}/split` | one item becomes many; the parent is kept, marked `split_at`, and leaves every view | 409 if it is already split, is itself a piece, appears in an order, or is a member of an offered sales lot; an item on offer needs `acknowledge_for_sale`, and its own listings are ended |
| Detach | `DELETE /api/inventory/{id}/parent` | `parent_item_id` becomes null; idempotent | none |
| Delete | `DELETE /api/inventory/{id}` | soft delete; idempotent | see below |

Split and Delete are in the console's item editor. Detach is an API operation
with no console control. The entry page also calls Delete: it removes an item
made for entry on a purchase whose editor was closed without a save
(`pages/entry/AddItem.jsx`).

Most items have no parent and never will. Nothing in search, the views or
valuation assumes one exists; an item with no parent is complete, not
orphaned.

### Soft delete

A deleted item is marked by `inventory_item.deleted_at`, not by a
`disposition` value. `disposition` records what happened to a coin, and "this
row was created by mistake" is not something that happened to a coin. Every
view filters `deleted_at IS NULL` beside `split_at IS NULL`.

The console's item editor (`ItemEditForm`) has **Delete item...** beside Save.
It asks first, closes the editor when the item is deleted, and shows a
refusal's reason beside the button.

Delete refuses with a 409, checked in this order:

1. **The item has pieces split from it.** Detach them first.
2. **The item has ever been offered** (`sale_state.ever_offered`), alone or
   inside a sales lot. Permanent: the offer is part of the sales history, and
   no listing row is ever removed.
3. **The item is in an assembling sales lot.** Take it out of the lot first.

The order matters. A member of an *offered* lot matches both 2 and 3. It must
get the permanent message rather than a remedy (`remove_member`) that refuses
every lot state but `assembling`.

A parent whose last child has been detached still has `split_at` set, so it
is invisible in every view; it is reached by its id.

## Search as a diagnostic

`GET /api/inventory/{view}/search` (`view` is `coins` or `currency`) finds the
work. Anomalies are **named, kind-aware checks** defined in `app/issues.py`,
not generic field filters. `?issue=no_grade` means *a coin or banknote with no
grade*. Bullion has no grade by nature, and a generic `grade=null` would bury
the real cases under rounds that will never have one.

Each check is defined once and appears two ways:

- a filter (`?issue=...`);
- a count returned with the page (`facets=true`), so the size of a job is
  visible first.

The filter panel offers a chip for each check its view lists (`specs.js`,
`issueChecks`) that has at least one hit, with the check's `description` as
its tooltip. The code is the stable contract used in bookmarked URLs.
`year_outside_series` has no chip; it is reached by URL and through the
`dq_series_years` report. An unknown issue is a 422 listing the available
ones for that view.

| Check | Views | Finds |
|---|---|---|
| `no_year` | both | coin view: no year, unless marked as having no date; currency view: no series year |
| `no_country` | both | no country |
| `no_grade` | both | a coin or banknote with no grade |
| `no_denomination` | both | a coin or banknote with no denomination |
| `zero_cost` | both | cost missing or zero |
| `mixed_marker` | both | `mixed` in the rating or description |
| `repeated_lot` | both | a tube, roll or lot with another from the same listing on the same purchase |
| `count_in_text` | both | one piece, but the rating or title says several ("20x 1oz"), and nothing else of its listing is on the purchase |
| `kind_unknown` | coin | its kind is not recorded (`unknown`) |
| `no_weight_bullion` | coin | bullion with no fine weight |
| `year_outside_series` | coin | dated outside its design series' years |
| `repeated_identity` | coin | a certification number on more than one row |
| `repeated_identity` | currency | a serial on more than one note |
| `star_mismatch` | currency | the serial's asterisk and the `star` attribute disagree |
| `malformed_serial` | currency | an uppercase letter between two digits |
| `near_duplicate_serial` | currency | a serial one edit from another in the same order, and of different length |

`kind_unknown` is coin-only because the coin view is the only one an `unknown`
item can appear in. `mixed_marker` is separate from `no_grade` because it
means "known to vary": the row stands for several different coins, and the
remedy is to split the lot, not fill the field.

Five structural filters join them:

- `missing=<field>` -- the field is empty, only for the kinds it applies to
  (`inventory_search.MISSING_FIELDS`: year, denomination, grade, country,
  series, metal, photo, storage location, listing link, seller's item id).
  The data-quality reports drill into the inventory through it.
- `lot=<item code>` -- everything split from that item; an unknown code is a
  422.
- `item_codes=<code>,<code>` -- exactly the items named, by whole code. This
  is how a report opens the items of one row as a list. The filter panel
  shows it as a chip ("Only these 3 items") that a click removes.
- `item_from=<number>`, `item_to=<number>` -- items numbered from one to
  the other, both included; either alone is open on the other side. Typed
  as the label prints a number (004521) or with the prefix (CC-004521),
  and compared as numbers; anything else is a 422.
- `deleted=no|only|any`, default `no`; an unrecognized value is a 422.

A filter is never silently ignored.

### Sorting

`sort=<column>` sorts; `desc=true` reverses it. The API's default is the
item code, ascending. The console's Coins and Currency pages, with no sort in
the address, ask for the newest first (item code, descending:
`NEWEST_FIRST` in `useInventorySearch.js`), without writing it into the
address.

- Every column either table shows is one to sort by. Each page carries
  `sortable`, the names the view accepts (`ViewSpec.sortable`). The table
  makes those headers clickable, and any other name is a 422 listing them.
- A click sorts ascending, a second descending.
- An empty value sorts last both ways, and items equal in the column are in
  item-code order.

A column is ordered by what it means where that is not its text (`Col.order`):
a grade by its rank, a denomination by its face value, a Friedberg number by
the number it opens with.

### Identity checks surface candidates, never merge

`repeated_identity` covers only fields that identify a physical object: a
serial names one note, a certification number one slab. It must not be
generalised to items without such a key. Twenty Morgans bought together are
identical in every column and are twenty coins.

Repeats come in shapes that look alike: the same item entered twice, one
purchase recorded twice, a year parsed into the cert field. And some are
correct: collecting matched serials across issues is a deliberate pursuit.
So a person decides.

`near_duplicate_serial` compares normalized serials (case folded,
non-alphanumerics stripped) within one purchase order. It flags a pair at
edit distance 1 **whose lengths differ** -- a dropped or duplicated
character. A same-length substitution is not flagged: it is
indistinguishable from the next note in a consecutive run, which the
collection holds deliberately. Widening the check to edit distance alone
floods it with those runs.

**Nothing is built on a shared description.** Many rows share identical
descriptions through copy-and-paste. Auction listing text written to sell
something does not classify: counts parsed from it break on "$10 Morgan roll"
(face value) and "Red Seal $1, $2 & $5 Set". Where a structural identifier
exists -- a venue's lot id, a serial, a cert number -- use it instead.

### Cross-field checks

Some anomalies are visible only as two fields disagreeing, and neither looks
wrong alone.

A star note (a replacement note) carries an asterisk at the start or end of
its serial, and a `star` attribute. `star_mismatch` compares them, only for
notes with a recorded serial (a missing serial is not a disagreement). Star
notes carry a premium, so a wrong attribute misprices the note.

The general rule: where a fact is recorded both as a marker in free text and
as a structured attribute, check they agree and make the structured one
authoritative.

A malformed serial is flagged, never refused on save: the collection is more
varied than any rule written in advance.

## Review and edit in the console

`frontend/src/management/pages/inventory/`:

```
useInventorySearch.js   URL state, fetch, cancellation, counts
InventoryTable.jsx      rows, sorting, selection
FilterPanel.jsx         text, facet selects, issue checks, missing= and item_codes= chips
missingFields.js        the missing= fields as a person reads them
specs.js                coin and currency column and filter specifications
OtherViewMatches.jsx    the other view's matches for the same search
AddMatchesToLabelBatch.jsx  every match, on every page, into the label batch
BulkEditBar.jsx         appears with a selection
ReviewPane.jsx          one item at a time, previous/next
ItemEditDialog.jsx      the editor, opened over the results
ItemEditForm.jsx        fields, lot claims, suggested marks
kindChange.js           what a change of kind empties
NoteFields.jsx          a note's own classifiers and printing facts
SerialPair.jsx          the star note of a serial already held, or its plain twin
SerialZipCodes.jsx      the ZIP codes a serial starts or ends with (serialZipWords.js)
ItemSetPanel.jsx        a note's currency set
AttributesField.jsx     the item's attributes, with where each was read
ruleAttributes.js       the attributes as the rules leave them, and as Save sends them
ErrorsPanel.jsx         mint and printing errors
FriedbergPanel.jsx      the note's Friedberg number
PhotosPanel.jsx         the item's photographs
SplitDialog.jsx         splitting a lot
MovePurchaseDialog.jsx  moving an item to the purchase it belongs on
OffersPanel.jsx         the item's offers
OfferDialog.jsx         offering items, or a lot, for sale
useLinkedItem.js        the item an address or a report row names by its code
SaleHistory.jsx         every sale of the item, each as it was sold
HistoryPanel.jsx        field changes, status and location moves
fieldMerge.js           field-by-field merge against changes made elsewhere
ConflictList.jsx        fields changed elsewhere meanwhile: keep mine or theirs
```

`PhotosPanel.jsx` shares `pages/ItemPicker.jsx`, one directory up, with the
Photos page: it finds one item by its code, searching both views.

**The review queue is the search result, frozen at entry.** `ReviewPane`
captures the id list once. If it re-ran the search at each step, fixing item
3's missing year would drop it from `?issue=no_year`, shift every later
position and silently skip an item. A saved item keeps its place in the
queue. The count of those saved is shown beside the position
("3 of 23 -- 2 saved").

Each view has its job, and all three stand on the same search and the same
edit API:

- the table, for finding work;
- review, for exceptions one at a time;
- bulk edit, for setting one value across a selection.

## Friedberg numbers

A Friedberg number is a note's number in the Friedberg catalog of US paper
money. The owner records Friedberg numbers read from their own notes and
slabs. None are seeded, fetched or hardcoded, because the catalog's numbering
is a publisher's arrangement (`docs/reference-data.md`).
`app/routers/friedberg.py` serves the owner's private catalog:

| Endpoint | Does |
|---|---|
| `GET /api/friedberg` | searches the catalog by what is visible on a note |
| `POST /api/friedberg` | records a number |
| `GET /api/friedberg/signatures` | the signature pairs a note of the given series can carry, from `note_issue` facts |
| `GET /api/friedberg/mule` | whether a note with the facts typed is a mule, by its series and back plate (`app.mule_rules`) |
| `GET /api/friedberg/catalog` | every row with how many notes hold it (the Lists page) |
| `PATCH` / `DELETE /api/friedberg/{id}` | corrects a row, or deletes one no note holds |
| `POST` / `DELETE /api/inventory/{id}/friedberg` | attaches a number to a note, or clears it |

**How the search matches.** A row matches each supplied filter when it equals
it or has no value recorded, and must equal at least one of them. So a
half-known type is still found, but a row that knows nothing matches nothing.

- Printing location is one of the filters: a 2017-A $1 is a different number
  from Washington and from Fort Worth.
- Star and mule (`is_star`, `is_mule`) narrow too, read from the number.
  Every row knows them, so neither alone makes a row a match.
- Results are in the order the rows were recorded.

**The lookup** (`receiving/FriedbergLookup.jsx`) is offered in two places:

- in Receiving, where a chosen number is attached at once;
- in the item editor, where it is held until the editor's Save (its buttons
  there say **Use as proposed** and **Use as confirmed**).

What it offers:

- **A match in the owner's catalog** has one **Use** button. It is attached
  as confirmed when the catalog row was confirmed before (it is verified),
  and as proposed when it never was.
- **A number not in the catalog** -- typed, or pasted from the web search
  that a miss opens -- is saved with **Save as proposed** or **Save as
  confirmed**. It can be saved only once it is in a Friedberg number's form
  (`list-maintenance-design.md`).
- **A number typed that is in the catalog but was not listed** (no search
  run, or a search narrowed by another field) is that row. The server refuses
  to record it again and names the row, and the lookup attaches it as the
  Save button said.
- **A number whose type is already recorded under another number** is
  refused with that row named. **Correct 9907- to 9907-L** renames the
  recorded row and uses it.
- **A variety of a type on file** (`1613N` or `1613sub18` beside `1613`)
  shares every catalog fact with it, so it is refused the same way:
  a letter typed for a recorded type is more often a slip than a new
  variety. Where the two numbers name different varieties, **Record
  1613N as a separate variety** stands beside the Correct button. It
  records the number as its own row (`separate_variety`), leaves `1613`
  as it is, and uses the new row. The variety is part of the type's
  identity, so the same variety twice (`1614N` beside `1613N`) is still
  refused.

What narrows the search, besides the facts typed:

- **District.** The note's district: the one it records, else, for a Federal
  Reserve Note, the one its serial names (`serialDistrict`: the letter next
  to the digits, read even from a serial a digit short or long). Only that
  district's numbers are offered.
- **Star note.** The field is filled from the serial (`serialStar`): a serial
  with a star is one, any other serial is not, and no serial leaves it not
  known. So a note is offered only `3007-B` or only `3007-B*`. The field is
  not recorded with a new number. In the item editor the lookup reads the
  serial as the form shows it, saved or not.
- **Mule.** The field works the same way. It is Yes when the note carries the
  Mule attribute, and otherwise what its series and back plate say where a
  plate rule speaks (`mule_by_plates`, `app/mule_rules.py`). Yes offers only
  mules; No leaves them out; Not known offers both.

Both also show a **Fr. number** box without the lookup, for a number already
known -- read off a graded note's holder. Typed and saved, it is handled
exactly as a number typed after a search: it is recorded with what the note
records, or the catalog's row is used when the number is on file.

A number left in the box without its buttons is never dropped unsaid. In the
item editor it stops the editor's Save. In Receiving it stops every outcome
button (Receive, Missing, Returned, Canceled), each naming it.

**The web search.** It opens by itself when the catalog has no match, or
none but the number the note already has (as **Look up again** usually
finds). **Search the web** opens it on demand beside matches too. It is a
question for Google's AI Mode built from the form (`webSearchText`): the
series, denomination, note class, district, signatures, web press, star,
mule, printing location and plates, asking for the mule suffix when plates
are given.

A note in a PMG holder with a certificate number also has **PMG cert**,
beside the Look up button and beside the Fr. number box alike. It opens PMG's
page for its certificate and grade
(`pmgnotes.com/certlookup/NNNNNNN-NNN/GRADE/`) beside the form. Nothing is
read from it. The grade, grader and certificate are the ones on the form,
saved or not. PMG shows no page without the grade, so for a note with none
the button opens nothing and asks for the grade on the holder. A note in a
PCGS holder has **PCGS cert** in the same places instead, opening PCGS's
banknote page for the certificate (`pcgs.com/banknotes/cert/NNNNNNNN`),
which needs no grade.

The owner reads the answer and types the number in. A search finishing,
**Search the web**, **PMG cert** and **PCGS cert** each leave the cursor in the Fr. number
box. Nothing is fetched or stored from the search: a machine collecting
Friedberg numbers is the harvesting the reference-data rule forbids.

## Valuation (not built): the rules that bind it

What is built:

- The `metal_price` and `valuation_snapshot` tables
  (`docs/database-design.md`).
- A spot price is recorded by hand on the console's **Spot prices** page
  (`docs/system-administration.md`).
- The `cb_metal` report and that page compute melt value from the latest
  `metal_price`.

Nothing records a valuation snapshot. The only asking price derived is the
offer dialog's fill to a margin over cost (`docs/specs/selling-design.md`).
These constraints bind valuation as the rest is built.

**Cost-plus.** The asking price derives from what was paid and a markup the
owner chooses, informed by a wholesale reference. The derived number is the
owner's to publish; the reference behind it may not be.

**Metal spot prices** are bare published facts. Melt value comes from
`metal_price`, a time series, so a past valuation stays reproducible. Bullion
needs no price guide.

**A licensed price service (CDN Public API v2)**, if subscribed, is a service
called rather than a table copied. Its published terms shape the design:

| Data | License |
|---|---|
| Greysheet wholesale values | back-end only; never on a public page |
| CPG retail values | may be shown publicly, labeled as CDN's |
| GSID numbers | may be stored and shown; publicly with the `GSID` label and a link |
| Caching | at most 24 hours and not past the daily refresh; no storing to avoid calls |
| Redistribution | none without written consent |

So:

- Wholesale values feed the markup server-side and are never displayed.
- There is no stored price table, only an expiring cache kept out of backups.
- A GSID may be stored on an item like a certificate number.
- `valuation_snapshot` records the owner's own inputs, the derived value, and
  which CDN basis and timestamp were used, but not the CDN figure itself.

Read the current terms in full against the subscription actually bought
before building any of it.
