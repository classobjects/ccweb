// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { percentOff } from './sale'

describe('percentOff', () => {
  it('is a whole percent, rounded down', () => {
    expect(percentOff('200.00', '150.00')).toBe(25)
    expect(percentOff('3.00', '2.00')).toBe(33)
    expect(percentOff('100.00', '0.01')).toBe(99)
    expect(percentOff('100.00', '99.99')).toBe(0)
  })

  it('is null when nothing is off, or a figure is not an amount', () => {
    expect(percentOff('100.00', '100.00')).toBeNull()
    expect(percentOff('100.00', '120.00')).toBeNull()
    expect(percentOff(null, '100.00')).toBeNull()
    expect(percentOff('0.00', '0.00')).toBeNull()
  })
})
