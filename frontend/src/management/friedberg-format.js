// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * The shape of a Friedberg number, checked as one is typed.
 *
 * The same rule as `backend/app/fr_format.py`, which is the one that holds:
 * the server cleans and refuses too. This copy says what is wrong before
 * Save is pressed -- a pasted `9907-` for `9907-L`, a stray space, a `Fr. `
 * prefix. Only the form is known here, never which number belongs to which
 * note (`docs/reference-data.md`).
 */

import { withoutTrailing } from '../shared/text'

// `Fr.`, `Fr#`, `FR-`, `Fr. #` -- a label, not part of the number -- taken
// off only where digits follow, or an MPC's M and digits.
const PREFIX = /^fr[\s.#-]*(?=m?\d)/i
// M for a Military Payment Certificate (M801, its replacement M801r), 1 to 4
// digits, an optional letter, a sub-number (sub18, as the catalog numbers a
// variety under its main number: 1613sub18), a district -A to -L, m for a mule
// (9907-Em), * for a star note. In place of a district, -1 or -2 for a 1929
// National Bank Note's Type 1 or Type 2, as PMG writes it (1801-1).
// Then, after a space, LGS or DGS for a light or dark green seal (9908-B LGS).
const FORM = /^M?(\d+)[A-Za-z]?(?:sub\d{1,3})?(?:-[A-L]m?|-[12])?\*?(?: (?:LGS|DGS))?$/
// A seal shade typed at the end, any case and spacing: these three letters
// last, with space before them.
const SHADE_LETTERS = /^(lgs|dgs)$/i
// A district with a mule's m, the star typed either side of it: kept as
// Em*, the m lower-case so capitalizing the district cannot make it a
// second district letter.
const MULE_DISTRICT = /^([a-l])(\*?)m(\*?)$/i
// The optional letter after the digits, kept in capitals: the number is
// unique as text, so 12a and 12A must be one number. An m there is a mule's
// whichever case it was typed in, and stays lower-case, as it does after a
// district. An MPC's M is a capital, and the letter after its digits
// lower-case, as the catalog writes a replacement: M801r.
// Not taken when sub and a digit follow: that s starts a sub-number.
const LETTER = /^([Mm]?)(\d+)(?!sub\d)([A-Za-z]?)/
// sub before a sub-number's digits, any case and spacing: kept as sub,
// lower-case and closed up, so 1613 SUB 18 is 1613sub18.
const SUB = /\s*sub\s*(?=\d)/gi

/**
 * `text` with the space on either side of each hyphen taken out: the space
 * ending what comes before a hyphen and the space starting what follows it.
 * `9907 - L` is `9907-L`. Text with no hyphen is returned as it is.
 */
function closeHyphens(text) {
  const parts = text.split('-')
  const last = parts.length - 1
  return parts
    .map((part, at) => {
      const opened = at > 0 ? part.trimStart() : part
      return at < last ? opened.trimEnd() : opened
    })
    .join('-')
}

/**
 * Where a seal shade typed at the end of `text` begins and which it is --
 * `{ at, letters }`, `at` being where the space before the letters starts --
 * or null when `text` does not end with space and then LGS or DGS.
 */
function shadeAtEnd(text) {
  const letters = text.slice(-3)
  if (!SHADE_LETTERS.test(letters)) return null
  const before = text.slice(0, -3)
  const at = before.trimEnd().length
  return at < before.length ? { at, letters } : null
}

/** The number as it is kept: trimmed, unprefixed, in capitals but a mule's m. */
export function normalizeFr(raw) {
  const trimmed = raw.trim()
  const shade = shadeAtEnd(trimmed)
  if (!shade) return normalizeBase(trimmed)
  return `${normalizeBase(trimmed.slice(0, shade.at))} ${shade.letters.toUpperCase()}`
}

/** The number before any seal shade, cleaned. */
function normalizeBase(raw) {
  const number = closeHyphens(raw.trim().replace(PREFIX, ''))
    .replace(SUB, 'sub')
    .replace(LETTER, (_, mpc, digits, letter) => {
      if (mpc) return `M${digits}${letter.toLowerCase()}`
      const upper = letter.toUpperCase()
      return digits + (upper === 'M' ? 'm' : upper)
    })
  const hyphen = number.indexOf('-')
  if (hyphen === -1) return number
  const head = number.slice(0, hyphen + 1)
  const district = number.slice(hyphen + 1)
  const mule = MULE_DISTRICT.exec(district)
  if (mule) return `${head}${mule[1].toUpperCase()}m${mule[2] || mule[3]}`
  return head + district.toUpperCase()
}

/**
 * Whether `number` (already normalized) is a mule's: an m ending it, before
 * any star and seal shade. `fr_traits` in `fr_format.py`, the mule half.
 */
export function isMuleNumber(number) {
  return withoutTrailing(number.replace(/ (?:LGS|DGS)$/, ''), '*').endsWith('m')
}

// What follows the digits and names a variety: the letter and a
// sub-number. The letter skips the `s` of `sub18`, as LETTER does.
const VARIETY = /^M?\d+((?:(?!sub\d)[A-Za-z])?(?:sub\d{1,3})?)/

/**
 * The variety `number` (already normalized) names -- `N` of `1613N`,
 * `sub18` of `1613sub18` -- or '' for none. `fr_variety` in
 * `fr_format.py`.
 */
export function frVariety(number) {
  return VARIETY.exec(number)?.[1] ?? ''
}

/** Why `number` (already normalized) is not a Friedberg number, or null. */
export function frProblem(number) {
  if (!number) return 'A Friedberg number is needed.'
  if (number.endsWith('-')) {
    return `${number} ends with a hyphen: its district letter or type is missing.`
  }
  const match = FORM.exec(number)
  if (!match) {
    return (
      `${number} is not in the form of a Friedberg number: M for a Military ` +
      "Payment Certificate, then digits, then an optional letter, then sub and up to 3 digits for a sub-number, then -A to -L for a district and m for a mule, or -1 or -2 for a 1929 National's type, then * " +
      'for a star note, then LGS or DGS for a seal shade.'
    )
  }
  if (match[1].length > 4) {
    return `${number} has ${match[1].length} digits; a Friedberg number has 1 to 4.`
  }
  return null
}
