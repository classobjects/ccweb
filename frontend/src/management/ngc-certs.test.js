// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import {
  changesFor,
  initialChoices,
  ngcImagesState,
  populationState,
  priceState,
  rechooseUndated,
  rowKey,
} from './ngc-certs'

const HOST = 'https://ccg-imaging-ngc-coins-production.s3.amazonaws.com/f/'

const row = (overrides) => ({
  item_id: 7,
  item_code: 'CC-000007',
  cert_number: '9900001-001',
  cert: '9900001-001',
  found: true,
  read: '2026-12-21',
  file: 'ngc.json',
  pop_at_grade: null,
  pop_higher: null,
  pop_as_of: null,
  new_pop_at_grade: 1634,
  new_pop_higher: 517,
  price_guide: null,
  price_guide_as_of: null,
  new_price_guide: '40.00',
  new_price_guide_text: '$40.00',
  image_front_url: null,
  image_back_url: null,
  new_image_front_url: `${HOST}NGC9900001-001_OBV.JPG`,
  new_image_back_url: `${HOST}NGC9900001-001_REV.JPG`,
  ...overrides,
})

describe('the states of a reading', () => {
  it('fills, refreshes, keeps a later one, or says it is recorded', () => {
    expect(priceState(row())).toBe('fill')
    expect(
      priceState(row({ price_guide: '30.00', price_guide_as_of: '2026-12-01' })),
    ).toBe('newer')
    expect(
      priceState(row({ price_guide: '30.00', price_guide_as_of: '2026-12-22' })),
    ).toBe('older')
    expect(
      priceState(row({ price_guide: '40', price_guide_as_of: '2026-12-21' })),
    ).toBe('same')
    expect(priceState(row({ new_price_guide: null }))).toBe('none')
    expect(
      populationState(
        row({ pop_at_grade: 1634, pop_higher: 517, pop_as_of: '2026-12-21' }),
      ),
    ).toBe('same')
  })

  it('keeps a value typed by hand unticked: no day, or another the same day', () => {
    expect(priceState(row({ price_guide: '30.00' }))).toBe('typed')
    expect(
      priceState(row({ price_guide: '30.00', price_guide_as_of: '2026-12-21' })),
    ).toBe('typed')
    const choices = initialChoices([row({ price_guide: '30.00' })])
    expect(choices[rowKey(row())].price).toBe(false)
    // Ticked by the owner, it is sent with the value it replaces.
    choices[rowKey(row())].price = true
    const [change] = changesFor([row({ price_guide: '30.00' })], choices)
    expect(change.price_guide.was_price_guide).toBe('30.00')
  })

  it("sets the undated rows' ticks again when their day changes", () => {
    const rows = [
      row({ read: null, price_guide: '1', price_guide_as_of: '2026-12-10' }),
      row({ item_id: 8, price_guide: '1', price_guide_as_of: '2026-12-10' }),
    ]
    const late = initialChoices(rows, '2026-12-15')
    expect(late[rowKey(rows[0])].price).toBe(true)
    late[rowKey(rows[1])].price = false
    const early = rechooseUndated(rows, late, '2026-12-05')
    expect(early[rowKey(rows[0])].price).toBe(false)
    // A dated row keeps what the owner chose.
    expect(early[rowKey(rows[1])].price).toBe(false)
    expect(rechooseUndated(rows, early, '2026-12-15')[rowKey(rows[0])].price).toBe(true)
  })

  it('dates an undated page with the day given for those', () => {
    const undated = row({
      read: null,
      price_guide: '1',
      price_guide_as_of: '2026-12-10',
    })
    expect(priceState(undated, '2026-12-05')).toBe('older')
    expect(priceState(undated, '2026-12-15')).toBe('newer')
  })

  it('offers nothing for a certificate NGC did not find', () => {
    const missing = row({
      found: false,
      new_pop_at_grade: null,
      new_price_guide: null,
      new_image_front_url: null,
    })
    expect(populationState(missing)).toBe('none')
    expect(priceState(missing)).toBe('none')
    expect(ngcImagesState(missing)).toBe('none')
  })
})

describe('changesFor', () => {
  it('sends each ticked reading with its day and what was held', () => {
    const rows = [
      row(),
      row({
        item_id: 8,
        price_guide: '30.00',
        price_guide_as_of: '2026-12-22',
        new_pop_at_grade: null,
        new_image_front_url: null,
      }),
    ]
    const choices = initialChoices(rows)
    expect(choices[rowKey(rows[0])]).toEqual({
      population: true,
      price: true,
      images: true,
    })
    // A later price guide is not replaced unless ticked; nothing else is left.
    expect(choices[rowKey(rows[1])]).toEqual({
      population: false,
      price: false,
      images: false,
    })
    const changes = changesFor(rows, choices)
    expect(changes).toEqual([
      {
        item_id: 7,
        cert_number: '9900001-001',
        read: '2026-12-21',
        population: {
          pop_at_grade: 1634,
          pop_higher: 517,
          was_pop_at_grade: null,
          was_pop_higher: null,
          was_pop_as_of: null,
        },
        price_guide: {
          price_guide: '40.00',
          was_price_guide: null,
          was_price_guide_as_of: null,
        },
        images: {
          front_url: `${HOST}NGC9900001-001_OBV.JPG`,
          back_url: `${HOST}NGC9900001-001_REV.JPG`,
          was_front_url: null,
          was_back_url: null,
        },
      },
    ])
    choices[rowKey(rows[1])].price = true
    expect(changesFor(rows, choices)[1].price_guide).toEqual({
      price_guide: '40.00',
      was_price_guide: '30.00',
      was_price_guide_as_of: '2026-12-22',
    })
  })
})
