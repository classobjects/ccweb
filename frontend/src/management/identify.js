// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import {
  bankFieldsOfType,
  fieldFitsKind,
  isCurrencyKind,
  noteFieldAsked,
} from '../shared/kinds'

/**
 * The fields that identify a piece of this kind, in the order they are
 * written: "Series 1934-A $5" and its serial and plates for a note, "1921-D
 * $1" for anything else. Entry starts with these, and most other classifiers
 * follow from them (`docs/specs/identify-first-entry-design.md`).
 *
 * Whether the kind has a mint is asked of `fieldFitsKind`, the one list of
 * which fields are a coin's. A National Bank Note (`noteType`) is asked its
 * charter, bank and town too, a Federal Reserve Bank Note its bank and town:
 * they identify one as much as its serial does. A bearer bond has a year,
 * a face value and a number, but no series letter or plates.
 */
export function identifyKeys(kind, noteType = null) {
  return isCurrencyKind(kind)
    ? [
        'series_year',
        'series_letter',
        'denomination',
        'serial_number',
        'face_plate_number',
        'back_plate_number',
        ...bankFieldsOfType(noteType),
      ].filter((key) => noteFieldAsked(noteType, key))
    : ['year_start', ...(fieldFitsKind('mint', kind) ? ['mint'] : []), 'denomination']
}

/**
 * Whether stored years are a range rather than one year -- the server's
 * rule (`app/years.py`, `is_single`): one year is stored as start == end, and
 * a few older items as a start with no end; both are one year. Any other end
 * makes a range, an end with no start among them, since one Year box would
 * hide it. Compared as numbers: a year typed is text, a stored one a number.
 */
export function isYearRange(start, end) {
  if (end == null) return false
  return start == null || Number(start) !== Number(end)
}

//: The facts that are numbers; the rest cross as text.
export const NUMBERS = new Set(['series_year', 'year_start', 'charter_number'])

/** An item's identifying facts as the section's text, blank for unknown. */
export function identifyValues(item) {
  return Object.fromEntries(
    identifyKeys(item.item_kind, item.note_type).map((key) => [
      key,
      item[key] == null ? '' : String(item[key]),
    ]),
  )
}

/** A typed value as the API takes it: trimmed, a number where one, blank null. */
function sent(key, text) {
  const trimmed = (text ?? '').trim()
  if (trimmed === '') return null
  return NUMBERS.has(key) ? Number(trimmed) : trimmed
}

/**
 * The facts that moved, and what each was, as `PATCH /api/inventory/{id}`
 * takes them: the change and its `base`, so a save merges field by field
 * rather than overwriting whatever else changed meanwhile.
 *
 * A coin's year is one year, so it moves as both ends -- the editor's rule.
 */
export function identifyChanges(item, values) {
  const changes = {}
  const base = {}
  for (const key of identifyKeys(item.item_kind, item.note_type)) {
    const before = item[key] ?? null
    const after = sent(key, values[key])
    if (after === before) continue
    changes[key] = after
    base[key] = before
    if (key === 'year_start') {
      changes.year_end = after
      base.year_end = item.year_end ?? null
    }
  }
  return { changes, base }
}
