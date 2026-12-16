// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Which denominations a picker offers for an item's country, and what each
// says after its label. Shared by the item editor and Receiving, so the two
// offer the same list for the same item.
import { fitsKind } from '../shared/kinds'

//: The country an item with none recorded is taken to be from, for the
//: denominations offered: most of the collection is American, so a piece
//: with no country is offered the US dollar's. A code the API keeps from
//: being retired (`references._CODE_KEYED_VALUES`), as is USD.
export const DEFAULT_COUNTRY = 'US'

//: The currency a denomination is not named by: the collection's own.
const HOME_CURRENCY = 'USD'

/**
 * The currencies a country issued or used, by code, from the
 * `country_currency` vocabulary -- the United States' for none chosen.
 * Empty for a country with none recorded, such as Unknown, which offers
 * every denomination.
 */
export function countryCurrencies(links, country) {
  const asked = country || DEFAULT_COUNTRY
  return (links ?? [])
    .filter((link) => link.extra?.country === asked)
    .map((link) => link.extra.currency)
}

/**
 * Whether a denomination is offered: of the item's kind (a note's or a
 * coin's), and of one of the country's currencies where it has any.
 */
export function denominationFilter(kind, links, country) {
  const currencies = countryCurrencies(links, country)
  return (entry) =>
    fitsKind(entry, kind) &&
    (currencies.length === 0 || currencies.includes(entry.extra?.currency))
}

/** "1971-1984", "1983-", "-1988", or '' for no years. */
export function yearSpan(extra) {
  const from = extra?.year_from
  const to = extra?.year_to
  if (from == null && to == null) return ''
  return `${from ?? ''}-${to ?? ''}`
}

/**
 * What a denomination says after its label: its currency -- "1 Dollar" is
 * many currencies' -- unless that is the US dollar or the label says it
 * already ("2 Euros"), and the years it was issued, where known.
 */
export function describeDenomination(currencyVocabulary) {
  const currencyLabel = (code) =>
    currencyVocabulary?.find((entry) => entry.code === code)?.label ?? code
  return (entry) => {
    const currency = entry.extra?.currency
    const named = currencyLabel(currency)
    const said = !currency || currency === HOME_CURRENCY || entry.label.includes(named)
    return [said ? '' : named, yearSpan(entry.extra)].filter(Boolean).join(', ')
  }
}
