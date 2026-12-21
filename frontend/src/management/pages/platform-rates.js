// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * The selling pages' arithmetic: a platform's rates, and an offer's margin.
 *
 * A module of its own, not exports from `Platforms.jsx`: that module
 * exports the page component, and a component module that also exports
 * plain functions breaks Fast Refresh
 * (`react-refresh/only-export-components` -- see
 * `docs/code-quality.md`). Kept here so the pages and their tests can both
 * import the helpers without pulling in React.
 *
 * Every calculation a selling page needs belongs here rather than inline in a
 * component: the numbers are money, they are easy to get subtly wrong, and a
 * helper can be tested against its own table of cases.
 */
import {
  centsOrZero,
  fromCents,
  isMoney,
  signedFromCents,
  toCents,
} from '../../shared/cents'

/** `text` without the zeros it ends in: `'2500'` is `'25'`, `'00'` is `''`. */
export function withoutTrailingZeros(text) {
  let end = text.length
  while (end > 0 && text[end - 1] === '0') end -= 1
  return text.slice(0, end)
}

/** "13.25" (percent, as typed) -> "0.1325"; blank -> null. */
export function percentToFraction(text) {
  const trimmed = String(text ?? '').trim()
  if (trimmed === '') return null
  const [whole, frac = ''] = trimmed.split('.')
  // Shift the decimal point two places left without floating-point error.
  const digits = (whole.padStart(3, '0') + frac).replace(/^0+(?=\d{3})/, '')
  const cut = digits.length - frac.length - 2
  const result = `${digits.slice(0, cut) || '0'}.${digits.slice(cut)}`
  // The zeros the decimal places end in go, and then a point left with
  // nothing after it. Places that are not all digits are left as typed.
  const point = result.lastIndexOf('.')
  const places = result.slice(point + 1)
  const kept = /^\d*$/.test(places) ? withoutTrailingZeros(places) : places
  return result.slice(0, kept === '' ? point : point + 1) + kept || '0'
}

/** "0.1325" -> "13.25"; null -> "". */
export function fractionToPercent(value) {
  if (value === null || value === undefined || value === '') return ''
  const [whole, frac = ''] = String(value).split('.')
  const padded = frac.padEnd(2, '0')
  const shifted = `${whole}${padded.slice(0, 2)}`.replace(/^0+(?=\d)/, '')
  const rest = withoutTrailingZeros(padded.slice(2))
  return rest ? `${shifted}.${rest}` : shifted
}

//: A platform's rate as it is stored: `Numeric(6, 4)`, a fraction between 0
//: and 1, so `0.1325` is 13.25%. Four decimal places exactly, which is what
//: lets a rate be held as a whole number of ten-thousandths. The digits
//: before the point may be left out -- `.05` -- as in every decimal box.
const RATE = /^(\d+(\.\d{1,4})?|\.\d{1,4})$/

/** "0.1325" -> 1325 ten-thousandths. Anything unreadable is no rate at all. */
function rateUnits(rate) {
  const text = String(rate ?? '').trim()
  if (!RATE.test(text)) return 0
  const [whole, frac = ''] = text.split('.')
  return Number(whole) * 10000 + Number(`${frac}0000`.slice(0, 4))
}

/**
 * What the platform takes out of a sale at this price, in whole cents.
 *
 * The two rates are added before the single rounding, rather than each being
 * rounded and the results added: a cent of rounding either way is not worth
 * arguing about, but doing it twice makes the estimate disagree with itself
 * depending on how the platform happens to have recorded the same total.
 */
function feeCents(cents, venue) {
  if (!venue) return 0
  const rate = rateUnits(venue.commission_rate) + rateUnits(venue.processing_rate)
  const fixed = centsOrZero(venue.processing_fixed) + centsOrZero(venue.listing_fee)
  return Math.round((cents * rate) / 10000) + fixed
}

/**
 * Whether anyone has recorded what this platform charges.
 *
 * A recorded zero counts: "this platform takes no commission" is a fact
 * someone entered. An empty column is not that fact -- it is nobody having
 * looked yet -- and the two must not read the same on screen.
 */
export function hasDefaultFees(venue) {
  if (!venue) return false
  return [
    venue.commission_rate,
    venue.processing_rate,
    venue.processing_fixed,
    venue.listing_fee,
  ].some(
    (value) => value !== null && value !== undefined && String(value).trim() !== '',
  )
}

/**
 * The platform's fees on a price, as a decimal string: `'30.82'`.
 *
 * Blank when the price is not an amount, or when the platform has no recorded
 * fees -- a `'0.00'` there would claim the sale costs nothing.
 */
export function estimatedFees(price, venue) {
  if (!isMoney(price) || !hasDefaultFees(venue)) return ''
  return signedFromCents(feeCents(toCents(price), venue))
}

/**
 * What a sale at this price leaves after the platform's fees.
 *
 * Can be negative, and says so: a lot priced under the platform's own fixed
 * fee loses money on every sale, which is exactly what this is here to show.
 */
export function netAfterFees(price, venue) {
  if (!isMoney(price) || !hasDefaultFees(venue)) return ''
  const cents = toCents(price)
  return signedFromCents(cents - feeCents(cents, venue))
}

