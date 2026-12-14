// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { idFrom } from './ids'

describe('idFrom', () => {
  it.each([
    ['7', 7],
    ['123456', 123456],
    ['0', null],
    ['07', null],
    ['-3', null],
    ['1.5', null],
    ['abc', null],
    ['', null],
    [null, null],
    [undefined, null],
    ['99999999999999999999', null],
  ])('reads %j as %j', (value, expected) => {
    expect(idFrom(value)).toBe(expected)
  })
})
