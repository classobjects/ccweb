// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * Who runs this site: the shop's name and the legal name its copyright
 * line names, for both applications.
 *
 * Both are settings read when the frontend is built -- VITE_SHOP_NAME and
 * VITE_SHOP_OWNER in the repository's .env -- so an installation brands the
 * shop without editing code. The defaults live here and nowhere else;
 * `frontend/site-html.js`, the plugin `vite.config.js` loads, imports this
 * module to put the same name into the HTML page titles.
 */

/** The name a shop that sets none goes by. */
export const DEFAULT_SHOP_NAME = 'Coin Shop'

/**
 * The site's `{ shopName, shopOwner }` from a set of build settings. A
 * blank setting is the same as none: the default name, and no owner.
 */
export function siteFrom(env = {}) {
  const name = String(env.VITE_SHOP_NAME ?? '').trim()
  const owner = String(env.VITE_SHOP_OWNER ?? '').trim()
  return { shopName: name || DEFAULT_SHOP_NAME, shopOwner: owner }
}

// `import.meta.env` is undefined when site-html.js loads this module in Node
// for the build; only the bundled page has it.
const site = siteFrom(import.meta.env ?? {})

/** The shop's name, shown in the header, the page titles and the footer. */
export const SHOP_NAME = site.shopName

/**
 * The legal name the copyright line names, or '' for none: the footer then
 * shows the shop's name with no copyright holder.
 */
export const SHOP_OWNER = site.shopOwner

/**
 * A phone number as a person reads it. A North American number written
 * with its country code (`+18605550100`) is grouped `+1 860-555-0100`;
 * any other is shown as it was written.
 */
export function phoneShown(phone) {
  const digits = phone.replace(/[^\d]/g, '')
  if (phone.trim().startsWith('+') && digits.length === 11 && digits.startsWith('1')) {
    return `+1 ${digits.slice(1, 4)}-${digits.slice(4, 7)}-${digits.slice(7)}`
  }
  return phone.trim()
}

/**
 * How a buyer reaches the shop, from a set of build settings
 * (VITE_SHOP_EMAIL, VITE_SHOP_PHONE): `email` and `phone` as set, blank for
 * none, and `tel`, the phone's call address -- its digits and a leading +.
 */
export function contactFrom(env = {}) {
  const email = String(env.VITE_SHOP_EMAIL ?? '').trim()
  const phone = String(env.VITE_SHOP_PHONE ?? '').trim()
  const tel = phone
    ? (phone.startsWith('+') ? '+' : '') + phone.replace(/[^\d]/g, '')
    : ''
  return { email, phone: phone ? phoneShown(phone) : '', tel }
}

/** The shop's contact details, for its Contact us page. */
export const SHOP_CONTACT = contactFrom(import.meta.env ?? {})
