// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * Leaving the console for another site, as a whole-page navigation.
 *
 * Its own module so a test can stand in for it: jsdom does not navigate,
 * and its `window.location` cannot be replaced. The Marketplaces page sends
 * the browser to a marketplace's sign-in page this way.
 */
export function leaveFor(url) {
  window.location.assign(url)
}
