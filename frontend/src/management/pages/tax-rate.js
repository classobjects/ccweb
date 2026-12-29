// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

//: 0..1 with up to 4 decimal places, the leading digit optional -- the server
//: (a Pydantic `Decimal`) accepts ".0635" exactly as it accepts "0.0635".
const RATE = /^(1(\.0{1,4})?|0?\.\d{1,4}|0)$/

/** Whether `text` is a tax rate the schema accepts: 0..1, up to 4 places. */
export function isValidRate(text) {
  return RATE.test(text.trim())
}
