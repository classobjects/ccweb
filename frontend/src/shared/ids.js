// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/**
 * A positive whole number read from the address (`?offer=7`), or null for
 * anything else: blank, zero, a leading zero, a sign, a fraction, or a number
 * too large to hold exactly.
 */
export function idFrom(value) {
  if (!/^[1-9]\d*$/.test(value ?? '')) return null
  const number = Number(value)
  return Number.isSafeInteger(number) ? number : null
}
