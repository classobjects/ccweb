// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { frProblem, frVariety, isMuleNumber, normalizeFr } from './friedberg-format'

// The same cases as backend/tests/test_fr_format.py: the two copies of the
// rule must agree. Forms only, from the 9900s -- past any real number.

// Characters written by code point, so the file holds no invisible ones.
const NBSP = String.fromCharCode(0xa0)
const EM_SPACE = String.fromCharCode(0x2003)
const FULL_WIDTH_9 = String.fromCharCode(0xff19)
const FULL_WIDTH_0 = String.fromCharCode(0xff10)
const FULL_WIDTH_7 = String.fromCharCode(0xff17)
const ARABIC_INDIC_9907 = [0x669, 0x669, 0x660, 0x667]
  .map((code) => String.fromCharCode(code))
  .join('')

describe('normalizeFr', () => {
  it.each([
    ['  9901-L ', '9901-L'],
    ['Fr. 9905-D', '9905-D'],
    ['FR#9905-d', '9905-D'],
    ['fr 9912', '9912'],
    ['FR-9905-D', '9905-D'],
    ['Fr. 1801 - 1', '1801-1'],
    [' 1801-2* ', '1801-2*'],
    ['French', 'French'],
    // The label comes off only before a digit 0 to 9.
    [`Fr. ${FULL_WIDTH_9}${FULL_WIDTH_9}`, `Fr. ${FULL_WIDTH_9}${FULL_WIDTH_9}`],
    ['9907 - l', '9907-L'],
    ['9a', '9A'],
    // The optional letter is kept in capitals, so one number is one text --
    // all but a mule's m, which stays lower-case in any case typed.
    ['9912A', '9912A'],
    ['9912a-b', '9912A-B'],
    ['Fr. 9912a*', '9912A*'],
    ['9901M', '9901m'],
    ['9901m', '9901m'],
    ['9912a lgs', '9912A LGS'],
    ['9907-lm', '9907-Lm'],
    ['9907-EM', '9907-Em'],
    ['Fr. 9907-e*m', '9907-Em*'],
    ['9908-b lgs', '9908-B LGS'],
    ['9908-B   dgs ', '9908-B DGS'],
    ['9908-b* lgs', '9908-B* LGS'],
    ['9908-em lgs', '9908-Em LGS'],
    // A Military Payment Certificate's M is a capital, the letter after its
    // digits lower-case, as the catalog writes a replacement.
    ['m9952m', 'M9952m'],
    ['M9952M', 'M9952m'],
    ['Fr. M9901R', 'M9901r'],
    // A sub-number: sub and its digits, lower-case, no spaces.
    ['1613sub18', '1613sub18'],
    ['1613 SUB 18', '1613sub18'],
    ['Fr. 1613Sub18', '1613sub18'],
    ['1613a sub 2-b*', '1613Asub2-B*'],
    ['fr m9931', 'M9931'],
  ])('keeps %j as %j', (typed, kept) => {
    expect(normalizeFr(typed)).toBe(kept)
  })
})

// The edges of the two cleanings: space of every kind round a hyphen, runs
// of hyphens, and where a seal shade is and is not one.
describe('normalizeFr at its edges', () => {
  it.each([
    ['', ''],
    ['   ', ''],
    ['-', '-'],
    [' - ', '-'],
    ['9907\t-\tl', '9907-L'],
    ['9907  -\n l', '9907-L'],
    [`9907${NBSP}-${EM_SPACE}l`, '9907-L'],
    ['9907 - - l', '9907--L'],
    ['9907--l', '9907--L'],
    ['- 9907', '-9907'],
    ['9907 -', '9907-'],
    ['99 07', '99 07'],
    ['9908-b\tLgS', '9908-B LGS'],
    ['9908-b \n dGs', '9908-B DGS'],
    [`9908-b${NBSP}lgs`, '9908-B LGS'],
    ['9908 - b  lgs', '9908-B LGS'],
    // No space before the letters: not a shade, and cleaned as a district.
    ['9908-blgs', '9908-BLGS'],
    ['lgs', 'lgs'],
    ['9908-b gs', '9908-B GS'],
    // Only the letters at the very end are a shade.
    ['9908-b lgs dgs', '9908-B LGS DGS'],
    ['9908-b lgs x', '9908-B LGS X'],
    // The space before a digit after the label is any script's.
    [`Fr.${NBSP}9907`, '9907'],
  ])('keeps %j as %j', (typed, kept) => {
    expect(normalizeFr(typed)).toBe(kept)
  })
})

describe('frProblem', () => {
  it.each([
    '1',
    '9',
    '9901',
    '9901-L',
    '9901-A*',
    '12A',
    '12A-B',
    '9907-Em',
    '9907-Em*',
    '9901m',
    '9908-B LGS',
    '9908-B DGS',
    '9908-B* LGS',
    '9908-Em* DGS',
    '9908 LGS',
    'M9901',
    'M9901r',
    'M9952m',
    '1613sub18',
    '1613Asub2-B*',
    '1613sub18 LGS',
    // A 1929 National Bank Note's type, as PMG writes it: Fr. 1801-1.
    '1801-1',
    '1801-2',
    '1801-1*',
  ])('passes %j', (number) => {
    expect(frProblem(number)).toBeNull()
  })

  it.each([
    ['', 'needed'],
    ['9907-', 'hyphen'],
    ['99070-L', '5 digits'],
    ['9907-M', 'form'],
    ['9907-LL', 'form'],
    ['9907-Lmm', 'form'],
    ['9907-mL', 'form'],
    ['9908-B XGS', 'form'],
    ['9908-BLGS', 'form'],
    ['9908-B LGS*', 'form'],
    ['L-9907', 'form'],
    ['99 07', 'form'],
    // Digits are 0 to 9 only: full-width or other scripts' digits are not a
    // number's.
    [`${FULL_WIDTH_9}${FULL_WIDTH_9}${FULL_WIDTH_0}${FULL_WIDTH_7}-L`, 'form'],
    [ARABIC_INDIC_9907, 'form'],
    // Nothing may follow the number, a line break included.
    ['9907-L\n', 'form'],
    // An M is a certificate's only before the digits, and only one.
    ['MM9901', 'form'],
    ['M', 'form'],
    ['9901M2', 'form'],
    ['M99010', '5 digits'],
    // A National's type is 1 or 2, one digit, never beside a district.
    ['1801-3', 'form'],
    ['1801-0', 'form'],
    ['1801-12', 'form'],
    ['1801-1m', 'form'],
    ['1801-A1', 'form'],
    ['1801-1-A', 'form'],
  ])('names the slip in %j', (number, says) => {
    expect(frProblem(number)).toContain(says)
  })
})

// backend/tests' `fr_variety` cases.
describe('frVariety', () => {
  it.each([
    ['1613', ''],
    ['1613N', 'N'],
    ['1613sub18', 'sub18'],
    ['1613Asub2-B*', 'Asub2'],
    ['9907-E', ''],
    ['M801r', 'r'],
  ])('reads the variety of %j as %j', (number, variety) => {
    expect(frVariety(number)).toBe(variety)
  })
})

// The mule half of backend/tests' `fr_traits` cases.
describe('isMuleNumber', () => {
  it.each([
    ['9907-Em', true],
    ['9907-Em*', true],
    ['9907-Em LGS', true],
    ['9907-Em* DGS', true],
    ['9907m', true],
    ['9907-E', false],
    ['9907-E*', false],
    ['9907-L LGS', false],
    ['M9901', false],
  ])('reads %j as a mule: %s', (number, mule) => {
    expect(isMuleNumber(number)).toBe(mule)
  })
})
