// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// What is read off a certificate's page at the grading service and recorded on
// the certificate: its population, and its price guide value. Each is one
// reading -- its figures and the day they were read -- with its own fields,
// rule and API body, shared by its panel (`CertReadings`) and the item
// editor's Save.
import { isMoney } from '../../../shared/cents'

const blankOr = (text, value) => (text.trim() === '' ? null : value(text.trim()))

const badCount = (text) => text.trim() !== '' && !/^\d+$/.test(text.trim())

// An amount copied off the page keeps its dollar sign and commas: $1,250.00.
const amount = (text) =>
  text
    .trim()
    .replace(/^\$\s*/, '')
    .replaceAll(',', '')

/** How many the service has graded at this grade, and higher. */
export const POPULATION = {
  figures: ['pop_at_grade', 'pop_higher'],
  asOf: 'pop_as_of',
  wrong: (draft) =>
    badCount(draft.pop_at_grade) || badCount(draft.pop_higher)
      ? 'Counts are whole numbers, 0 or more.'
      : null,
  bodyOf: (draft) => ({
    pop_at_grade: blankOr(draft.pop_at_grade, Number),
    pop_higher: blankOr(draft.pop_higher, Number),
    pop_as_of: blankOr(draft.pop_as_of, String),
  }),
}

/** The service's guide value for the piece, in dollars. */
export const PRICE_GUIDE = {
  figures: ['price_guide'],
  asOf: 'price_guide_as_of',
  wrong: (draft) =>
    draft.price_guide.trim() !== '' && !isMoney(amount(draft.price_guide))
      ? 'The price guide is an amount in dollars, such as 142.50.'
      : null,
  bodyOf: (draft) => ({
    price_guide: blankOr(draft.price_guide, amount),
    price_guide_as_of: blankOr(draft.price_guide_as_of, String),
  }),
}

/** What a certificate holds of a reading, as the form holds it: '' for none. */
export function draftFrom(reading, cert) {
  return Object.fromEntries(
    [...reading.figures, reading.asOf].map((key) => [key, String(cert?.[key] ?? '')]),
  )
}

/**
 * The readings typed for certificates that were not yet saved (`pending`, by
 * number), to record once the item's Save has made them: each that the item
 * now has (`savedNumbers`) and that holds something, as `[number, body]`.
 * Throws, naming the certificate, on a figure that breaks the reading's rule,
 * so the editor can say so with whatever else failed.
 */
export function readingsToSave(reading, pending, savedNumbers) {
  const saved = new Set(savedNumbers)
  return Object.entries(pending)
    .filter(
      ([number, draft]) =>
        saved.has(number) && Object.values(draft).some((text) => text.trim() !== ''),
    )
    .map(([number, draft]) => {
      const wrong = reading.wrong(draft)
      if (wrong) throw new Error(`${number}: ${wrong}`)
      return [number, reading.bodyOf(draft)]
    })
}
