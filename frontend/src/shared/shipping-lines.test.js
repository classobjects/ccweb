// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { shippingLines } from './shipping-lines'

describe('shippingLines', () => {
  it('takes the insurance out of the shipping, so the two add up to it', () => {
    expect(shippingLines('9.55', '4.55')).toEqual([
      ['Shipping', '5.00'],
      ['Insurance', '4.55'],
    ])
  })

  it('shows the shipping alone, as it came, with no insurance', () => {
    expect(shippingLines('5.00', '0.00')).toEqual([['Shipping', '5.00']])
    expect(shippingLines('5.00', undefined)).toEqual([['Shipping', '5.00']])
  })

  it('shows free shipping beside the insurance charged', () => {
    expect(shippingLines('4.50', '4.50')).toEqual([
      ['Shipping', '0.00'],
      ['Insurance', '4.50'],
    ])
  })
})
