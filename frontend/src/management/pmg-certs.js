// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * The PMG certs page's decisions, apart from its markup: which change each
 * previewed note starts with ticked, and what Apply sends.
 *
 * A row is the preview's (`PmgCertRowOut`): a note's population and bank
 * now, and the cert page's (`new_*`). Population is ticked wherever the page
 * gives one. A bank is ticked only where it fills empty fields; one that
 * would replace a different value starts unticked, both shown, for the owner
 * to choose; one already recorded as the page has it is not offered. The
 * certificate's image addresses are offered the same way.
 *
 * A note matched by serial (`matched_by: 'serial'`) holds no certificate
 * yet: recording PMG's on it is a choice of its own, ticked, and its other
 * changes go only with it, since the population is written to that
 * certificate. The grade PMG's maps to, offered to a note with none, starts
 * unticked.
 */

/** The calendar day `ms` falls on in Eastern time, as `2026-12-04`. */
export function easternDay(ms) {
  // en-CA writes a date as year-month-day, the form a date input takes.
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(ms))
}

/** A row's key: a note can hold more than one certificate. */
export function rowKey(row) {
  return `${row.item_id}:${row.cert_number}`
}

/**
 * What the page says of the note's bank: `none` (it names no bank), `same`
 * (already recorded so), `fill` (the note's bank and town are empty) or
 * `differs` (the note holds something else).
 */
export function bankState(row) {
  if (!row.new_bank_name) return 'none'
  const name = row.bank_name ?? null
  const town = row.bank_town ?? null
  if (name === row.new_bank_name && town === row.new_bank_town) return 'same'
  if (!name && !town) return 'fill'
  return 'differs'
}

/**
 * What the page says of the certificate's image addresses, as `bankState`
 * says of a bank: `none` (it links no image of the note), `same`, `fill`
 * (the certificate holds none -- a note matched by serial, or one imported
 * before the addresses were kept) or `differs`.
 */
export function imagesState(row) {
  if (!row.new_image_front_url || !row.new_image_back_url) return 'none'
  const front = row.image_front_url ?? null
  const back = row.image_back_url ?? null
  if (front === row.new_image_front_url && back === row.new_image_back_url)
    return 'same'
  if (!front && !back) return 'fill'
  return 'differs'
}

/** Whether the page gives a population to write. */
export function hasPopulation(row) {
  return row.new_pop_at_grade !== null && row.new_pop_higher !== null
}

/** Each row's starting ticks, by `rowKey`. */
export function initialChoices(rows) {
  return Object.fromEntries(
    rows.map((row) => [
      rowKey(row),
      {
        population: hasPopulation(row),
        bank: bankState(row) === 'fill',
        images: imagesState(row) === 'fill',
        record: row.matched_by === 'serial',
        grade: false,
      },
    ]),
  )
}

/**
 * The changes Apply sends: one per note with anything ticked, carrying the
 * values the preview read -- the bank and image addresses as they were held
 * too, so one changed since is refused rather than overwritten.
 */
export function changesFor(rows, choices) {
  const changes = []
  for (const row of rows) {
    const chosen = choices[rowKey(row)] ?? {}
    const bySerial = row.matched_by === 'serial'
    if (bySerial && !chosen.record) continue
    const population = chosen.population && hasPopulation(row)
    const bank = chosen.bank && ['fill', 'differs'].includes(bankState(row))
    const images = chosen.images && ['fill', 'differs'].includes(imagesState(row))
    if (!bySerial && !population && !bank && !images) continue
    const change = { item_id: row.item_id, cert_number: row.cert_number }
    if (bySerial) {
      const grade = Boolean(chosen.grade && row.new_grade)
      change.record_cert = {
        serial: row.serial,
        grade: grade ? row.new_grade : null,
        grade_designation: grade ? (row.new_grade_designation ?? null) : null,
      }
    }
    if (population) {
      change.population = {
        pop_at_grade: row.new_pop_at_grade,
        pop_higher: row.new_pop_higher,
      }
    }
    if (bank) {
      change.bank = {
        bank_name: row.new_bank_name,
        bank_town: row.new_bank_town,
        was_bank_name: row.bank_name ?? null,
        was_bank_town: row.bank_town ?? null,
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
