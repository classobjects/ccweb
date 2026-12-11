// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { afterEach, describe, expect, it } from 'vitest'

import * as paypalModule from './paypal'
import { loadPayPal, removePayPal } from './paypal'

/** The PayPal script tags now in the page. */
function scripts() {
  return [...document.querySelectorAll('script[data-ccweb-paypal]')]
}

/** Make the newest script tag report that it loaded, with `window.paypal` set. */
function finishLoading(sdk = { name: 'sdk' }) {
  const tag = scripts().at(-1)
  window.paypal = sdk
  tag.dispatchEvent(new Event('load'))
  return sdk
}

afterEach(() => {
  for (const tag of scripts()) tag.remove()
  delete window.paypal
})

describe('loadPayPal', () => {
  it('injects the checkout script once and hands back window.paypal', async () => {
    const first = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    const again = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    expect(scripts()).toHaveLength(1)
    const url = new URL(scripts()[0].src)
    expect(url.origin + url.pathname).toBe('https://www.paypal.com/sdk/js')
    expect(url.searchParams.get('client-id')).toBe('cid')
    expect(url.searchParams.get('components')).toBe('buttons,card-fields')
    expect(url.searchParams.get('enable-funding')).toBe('venmo')
    expect(url.searchParams.get('currency')).toBe('USD')
    expect(url.searchParams.get('intent')).toBe('capture')
    const sdk = finishLoading()
    expect(await first).toBe(sdk)
    expect(await again).toBe(sdk)
    // Loaded already: a third call adds nothing.
    expect(await loadPayPal({ clientId: 'cid', purpose: 'checkout' })).toBe(sdk)
    expect(scripts()).toHaveLength(1)
  })

  it('replaces the script and window.paypal when the parameters differ', async () => {
    const first = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    finishLoading({ name: 'one' })
    await first
    const second = loadPayPal({ clientId: 'cid', purpose: 'vault', idToken: 'tok' })
    expect(window.paypal).toBeUndefined()
    expect(scripts()).toHaveLength(1)
    const tag = scripts()[0]
    expect(tag.getAttribute('data-user-id-token')).toBe('tok')
    const url = new URL(tag.src)
    expect(url.searchParams.get('components')).toBe('buttons,card-fields')
    expect(url.searchParams.get('enable-funding')).toBeNull()
    finishLoading({ name: 'two' })
    expect(await second).toEqual({ name: 'two' })
  })

  it('treats a new id token as a new parameter set', async () => {
    const first = loadPayPal({ clientId: 'cid', purpose: 'vault', idToken: 'a' })
    finishLoading({ name: 'a' })
    await first
    const second = loadPayPal({ clientId: 'cid', purpose: 'vault', idToken: 'b' })
    expect(scripts()).toHaveLength(1)
    expect(scripts()[0].getAttribute('data-user-id-token')).toBe('b')
    finishLoading({ name: 'b' })
    expect(await second).toEqual({ name: 'b' })
  })

  it('sets no user id token attribute for checkout', () => {
    loadPayPal({ clientId: 'cid', purpose: 'checkout' }).catch(() => {})
    expect(scripts()[0].hasAttribute('data-user-id-token')).toBe(false)
  })

  it('rejects with a readable error when the script cannot load, then may try again', async () => {
    const failed = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    scripts()[0].dispatchEvent(new Event('error'))
    await expect(failed).rejects.toThrow(/PayPal could not be loaded/)
    expect(scripts()).toHaveLength(0)

    const retry = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    expect(scripts()).toHaveLength(1)
    const sdk = finishLoading()
    expect(await retry).toBe(sdk)
  })

  it('keeps the id token nowhere but the script attribute', async () => {
    const loading = loadPayPal({ clientId: 'cid', purpose: 'vault', idToken: 'SECRET' })
    finishLoading()
    await loading
    // Nothing the module exports holds it, and the attribute is its one home.
    for (const exported of Object.values(paypalModule)) {
      expect(typeof exported).toBe('function')
      expect(String(exported)).not.toContain('SECRET')
    }
    expect(document.head.innerHTML.match(/SECRET/g)).toHaveLength(1)
    expect(scripts()[0].getAttribute('data-user-id-token')).toBe('SECRET')
    // The same token is no reload; leaving removes the script and the token.
    expect(
      await loadPayPal({ clientId: 'cid', purpose: 'vault', idToken: 'SECRET' }),
    ).toBe(window.paypal)
    expect(scripts()).toHaveLength(1)
    removePayPal()
    expect(document.documentElement.outerHTML).not.toContain('SECRET')
    expect(window.paypal).toBeUndefined()
  })

  it('rejects, removes the tag and tries again when the script defines no SDK', async () => {
    const first = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    scripts()[0].dispatchEvent(new Event('load'))
    await expect(first).rejects.toThrow(/PayPal could not be loaded/)
    expect(scripts()).toHaveLength(0)

    const retry = loadPayPal({ clientId: 'cid', purpose: 'checkout' })
    expect(scripts()).toHaveLength(1)
    const sdk = finishLoading()
    expect(await retry).toBe(sdk)
  })
})
