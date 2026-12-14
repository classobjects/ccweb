// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Money arrives from the API as a decimal string (NUMERIC in Postgres).
// Format for display only -- never do arithmetic on the formatted value; sum
// in cents (`shared/cents.js`) and format the result.

const DECIMAL = /^-?\d+(\.\d+)?$/

//: One formatter per currency, built on first use.
const formatters = new Map()

/**
 * The en-US currency formatter for an ISO code, kept after its first use.
 * Throws for a code `Intl` does not know, which `money` handles.
 */
function formatterFor(currencyCode) {
  if (!formatters.has(currencyCode)) {
    formatters.set(
      currencyCode,
      new Intl.NumberFormat('en-US', { style: 'currency', currency: currencyCode }),
    )
  }
  return formatters.get(currencyCode)
}

/**
 * A money amount as a person reads it: `money('1234.5')` is `$1,234.50`.
 *
 * The decimal string is handed to `Intl.NumberFormat` as a string, which
 * formats it exactly rather than through a JavaScript number -- so a figure
 * too precise for a float is never rounded on the way to the screen.
 * Anything that is not a plain decimal renders as `--`, not as `$NaN`.
 *
 * `currencyCode` is the ISO code the amount is in. Listings and catalog
 * items carry one (`currency`); pass it where the data has it. USD is only
 * the default for shapes that carry none -- orders today. A code `Intl`
 * does not recognize is shown as written beside the amount.
 */
export function money(value, currencyCode = 'USD') {
  const text = typeof value === 'number' ? String(value) : String(value ?? '').trim()
  if (!DECIMAL.test(text)) return '--'
  const code = currencyCode || 'USD'
  try {
    return formatterFor(code).format(text)
  } catch {
    // Not an ISO 4217 code -- currencies are an admin-edited vocabulary, and
    // Intl refuses anything it does not know. The amount and the code as
    // stored, rather than a page that fails to render.
    return `${text} ${code}`
  }
}

/**
 * A moment as a person reads it, date and time in their own zone and locale:
 * for an event's timestamp, where the time of day matters. '' when absent.
 */
export function dateTime(value) {
  if (!value) return ''
  return new Date(value).toLocaleString()
}

/**
 * A moment as the shop shows it to a buyer: the short date `date` gives,
 * then the time to the minute -- `Dec 15, 2026, 10:03 AM`, in their own
 * zone. For a deadline or a step in a negotiation, where the hour matters
 * and seconds are noise. '' when absent.
 */
export function dateMinute(value) {
  if (!value) return ''
  return new Date(value).toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/**
 * Today as `YYYY-MM-DD`, as the operator's own calendar shows it -- built from
 * local getters rather than `toISOString()`, which reports UTC's date. Someone
 * at work at 11pm in a zone behind UTC is not working "tomorrow". The
 * backend's `refuse_future` (`routers/_resolve.py`) is the other half: its
 * bound is UTC's today plus one day, so this is never itself refused.
 */
export function todayLocal() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/**
 * A calendar day (`2026-12-31`) as a month and day: `Dec 31`. For a day
 * near enough that its year goes without saying, as a sale's last day does.
 * Read as that local day, for the reason `date` gives. '' when absent or not
 * a calendar day.
 */
export function monthDay(value) {
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value ?? '')
  if (!day) return ''
  return new Date(
    Number(day[1]),
    Number(day[2]) - 1,
    Number(day[3]),
  ).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

/** A day as a person reads it: `Sep 23, 2026` in en-US. '' when absent. */
export function date(value) {
  if (!value) return ''
  // A calendar day ("2026-09-23") is read as that day here. `new Date` reads
  // it as midnight UTC, which west of Greenwich is still the day before, so
  // the date would show a day early in the owner's time zone.
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  const when = day
    ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]))
    : new Date(value)
  return when.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}
