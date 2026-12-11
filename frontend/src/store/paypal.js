// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Loads PayPal's JavaScript SDK (v5) into the page.

const SDK_URL = 'https://www.paypal.com/sdk/js'
//: Marks the script this module injected, so only it is ever removed.
const MARK = 'data-ccweb-paypal'

//: The parameter set now loading or loaded, and its promise.
let current = null

/**
 * The SDK's query string for one purpose.
 *
 * `checkout` pays for an order: buttons and card fields, Venmo offered where
 * PayPal allows it. `vault` saves a payment method without a purchase
 * (PayPal's "save without purchase" guide, SDK v5): the buyer's id token goes
 * in the script's `data-user-id-token`, not the URL, and Venmo is not offered.
 */
function query(clientId, purpose) {
  const params = new URLSearchParams({
    'client-id': clientId,
    components: 'buttons,card-fields',
  })
  if (purpose === 'checkout') {
    params.set('enable-funding', 'venmo')
    params.set('currency', 'USD')
    params.set('intent', 'capture')
  }
  return params.toString()
}

/** Remove the script this module added and the SDK it defined. */
function discard() {
  for (const tag of document.querySelectorAll(`script[${MARK}]`)) tag.remove()
  delete window.paypal
}

/**
 * PayPal's SDK, loaded for `purpose` ("checkout" or "vault").
 *
 * The script is injected once per parameter set (client id, purpose, id
 * token); the same set again gets the same promise. A different set removes
 * the old script and `window.paypal` first, because the SDK reads its
 * parameters only when it loads. The id token is never stored here beyond the
 * script's attribute. Rejects with a readable error when the script cannot be
 * fetched (blocked, offline); a later call then tries again.
 */
export function loadPayPal({ clientId, purpose, idToken }) {
  const key = JSON.stringify([clientId, purpose, idToken ?? null])
  const present = document.querySelector(`script[${MARK}]`) !== null
  if (present && current?.key === key) return current.promise
  discard()
  const promise = new Promise((resolve, reject) => {
    const tag = document.createElement('script')
    tag.setAttribute(MARK, '')
    tag.src = `${SDK_URL}?${query(clientId, purpose)}`
    if (idToken) tag.setAttribute('data-user-id-token', idToken)
    tag.addEventListener('load', () => {
      if (window.paypal) resolve(window.paypal)
      else reject(new Error('PayPal could not be loaded. Try again.'))
    })
    tag.addEventListener('error', () => {
      tag.remove()
      if (current?.key === key) current = null
      reject(
        new Error('PayPal could not be loaded. Check your connection and try again.'),
      )
    })
    document.head.append(tag)
  })
  current = { key, promise }
  return promise
}