/**
 * The margin on an offer after the platform's fees, as a percentage to one
 * decimal place: `netMarginPercent('189.00', '120.00', ebay)` is `'20.2'`.
 *
 * Blank -- not `'0'` -- when the margin cannot be known: an item whose cost
 * nobody has recorded yet, or a price of zero. "Sold at cost" and "nobody has
 * costed this" are different facts, and a zero here would report the first
 * when only the second is true. A platform with no recorded fees is charged
 * none, which makes this the gross margin rather than a guess.
 *
 * Whole cents throughout, via `shared/cents.js` and for the reason written
 * there: money crosses the API as a decimal string, and a float cannot hold
 * cents exactly. Only the final division is inexact, and its result is
 * rounded immediately and used for display alone.
 */
export function netMarginPercent(price, costBasis, venue) {
  if (!isMoney(price) || !isMoney(costBasis)) return ''
  const cents = toCents(price)
  return marginFromCents(cents, cents - feeCents(cents, venue), toCents(costBasis))
}

/**
 * What is left of a price once fees and cost are taken out, as a share of
 * the price: a percentage to one decimal place, from whole cents --
 * `marginFromCents(18900, 16410, 12000)` is `'23.3'`.
 *
 * Blank for a price of zero, of which no share can be taken.
 * `netMarginPercent` is this for a price and a platform's default fees;
 * `RecordSaleDialog` uses it for the fees a sale was actually charged.
 */
export function marginFromCents(priceCents, netCents, costCents) {
  if (priceCents === 0) return ''
  return String(Math.round(((netCents - costCents) * 1000) / priceCents) / 10)
}

/**
 * The gross margin on an offer, as a percentage to one decimal place:
 * `marginPercent('189.00', '120.00')` is `'36.5'`.
 *
 * What a listing that has already been made is worth: no platform's fees are
 * deducted, because a listing row carries the price and the cost and nothing
 * about what the sale will cost to make. `netMarginPercent` is the same
 * calculation with a platform's fees taken out, and this is that with none.
 */
export function marginPercent(price, costBasis) {
  return netMarginPercent(price, costBasis, null)
}

//: Past this a price is not a price: the platform's rates and the margin
//: asked for together leave nothing, however much is charged.
const NO_SUCH_PRICE_CENTS = 10_000_000_000

/**
 * The lowest price that leaves at least `marginPercent` after the platform's
 * fees and the item's cost: `priceForMargin('120.00', '20', ebay)`.
 *
 * The margin is the one `netMarginPercent` reports -- what is left of the
 * price once fees and cost are taken out, as a share of the price -- so a
 * price filled from here shows that margin, or just over it, beside it.
 *
 * Blank when there is nothing to work from: an item whose cost nobody has
 * recorded, a cost of zero, a margin that is not a number from 0 up to but
 * not including 100, or rates that leave no price at which it is reached.
 * A platform with no recorded fees is charged none, as `netMarginPercent`
 * charges it.
 */
export function priceForMargin(costBasis, marginPercent, venue) {
  const text = String(marginPercent ?? '').trim()
  if (!isMoney(costBasis) || text === '') return ''
  const cost = toCents(costBasis)
  const want = Number(text)
  if (cost <= 0 || !Number.isFinite(want) || want < 0 || want >= 100) return ''
  // Whether a price leaves the margin: net of fees and cost, against the
  // price's own share. Whole cents on both sides, scaled to avoid a division.
  const meets = (cents) => (cents - feeCents(cents, venue) - cost) * 100 >= want * cents

  let high = cost
  while (!meets(high)) {
    high *= 2
    if (high > NO_SUCH_PRICE_CENTS) return ''
  }
  let low = cost
  while (low < high) {
    const middle = Math.floor((low + high) / 2)
    if (meets(middle)) high = middle
    else low = middle + 1
  }
  // A fee rounded to the cent can make the margin dip for a cent or two as
  // the price rises: step back while the cheaper price still leaves it.
  while (low > cost && meets(low - 1)) low -= 1
  return signedFromCents(low)
}

//: A divisor as the API sends `MARKET_PRICE_DIVISOR`: a plain decimal.
const DIVISOR = /^\d+(\.\d+)?$/

/**
 * The price the Offer dialog suggests: the target price / the divisor,
 * rounded to the cent, half up -- `suggestedPrice('100.00', '0.85')` is
 * `'117.65'` (spec, *One price*).
 *
 * Whole numbers throughout: the target in cents and the divisor as its
 * digits over a power of ten, in BigInt so no product loses a digit. Blank
 * when there is no target, or the divisor is not a number above zero.
 */
export function suggestedPrice(target, divisor) {
  const text = String(divisor ?? '').trim()
  if (!isMoney(target ?? '') || !DIVISOR.test(text)) return ''
  const [whole, frac = ''] = text.split('.')
  const units = BigInt(`${whole}${frac}`)
  if (units === 0n) return ''
  const numerator = BigInt(toCents(target)) * 10n ** BigInt(frac.length)
  // Half up: add half the divisor before the whole division.
  const cents = (2n * numerator + units) / (2n * units)
  return fromCents(Number(cents))
}

/**
 * The lowest price leaving the margin on every one of `venues`: the highest
 * of each one's `priceForMargin`. Blank when any of them has none.
 */
export function priceForMarginOnAll(costBasis, marginPercent, venues) {
  let best = ''
  for (const venue of venues) {
    const price = priceForMargin(costBasis, marginPercent, venue)
    if (price === '') return ''
    if (best === '' || toCents(price) > toCents(best)) best = price
  }
  return best
}
