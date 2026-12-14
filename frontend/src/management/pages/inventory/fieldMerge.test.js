// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

import {
  NUMERIC_FIELDS,
  baseFor,
  conflictsOf,
  fieldValue,
  rebase,
  sameValue,
  shown,
} from './fieldMerge'

describe('sameValue', () => {
  it('treats blank and null alike', () => {
    expect(sameValue('', null)).toBe(true)
    expect(sameValue(undefined, '')).toBe(true)
    expect(sameValue('', 'x')).toBe(false)
  })

  it('compares a numeric field as numbers, as app.field_changes does', () => {
    const numeric = { numeric: true }
    expect(sameValue('84', '84.00', numeric)).toBe(true)
    expect(sameValue(1881, '1881', numeric)).toBe(true)
    expect(sameValue('84.00', '84.01', numeric)).toBe(false)
  })

  it('compares any other field as text: an identifier 0153 is not 153', () => {
    expect(sameValue('0153', '153')).toBe(false)
    expect(sameValue('84', '84.00')).toBe(false)
    expect(sameValue(1881, '1881')).toBe(true)
  })

  it('compares attribute lists as sets', () => {
    expect(sameValue(['a', 'b'], ['b', 'a'])).toBe(true)
    expect(sameValue(['a'], ['a', 'b'])).toBe(false)
  })

  it('compares lists as sets whatever order either arrives in', () => {
    // Certificate numbers and codes of mixed case and length, where an
    // ordering by number, by locale or by case would each sort differently.
    const held = ['10', '9', 'B2', 'a1', 'CAC', '0091']
    for (let turn = 0; turn < held.length; turn += 1) {
      const turned = [...held.slice(turn), ...held.slice(0, turn)]
      expect(sameValue(held, turned)).toBe(true)
      expect(sameValue([...turned].reverse(), held)).toBe(true)
    }
    expect(sameValue(held, [...held.slice(1), '09'])).toBe(false)
    expect(sameValue([10, 9], ['9', '10'])).toBe(true)
  })

  // Catalog numbers are objects: compared by content, keys in any order, as
  // app.field_changes compares them -- not all alike as "[object Object]".
  it('compares lists of catalog numbers by what each says', () => {
    const nc = { catalog: 'criswell', number: 'NC-125' }
    const km = { catalog: 'km', number: '112' }
    expect(sameValue([nc, km], [{ number: '112', catalog: 'km' }, nc])).toBe(true)
    expect(sameValue([nc], [{ catalog: 'criswell', number: 'NC-126' }])).toBe(false)
  })
})

describe('shown', () => {
  it('shows a catalog number as its catalog and number', () => {
    expect(shown([{ catalog: 'criswell', number: 'NC-125' }])).toBe('criswell NC-125')
  })
})

describe('merging a change made elsewhere', () => {
  const opened = { version: 1, description: 'as bought', source_title: 'Morgan' }

  it('flags only an edited field that someone else changed', () => {
    const draft = { description: 'cleaned' }
    const theirsElsewhere = { ...opened, version: 2, source_title: 'Morgan $1' }
    expect(conflictsOf(theirsElsewhere, opened, draft)).toEqual([])

    const theirsHere = { ...opened, version: 2, description: 'original skin' }
    expect(conflictsOf(theirsHere, opened, draft)).toEqual(['description'])
  })

  it('flags a change to a text field that only a number comparison would miss', () => {
    // The server refuses this save (its fields other than NUMERIC_FIELDS are
    // text), so the form must show the conflict for a choice to be made.
    const draft = { back_plate_number: '160' }
    const base = { ...opened, back_plate_number: '0153' }
    const theirs = { ...base, version: 2, back_plate_number: '153' }
    expect(conflictsOf(theirs, base, draft)).toEqual(['back_plate_number'])
  })

  it('compares a cost as a number, so 84 against 84.00 is no conflict', () => {
    const draft = { item_cost: '90.00' }
    const base = { ...opened, item_cost: '84.00' }
    expect(conflictsOf({ ...base, version: 2, item_cost: '84' }, base, draft)).toEqual(
      [],
    )
  })

  it('compares the coolness index and star run size as numbers too', () => {
    // Both are numbers to the server, so 84 against 84.00 is no conflict
    // there; a form judging them as text would show one the server never saw.
    const draft = { coolness_index: '90', star_run_size: '640000' }
    const base = { ...opened, coolness_index: '84.00', star_run_size: '320000' }
    const theirs = {
      ...base,
      version: 2,
      coolness_index: '84',
      star_run_size: '320000.0',
    }
    expect(conflictsOf(theirs, base, draft)).toEqual([])
  })

  it('treats as numbers exactly the fields app.field_changes does', () => {
    // The server's NUMERIC_FIELDS, read from its source, so the two sets
    // cannot drift apart unnoticed.
    const here = dirname(expect.getState().testPath)
    const source = readFileSync(
      resolve(here, '../../../../../backend/app/field_changes.py'),
      'utf8',
    )
    const block = source.match(/^NUMERIC_FIELDS[^=]*=\s*frozenset\(\s*\{([^}]*)\}/m)
    expect(block).not.toBeNull()
    const server = [...block[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]).sort()
    expect(server.length).toBeGreaterThan(0)
    expect([...NUMERIC_FIELDS].sort()).toEqual(server)
  })

  it('does not flag the same change made twice', () => {
    const draft = { description: 'cleaned' }
    const same = { ...opened, version: 2, description: 'cleaned' }
    expect(conflictsOf(same, opened, draft)).toEqual([])
  })

  it('keeps an edited field’s base across a refresh, and takes the rest', () => {
    const draft = { description: 'cleaned' }
    const fresh = { ...opened, version: 2, description: 'theirs', source_title: 'new' }
    const base = rebase(fresh, opened, draft)
    expect(base.description).toBe('as bought')
    expect(base.source_title).toBe('new')
    expect(base.version).toBe(2)
    expect(baseFor(base, draft)).toEqual({ description: 'as bought' })
  })

  it('reads attributes as codes', () => {
    expect(fieldValue({ attributes: [{ code: 'cac' }] }, 'attributes')).toEqual(['cac'])
  })
})
