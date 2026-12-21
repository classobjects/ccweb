// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * The NGC certs page's decisions, apart from its markup: which change each
 * previewed certificate starts with ticked, and what Apply sends.
 *
 * A row is the preview's (`NgcCertRowOut`): a certificate's readings now,
 * and the saved page's (`new_*`), read on `read` -- or, for a page saved
 * with no day, on the day the owner gives for those. The population and the
 * price guide are readings with a day: one is ticked when the certificate
 * holds none, or one read no later than the page; one read later than the
 * page starts unticked, both shown; one already recorded as the page has it
 * is not offered. The image addresses are offered as on the PMG certs page
 * (`imagesState`). A certificate NGC did not find offers nothing.
 */
import { imagesState } from './pmg-certs'

export { imagesState }

/** A row's key: a coin can hold more than one certificate. */
export function rowKey(row) {
  return `${row.item_id}:${row.cert_number}`
}

/** The day the row's page was read: its own, or the one given for undated pages. */
export function readDay(row, undatedDay) {
  return row.read ?? undatedDay ?? ''
}

/** Whether a page has a price guide value to write. */
function hasPrice(row) {
  return row.found && row.new_price_guide !== null && row.new_price_guide !== undefined
}

/** Whether a page has a population to write: at least the count in the grade. */
function hasPopulation(row) {
  return (
    row.found && row.new_pop_at_grade !== null && row.new_pop_at_grade !== undefined
  )
}

/**
 * What a reading on the page is to the one recorded: `none` (the page gives
 * none), `same` (recorded so, the same day), `fill` (none recorded),
 * `newer` (the page's day is not before the one recorded) or `older` (the
 * one recorded was read after the page).
 */
function readingState(offered, same, recorded, recordedOn, day) {
  if (!offered) return 'none'
  if (same && recordedOn === day) return 'same'
  if (!recorded) return 'fill'
  if (recordedOn && day && recordedOn > day) return 'older'
  return 'newer'
}

/** The population's state on the row (`readingState`). */
export function populationState(row, undatedDay) {
  return readingState(
    hasPopulation(row),
    row.pop_at_grade === row.new_pop_at_grade &&
      (row.pop_higher ?? null) === (row.new_pop_higher ?? null),
    row.pop_at_grade !== null && row.pop_at_grade !== undefined,
    row.pop_as_of ?? null,
    readDay(row, undatedDay),
  )
}

/** The price guide's state on the row (`readingState`). */
export function priceState(row, undatedDay) {
  const recorded = row.price_guide !== null && row.price_guide !== undefined
  return readingState(
    hasPrice(row),
    recorded && Number(row.price_guide) === Number(row.new_price_guide),
    recorded,
    row.price_guide_as_of ?? null,
    readDay(row, undatedDay),
  )
}

/** The image addresses' state; none for a certificate NGC did not find. */
export function ngcImagesState(row) {
  return row.found ? imagesState(row) : 'none'
}

const OFFERED = ['fill', 'newer', 'older']
const TICKED = ['fill', 'newer']

/** Each row's starting ticks, by `rowKey`. */
export function initialChoices(rows, undatedDay) {
  return Object.fromEntries(
    rows.map((row) => [
      rowKey(row),
      {
        population: TICKED.includes(populationState(row, undatedDay)),
        price: TICKED.includes(priceState(row, undatedDay)),
        images: ngcImagesState(row) === 'fill',
      },
    ]),
  )
}

/**
 * The changes Apply sends: one per certificate with anything ticked,
 * carrying the values the preview read and the day they were read -- the
 * price guide and image addresses as they were held too, so one changed
 * since is refused rather than overwritten.
 */
export function changesFor(rows, choices, undatedDay) {
  const changes = []
  for (const row of rows) {
    const chosen = choices[rowKey(row)] ?? {}
    const population =
      chosen.population && OFFERED.includes(populationState(row, undatedDay))
    const price = chosen.price && OFFERED.includes(priceState(row, undatedDay))
    const images = chosen.images && ['fill', 'differs'].includes(ngcImagesState(row))
    if (!population && !price && !images) continue
    const change = {
      item_id: row.item_id,
      cert_number: row.cert_number,
      read: readDay(row, undatedDay),
    }
    if (population) {
      change.population = {
        pop_at_grade: row.new_pop_at_grade,
        pop_higher: row.new_pop_higher ?? null,
      }
    }
    if (price) {
      change.price_guide = {
        price_guide: row.new_price_guide,
        was_price_guide: row.price_guide ?? null,
        was_price_guide_as_of: row.price_guide_as_of ?? null,
      }
    }
    if (images) {
      change.images = {
        front_url: row.new_image_front_url,
        back_url: row.new_image_back_url,
        was_front_url: row.image_front_url ?? null,
        was_back_url: row.image_back_url ?? null,
      }
    }
    changes.push(change)
  }
  return changes
}
