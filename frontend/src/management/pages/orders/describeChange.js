// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/** What a history row calls its listing: the title, else the listing's id. */
const title = (row) => row.listing_title ?? `listing ${row.listing_id}`

/** A payment line's amounts in dollars: `189.00 by Visa` reads `$189.00 by Visa`. */
const dollars = (text) =>
  (text ?? '').replace(/\b\d+\.\d{2}\b/g, (amount) => `$${amount}`)

/** One history row as a phrase. Money values arrive as plain decimals. */
export function describeChange(row) {
  const from = row.from_value
  const to = row.to_value
  switch (row.change) {
    case 'placed':
      return `placed by ${to}`
    case 'line_added':
      return `added ${title(row)}: ${to}`
    case 'line_removed':
      return `removed ${title(row)} (was ${from})`
    case 'quantity':
      return `${title(row)} quantity ${from} -> ${to}`
    case 'unit_price':
      return `${title(row)} price $${from} -> $${to}`
    case 'customer':
      return `customer ${from} -> ${to}`
    case 'notes':
      return 'notes changed'
    case 'status':
      return `status ${from} -> ${to}`
    case 'total':
      return `total $${from} -> $${to}`
    case 'payment':
      return `payment: ${dollars(to)}`
    case 'refund':
      return `refunded $${to}`
    case 'dispute':
      return from ? `dispute ${from} -> ${to}` : `dispute ${to}`
    case 'offer':
      return dollars(to)
    case 'attention':
      return to ? `needs attention: ${to}` : `attention handled (was: ${from})`
    default:
      return row.change
  }
}
