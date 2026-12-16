// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import {
  countryCurrencies,
  denominationFilter,
  describeDenomination,
  yearSpan,
} from './denominations'

const link = (country, currency) => ({
  code: `${country}_${currency}`,
  extra: { country, currency },
})
const LINKS = [
  link('US', 'USD'),
  link('ES', 'spanish_peseta'),
  link('ES', 'EUR'),
  link('TV', 'AUD'),
  link('TV', 'TVD'),
]
const denomination = (code, label, currency, kind, years = {}) => ({
  code,
  label,
  extra: { currency, kind, ...years },
})

describe('countryCurrencies', () => {
  it("names a country's currencies, the United States' for none", () => {
    expect(countryCurrencies(LINKS, 'ES')).toEqual(['spanish_peseta', 'EUR'])
    expect(countryCurrencies(LINKS, null)).toEqual(['USD'])
    expect(countryCurrencies(LINKS, 'XX')).toEqual([])
  })
})

describe('denominationFilter', () => {
  const peseta = denomination('p5', '5 Pesetas', 'spanish_peseta', 'coin')
  const dollarBill = denomination('usd_note_1', '$1 Bill', 'USD', 'note')
  const dollar = denomination('usd_coin_1_00', 'Dollar', 'USD', 'coin')

  it("offers the country's currencies of the item's kind", () => {
    const offered = denominationFilter('coin', LINKS, 'ES')
    expect([peseta, dollar, dollarBill].filter(offered)).toEqual([peseta])
  })

  it('offers every currency for a country with none recorded', () => {
    const offered = denominationFilter('coin', LINKS, 'XX')
    expect([peseta, dollar, dollarBill].filter(offered)).toEqual([peseta, dollar])
  })
})

describe('describeDenomination', () => {
  const currencies = [
    { code: 'AUD', label: 'Australian Dollar' },
    { code: 'TVD', label: 'Tuvaluan Dollar' },
    { code: 'EUR', label: 'Euro' },
    { code: 'USD', label: 'US Dollar' },
  ]
  const describe_ = describeDenomination(currencies)

  it('names the currency where the label does not, so two dollars differ', () => {
    expect(describe_(denomination('a', '1 Dollar', 'AUD', 'coin'))).toBe(
      'Australian Dollar',
    )
    expect(
      describe_(denomination('t', '1 Dollar', 'TVD', 'coin', { year_from: 1976 })),
    ).toBe('Tuvaluan Dollar, 1976-')
  })

  it('says nothing more of a US dollar or a label that names its currency', () => {
    expect(describe_(denomination('u', 'Dollar', 'USD', 'coin'))).toBe('')
    expect(
      describe_(denomination('e', '2 Euros', 'EUR', 'coin', { year_from: 2002 })),
    ).toBe('2002-')
  })
})

describe('yearSpan', () => {
  it('writes the years issued, open at either end', () => {
    expect(yearSpan({ year_from: 1971, year_to: 1984 })).toBe('1971-1984')
    expect(yearSpan({ year_to: 1988 })).toBe('-1988')
    expect(yearSpan({})).toBe('')
  })
})
