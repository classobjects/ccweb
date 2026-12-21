// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest'
import { isSold } from './sold-state'

describe('isSold', () => {
  it('is true when the server says the entry sold', () => {
    expect(isSold({ is_sold: true, quantity_available: 1 })).toBe(true)
  })

  it('is false for an entry still for sale, or one that does not say', () => {
    expect(isSold({ is_sold: false, quantity_available: 3 })).toBe(false)
    expect(isSold({ quantity_available: 3 })).toBe(false)
  })
})
