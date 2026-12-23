// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { centsOrZero, fromCents } from './cents'

/**
 * The shipping charged as the lines to show: `[label, amount]` pairs.
 *
 * The server's shipping figure holds the insurance within it (`insurance`
 * says how much), so the two shown lines add up to it. With no insurance
 * there is one line, the shipping as it came.
 */
export function shippingLines(shipping, insurance) {
  const covered = centsOrZero(insurance)
  if (covered === 0) return [['Shipping', shipping]]
  return [
    ['Shipping', fromCents(centsOrZero(shipping) - covered)],
    ['Insurance', insurance],
  ]
}
