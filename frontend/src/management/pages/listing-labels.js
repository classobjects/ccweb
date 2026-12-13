// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * What the selling screens call a listing's format and status.
 *
 * A plain module rather than exports from `Listings.jsx`: a component module
 * that also exports something else breaks Fast Refresh
 * (`react-refresh/only-export-components` -- see `docs/code-quality.md`), and
 * the Listings page, the item editor's offers panel and the offer dialog all
 * name the same codes. One table so they cannot drift apart.
 */
import { monthDay } from '../../shared/format'

/** The listing formats the API accepts (`ListingFormat`), with their labels. */
export const FORMATS = [
  ['fixed_price', 'Fixed price'],
  ['auction', 'Auction'],
]

/** The listing statuses the API reports (`ListingStatus`), with their labels. */
export const STATUSES = [
  ['active', 'Active'],
  ['paused', 'Paused'],
  ['ended', 'Ended'],
]

//: The two statuses that mean an item is spoken for -- the pair
//: `offering_writes.ON_OFFER` names, so the console and the writer agree
//: about what "offered" means.
export const ON_OFFER = ['active', 'paused']

/**
 * The label for a code, or the code itself when this console has not been
 * taught about it.
 *
 * Never the first entry in the table: a value the console does not know must
 * be visible as itself rather than silently renamed to some default.
 */
export const labelFor = (table, code) =>
  table.find(([value]) => value === code)?.[1] ?? code

/** Nothing to show, in a place a cell would otherwise be blank. */
export const UNKNOWN = '--'

/**
 * Whether a listing offers a lot rather than a single item.
 *
 * `sales_lot_id`, not "item_code is missing": the two are exclusive by
 * `ck_listing_item_xor_lot`, and asking the positive question means a row
 * that arrives with neither -- an older response, a shape nobody planned --
 * reads as an item rather than being announced as a group of coins it is
 * not.
 */
export function isLot(listing) {
  return listing.sales_lot_id !== null && listing.sales_lot_id !== undefined
}

/**
 * What a listing is an offer *of*, named the way a person would name it.
 *
 * An item's permanent code for an item listing, and for a **lot** listing the
 * lot's own title with how many coins are in it. `ListingOut.item_code` is
 * null for a lot -- a lot is not an item and has no code -- so a screen that
 * reads it unconditionally prints the word `null`.
 *
 * Both halves come off the row itself. `item_title` is the item's
 * `source_title` or the **lot's** title -- one field the console can always
 * show, whichever kind the row is -- and `member_count` is how many coins the
 * lot holds, sent so this needs no request per row. The count is included
 * because it is the difference that matters: "Three Morgans" priced at
 * 1000.00 reads as one coin without it.
 *
 * A row with neither a code nor a count -- an older response, or a lot whose
 * count the API could not give -- falls back to the title alone rather than
 * inventing a number.
 */
export function subjectOf(listing) {
  if (listing.item_code) return listing.item_code
  const count = listing.member_count
  if (count === null || count === undefined) return listing.item_title
  return `${listing.item_title} (${count} ${count === 1 ? 'item' : 'items'})`
}

/**
 * What `listing.price` is called on this format: an auction's is its
 * starting bid.
 */
export const priceLabel = (format) => (format === 'auction' ? 'Starting bid' : 'Price')

/**
 * The prices a listing carries beside its own, as a few words for a table
 * cell: "Buy It Now 150.00", "min offer 120.00", or nothing.
 */
export function otherPrices(listing) {
  if (listing.buy_now_price) return `Buy It Now ${listing.buy_now_price}`
  if (listing.minimum_offer) return `min offer ${listing.minimum_offer}`
  return ''
}

/**
 * Where a store listing's discount stands today, in words: "On sale until
 * Dec 31", "On sale" when it runs until taken off, "Scheduled from Jan 2",
 * "Sale ended". The state is the server's (`ListingOut.discount_state`),
 * worked out on the owner's local day, not this browser's. '' with no
 * discount.
 */
export function discountState(listing) {
  if (!listing.discount_price) return ''
  switch (listing.discount_state) {
    case 'on_sale':
      return listing.discount_ends
        ? `On sale until ${monthDay(listing.discount_ends)}`
        : 'On sale'
    case 'scheduled':
      return listing.discount_starts
        ? `Scheduled from ${monthDay(listing.discount_starts)}`
        : 'Scheduled'
    case 'ended':
      return 'Sale ended'
    default:
      return listing.discount_state ?? ''
  }
}

/**
 * A listing's discount for a table cell, under its price: the discount
 * price and its state, as "Discount 150.00: On sale until Dec 31". '' with
 * no discount.
 */
export function discountNote(listing) {
  if (!listing.discount_price) return ''
  return `Discount ${listing.discount_price}: ${discountState(listing)}`
}
