// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// The population a certificate's row holds, and how a row becomes what the
// API takes: shared by `CertPopulation` and the item editor's Save.

/** A count as the form holds it: '' for none. */
export const shown = (value) =>
  value === null || value === undefined ? '' : String(value)

/** A row's draft as the API takes it: blanks as null, counts as numbers. */
export function bodyOf(draft) {
  const count = (text) => (text.trim() === '' ? null : Number(text.trim()))
  return {
    pop_at_grade: count(draft.pop_at_grade),
    pop_higher: count(draft.pop_higher),
    pop_as_of: draft.pop_as_of === '' ? null : draft.pop_as_of,
  }
}

/** Whether a count box holds something other than a whole number of 0 or more. */
export const badCount = (text) => text.trim() !== '' && !/^\d+$/.test(text.trim())

export const BAD_COUNT = 'Counts are whole numbers, 0 or more.'

/** Whether a draft holds nothing at all. */
const blank = (draft) =>
  draft.pop_at_grade.trim() === '' &&
  draft.pop_higher.trim() === '' &&
  draft.pop_as_of === ''

/**
 * The populations typed for certificates that were not yet saved (`pending`,
 * by number), to record once the item's Save has made them: each that the
 * item now has (`savedNumbers`) and that holds something, as
 * `[number, body]`. Throws, naming the certificate, on a count that is not a
 * whole number, so the editor can say so with whatever else failed.
 */
export function populationsToSave(pending, savedNumbers) {
  const saved = new Set(savedNumbers)
  return Object.entries(pending)
    .filter(([number, draft]) => saved.has(number) && !blank(draft))
    .map(([number, draft]) => {
      if (badCount(draft.pop_at_grade) || badCount(draft.pop_higher)) {
        throw new Error(`${number}: counts are whole numbers, 0 or more.`)
      }
      return [number, bodyOf(draft)]
    })
}
