// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { bankState, changesFor, easternDay, initialChoices } from './pmg-certs'

const row = (overrides) => ({
  item_id: 7,
  item_code: 'CC-000007',
  matched_by: 'cert',
  serial: 'A12345678A',
  cert_number: '9900001-001',
  cert: '9900001-001',
  pop_at_grade: null,
  pop_higher: null,
  new_pop_at_grade: 531,
  new_pop_higher: 6012,
  bank_name: null,
  bank_town: null,
  new_bank_name: 'The First NB',
  new_bank_town: 'Testville, Kentucky',
  new_grade: null,
  new_grade_label: null,
  new_grade_designation: null,
  ...overrides,
})

describe('easternDay', () => {
  it('is the calendar day in Eastern time', () => {
    // 03:30 UTC on the 5th is still the 4th in New York.
    expect(easternDay(Date.UTC(2026, 11, 5, 3, 30))).toBe('2026-12-04')
    expect(easternDay(Date.UTC(2026, 11, 5, 15, 0))).toBe('2026-12-05')
  })
})

describe('bankState', () => {
  it('fills a note whose bank and town are empty', () => {
    expect(bankState(row())).toBe('fill')
  })
  it('asks about a note whose bank or town differs', () => {
    expect(bankState(row({ bank_name: 'The Old NB' }))).toBe('differs')
    expect(bankState(row({ bank_name: 'The First NB' }))).toBe('differs')
  })
  it('hides a bank already recorded as the page has it', () => {
    expect(
      bankState(row({ bank_name: 'The First NB', bank_town: 'Testville, Kentucky' })),
    ).toBe('same')
  })
  it('offers nothing when the page names no bank', () => {
    expect(bankState(row({ new_bank_name: null, new_bank_town: null }))).toBe('none')
  })
})

describe('initialChoices', () => {
  it('ticks population, and the bank only where it fills empty fields', () => {
    const rows = [
      row(),
      row({ item_id: 8, bank_name: 'The Old NB' }),
      row({ item_id: 9, new_pop_at_grade: null, new_pop_higher: null }),
    ]
    expect(initialChoices(rows)).toEqual({
      '7:9900001-001': { population: true, bank: true, record: false, grade: false },
      '8:9900001-001': { population: true, bank: false, record: false, grade: false },
      '9:9900001-001': { population: false, bank: true, record: false, grade: false },
    })
  })
})

describe('changesFor', () => {
  it('sends each chosen change with the values the preview read', () => {
    const rows = [
      row(),
      row({ item_id: 8, bank_name: 'The Old NB' }),
      row({ item_id: 9 }),
    ]
    const choices = {
      '7:9900001-001': { population: true, bank: true },
      '8:9900001-001': { population: false, bank: true },
      '9:9900001-001': { population: false, bank: false },
    }
    expect(changesFor(rows, choices)).toEqual([
      {
        item_id: 7,
        cert_number: '9900001-001',
        population: { pop_at_grade: 531, pop_higher: 6012 },
        bank: {
          bank_name: 'The First NB',
          bank_town: 'Testville, Kentucky',
          was_bank_name: null,
          was_bank_town: null,
        },
      },
      {
        item_id: 8,
        cert_number: '9900001-001',
        bank: {
          bank_name: 'The First NB',
          bank_town: 'Testville, Kentucky',
          was_bank_name: 'The Old NB',
          was_bank_town: null,
        },
      },
    ])
  })
})

describe('a note matched by serial', () => {
  const bySerial = (overrides) =>
    row({
      matched_by: 'serial',
      new_grade: 'N30',
      new_grade_label: 'Very Fine 30',
      new_grade_designation: 'EPQ',
      ...overrides,
    })

  it('starts with its cert ticked and its grade not', () => {
    expect(initialChoices([bySerial()])).toEqual({
      '7:9900001-001': { population: true, bank: true, record: true, grade: false },
    })
  })

  it('sends the cert to record, and the grade only when chosen', () => {
    const choices = {
      '7:9900001-001': { population: true, bank: false, record: true, grade: true },
    }
    expect(changesFor([bySerial()], choices)).toEqual([
      {
        item_id: 7,
        cert_number: '9900001-001',
        record_cert: { serial: 'A12345678A', grade: 'N30', grade_designation: 'EPQ' },
        population: { pop_at_grade: 531, pop_higher: 6012 },
      },
    ])
    choices['7:9900001-001'].grade = false
    expect(changesFor([bySerial()], choices)[0].record_cert).toEqual({
      serial: 'A12345678A',
      grade: null,
      grade_designation: null,
    })
  })

  it('sends nothing for it when its cert is not to be recorded', () => {
    const choices = {
      '7:9900001-001': { population: true, bank: true, record: false, grade: true },
    }
    expect(changesFor([bySerial()], choices)).toEqual([])
  })

  it('records the cert alone when nothing else is chosen', () => {
    const choices = {
      '7:9900001-001': { population: false, bank: false, record: true, grade: false },
    }
    expect(changesFor([bySerial()], choices)).toEqual([
      {
        item_id: 7,
        cert_number: '9900001-001',
        record_cert: { serial: 'A12345678A', grade: null, grade_designation: null },
      },
    ])
  })
})
