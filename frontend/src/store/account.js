// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * How the buyer's account is put into words, wherever the shop shows it.
 *
 * A plain module rather than exports from a component: a component module
 * that also exports something else breaks Fast Refresh
 * (`react-refresh/only-export-components` -- see `docs/code-quality.md`).
 */

//: What each thing a purchase still needs is called to the buyer. The codes
//: are the server's (`missing_for_purchase`); they are never shown.
export const MISSING = {
  email_verified: 'Confirm your email address with the link we mailed you.',
  phone: 'Add a phone number.',
  shipping_address: 'Add a US shipping address.',
}

//: What each kind of saved method is called beside its hint.
const KINDS = { paypal: 'PayPal', venmo: 'Venmo', card: 'Card' }

/** A saved method as the buyer reads it: a card's hint already says "Visa". */
export function methodLabel(method) {
  return method.kind === 'card'
    ? method.display_hint
    : `${KINDS[method.kind]} ${method.display_hint}`
}
