# Item pricing and grading population: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Target price editable in the item editor. Listings carry an optional
Buy It Now price (auctions) or minimum offer (fixed price). Platforms say whether
they support Buy It Now. Certificates carry typed-in population counts with
their date. The inventory pages show plainly when they are still searching.

**Architecture:** `listing.price` keeps its meaning (asking price, or an
auction's starting bid). One pure module checks a listing's prices, and the
offer, listing-edit and add-lot paths all call it. Database checks back it up.
One migration adds every column. Population has its own endpoint and editor
panel.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 17, React + Vite, Vitest, pytest.

**Spec:** `docs/specs/item-pricing-and-population-design.md`

## Global Constraints

- Money is `Numeric(12, 2)`, crosses the API as a decimal string, and is typed into text inputs (`inputMode="decimal"`).
- Every public function has a docstring and annotations; `scripts\ccweb_check.cmd` must pass with zero findings.
- Model and migration must agree exactly, check constraints included (`tests/test_migrations.py`).
- Every new field gets a `fieldHelp.js` entry and a `docs/ui-guide.md` row.
- Access keys: never D, E or F; unique per form.
- No population figure is fetched or shipped (`docs/reference-data.md`).

## Review Focus

1. A PATCH that lowers a fixed-price listing's price to or below its minimum offer, or raises an auction's starting bid to or above its Buy It Now, returns a 422 naming both figures, not a 500 from a check. (Task 2)
2. A Buy It Now sent on a platform without `supports_buy_now`, or on a fixed-price listing, returns a 422. So does a minimum offer on an auction. (Task 2)
3. An ended listing's `buy_now_price` and `minimum_offer` are frozen like its price (`_refuse_rewriting_an_ended_offer`). (Task 2)
4. An emptied Target price box sends `null`. (Task 1, done)
5. Population for a cert the item doesn't hold returns a 404. A negative count returns a 422. (Task 4)

---

### Task 1: Target price in the item editor (done)

`InventoryItemUpdate.numismatic_value`, `EDITABLE_SCALARS`, the editor row (no
access key), help, ui-guide, and the offer dialog's column renamed `Target`.
Tests: `test_the_editor_sets_and_clears_the_target_price` and
`test_a_negative_target_price_is_refused`, plus the editor's vitest case.

### Task 2: Listing prices (backend)

**Files:**
- Create: `backend/app/listing_prices.py`, `backend/tests/test_listing_prices.py`
- Create: `backend/alembic/versions/c3f7a2d9e5b1_listing_prices_and_population.py` (Revises `b8e4c2f7a1d3`; it also carries Task 4's columns)
- Modify: `backend/app/models/sales.py` (`Listing`, `SalesVenue`), `backend/app/models/identification.py` (Task 4's columns)
- Modify: `backend/app/schemas.py` (`OfferItemIn`, `OfferIn`, `ListingOut`, `ListingUpdate`, `SalesVenue*` in/out/update)
- Modify: `backend/app/offering_writes.py` (`offer`), `backend/app/routers/offers.py`, `backend/app/routers/sales_venues.py`
- Test: offer, listing and venue API tests beside the existing ones

**Interfaces:**
- `listing_prices.ListingPricesRefused(ValueError)`.
- `listing_prices.refuse_bad_prices(*, listing_format: ListingFormat, price: Decimal, buy_now_price: Decimal | None, minimum_offer: Decimal | None, venue_name: str, supports_buy_now: bool) -> None`.
- `Listing.buy_now_price` and `Listing.minimum_offer`: `Decimal | None`. `SalesVenue.supports_buy_now: bool`.
- API fields:
  - `OfferItemIn` gains `buy_now_price` and `minimum_offer`, both `Money | None`.
  - `OfferIn` gains the same two for a lot. Both join `_LOT_ONLY_FIELDS`.
  - `ListingOut` and `ListingUpdate` gain both.
  - The venue schemas gain `supports_buy_now`.
- `offering_writes.offer(..., buy_now_price: Decimal | None = None, minimum_offer: Decimal | None = None)` calls `refuse_bad_prices` before any write. `auctions.add_lot` passes neither.

Messages (in this order of checking):
- `"Buy It Now belongs only on an auction"`
- `"{venue} does not offer Buy It Now: tick Supports Buy It Now on its platform first"`
- `"Buy It Now ({bin}) must be above the starting bid ({price})"`
- `"a minimum offer belongs only on a fixed-price listing"`
- `"the minimum offer ({min}) must be below the price ({price})"`

Checks: `ck_listing_buy_now_price` and `ck_listing_minimum_offer`, exactly as
the spec words them. `sales_venue.supports_buy_now` is boolean, not null, with
server default false. There is no data step.

- [ ] Unit-test each message and each allowed case: a plain fixed-price listing, a fixed-price listing with a minimum offer, a bid-only auction, and an auction with Buy It Now on a supporting platform.
- [ ] API tests: an offer stores both prices and `ListingOut` returns them. Each Review Focus 1–3 case returns its status and message. A venue PATCH sets `supports_buy_now`.
- [ ] Run them and see them fail. Implement. `update_listing` merges `data` over the listing's current values, then calls `refuse_bad_prices` before `setattr`. Each router maps `ListingPricesRefused` to a 422.
- [ ] Run the touched test files plus `tests/test_migrations.py`. Commit `Listings: Buy It Now on auctions, a minimum offer on fixed price`.

### Task 3: Listing prices in the console (frontend)

**Files:** `OfferDialog.jsx`, `Listings.jsx`, `OffersPanel.jsx`, the Platforms page, `api.js`, `fieldHelp.js`, `docs/ui-guide.md`, with their tests.

What the console shows:
- **Offer dialog:**
  - Auction on a platform with `supports_buy_now`: a `Buy It Now` column, and the Price column headed `Starting bid`.
  - Fixed price: a `Minimum offer` column.
  - Blank cells are sent as null. A field the format doesn't use is never sent.
- **Listings edit window:** the same field for the listing's own format.
- **Listings and Offers panel tables:** the price cell adds `Buy It Now {x}` or `min offer {x}` where set.
- **Platforms page:** a `Supports Buy It Now` checkbox.

- [ ] Write vitest cases for each payload and heading. Run them and see them fail. Implement. Run them and see them pass. Commit `Console: Buy It Now and minimum offer prices`.

### Task 4: PMG population on certificates

**Files:**
- Modify: `backend/app/schemas.py`, `backend/app/routers/inventory.py`, `frontend/src/management/api.js`, `ItemEditForm.jsx`, `fieldHelp.js`, `docs/ui-guide.md`
- Create: `backend/tests/test_cert_population.py`, `frontend/src/management/pages/inventory/CertPopulation.jsx` and its test

**Interfaces:**
- Columns, added in Task 2's migration:
  - `item_certification.pop_at_grade` and `pop_higher`: `Integer`, nullable, with checks `ck_item_certification_pop_at_grade_non_negative` and `ck_item_certification_pop_higher_non_negative`.
  - `pop_as_of`: `Date`, nullable.
- `CertificationOut { cert_number, grading_service: str | None, pop_at_grade: int | None, pop_higher: int | None, pop_as_of: date | None }`. The item detail gains `certifications: list[CertificationOut]`, in recorded order.
- `CertPopulationIn { pop_at_grade: int | None (ge=0), pop_higher: int | None (ge=0), pop_as_of: date | None }`, with `extra="forbid"`. All three are replaced together.
- `PUT /api/inventory/{item_id}/certifications/{cert_number}/population` returns `CertificationOut`. It returns a 404 `"No such certificate on this item"` for a number the item doesn't hold. It leaves `inventory_item.version` alone.
- `api.setCertPopulation(itemId, certNumber, body)`.
- The `CertPopulation` panel has one row per saved cert: number, `At grade`, `Higher`, `As of` (defaults to today once a count is typed into a row with no date), and `Save`.

- [ ] Backend tests:
  - The PUT stores all three fields, and the detail returns them.
  - Nulls clear them.
  - An unknown cert returns a 404, and `-1` returns a 422.
  - Re-saving `cert_numbers` with the same number keeps the counts.
- [ ] Vitest: the panel renders the saved certs, Save sends the body, and the date defaults to today.
- [ ] Commit `Certificates: PMG population at grade and higher, with its date`.

### Task 5: Searching, shown

**Files:** `frontend/src/management/pages/Inventory.jsx`, `Inventory.test.jsx`

- [ ] Vitest:
  - While the first search is unanswered, `role="status"` reads `Searching...` and no "Nothing matches" text shows.
  - While a second search is out, the status shows above the previous rows.
- [ ] Implement a `<p role="status" className="notice">Searching...</p>` in the results area while `busy`. Commit `Inventory: say Searching... where the results will be`.

### Task 6: Documents and gate

- [ ] `docs/database-design.md`: the `listing`, `sales_venue` and `item_certification` columns and checks. `docs/specs/selling-design.md`: the listing's three prices.
- [ ] Run `scripts\ccweb_check.cmd` and confirm exit 0. Commit `Docs: listing prices and population`.
