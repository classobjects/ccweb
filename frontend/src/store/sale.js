// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * A store sale's figures, worked out in whole cents.
 *
 * A plain module rather than an export from `SalePrice.jsx`: a component
 * module that also exports something else breaks Fast Refresh
 * (`react-refresh/only-export-components` -- see `docs/code-quality.md`).
 */
import { isMoney, toCents } from '../shared/cents'

/**
 * How much below `regular` the `price` is, as a whole percent rounded down,
 * so the store never claims more off than there is: 200.00 down to 150.00 is
 * 25, 3.00 down to 2.00 is 33. Null when either is not an amount, or when
 * nothing is off.
 *
 * In cents, never through a float: the division is of whole numbers, and
 * `Math.floor` of a non-negative quotient is the rounding asked for.
 */
export function percentOff(regular, price) {
  if (!isMoney(regular) || !isMoney(price)) return null
  const was = toCents(regular)
  const now = toCents(price)
  if (was <= 0 || now >= was) return null
  return Math.floor(((was - now) * 100) / was)
}
