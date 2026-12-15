// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { afterEach, describe, expect, it, vi } from 'vitest'

import { DEFAULT_SHOP_NAME, contactFrom, phoneShown, siteFrom } from './site'

afterEach(() => vi.unstubAllEnvs())

describe('siteFrom', () => {
  it('takes the name and owner from the settings', () => {
    expect(
      siteFrom({ VITE_SHOP_NAME: 'Example Mint', VITE_SHOP_OWNER: 'Example Mint LLC' }),
    ).toEqual({ shopName: 'Example Mint', shopOwner: 'Example Mint LLC' })
  })

  it.each([
    ['nothing set', {}],
    ['blank settings', { VITE_SHOP_NAME: '  ', VITE_SHOP_OWNER: '' }],
  ])('is a neutral name and no owner for %s', (_case, env) => {
    expect(siteFrom(env)).toEqual({ shopName: DEFAULT_SHOP_NAME, shopOwner: '' })
    expect(DEFAULT_SHOP_NAME).toBe('Coin Shop')
  })
})

describe('contactFrom', () => {
  it('offers the email and the phone, grouped for reading, with a call address', () => {
    expect(
      contactFrom({
        VITE_SHOP_EMAIL: ' help@example.com ',
        VITE_SHOP_PHONE: '+18605550100',
      }),
    ).toEqual({
      email: 'help@example.com',
      phone: '+1 860-555-0100',
      tel: '+18605550100',
    })
  })

  it('is blank for what is not set', () => {
    expect(contactFrom({})).toEqual({ email: '', phone: '', tel: '' })
  })

  it('shows a number of another country as written, calling its digits', () => {
    expect(phoneShown('+44 20 7946 0958')).toBe('+44 20 7946 0958')
    expect(contactFrom({ VITE_SHOP_PHONE: '+44 20 7946 0958' }).tel).toBe(
      '+442079460958',
    )
  })
})

describe('SHOP_NAME and SHOP_OWNER', () => {
  it("are the build's settings", async () => {
    vi.stubEnv('VITE_SHOP_NAME', 'Example Mint')
    vi.stubEnv('VITE_SHOP_OWNER', 'Example Mint LLC')
    vi.resetModules()
    const site = await import('./site')
    expect(site.SHOP_NAME).toBe('Example Mint')
    expect(site.SHOP_OWNER).toBe('Example Mint LLC')
  })
})
