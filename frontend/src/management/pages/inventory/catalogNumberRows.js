// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Its own module, apart from CatalogNumbers.jsx: a component module that
// also exports a plain function defeats Fast Refresh.

/**
 * A copy of `changes` with its catalog numbers' unfinished rows dropped: a
 * row with no number, as one just added and left empty.
 */
export function catalogNumbersCleaned(changes) {
  if (!Array.isArray(changes.catalog_numbers)) return changes
  return {
    ...changes,
    catalog_numbers: changes.catalog_numbers
      .map((row) => ({ catalog: row.catalog, number: row.number.trim() }))
      .filter((row) => row.number),
  }
}
