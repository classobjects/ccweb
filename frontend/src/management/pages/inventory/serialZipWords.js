// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/** The words a ZIP code adds to a description: "ZIP Code 10001, New York County, NY." */
export function zipWords(zip) {
  return `ZIP Code ${zip.code}, ${zip.place}.`
}

/** `description` with `words` after it, as a sentence of its own. */
export function withWords(description, words) {
  const text = (description ?? '').trimEnd()
  if (!text) return words
  return /[.!?]$/.test(text) ? `${text} ${words}` : `${text}. ${words}`
}
