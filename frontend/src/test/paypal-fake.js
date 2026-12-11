// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * A stand-in for PayPal's SDK (`window.paypal`), for component tests.
 *
 * `Buttons` and `CardFields` record the options they were made with, so a
 * test can call `createOrder`, `onApprove` and the rest as PayPal would.
 */
import { vi } from 'vitest'

/** One card field: it renders and closes, nothing more. */
function field() {
  return { render: vi.fn().mockResolvedValue(undefined), close: vi.fn() }
}

/**
 * A fake SDK with `buttons` and `cardFields` lists of what the page made.
 * `eligible` names the funding sources that are offered (default both).
 */
export function fakePayPal({
  eligible = ['paypal', 'venmo'],
  cardEligible = true,
} = {}) {
  const buttons = []
  const cardFields = []
  const sdk = {
    buttons,
    cardFields,
    Buttons: vi.fn((options) => {
      const made = {
        options,
        isEligible: () => eligible.includes(options.fundingSource ?? 'paypal'),
        render: vi.fn().mockResolvedValue(undefined),
        close: vi.fn(),
      }
      buttons.push(made)
      return made
    }),
    CardFields: vi.fn((options) => {
      const made = {
        options,
        isEligible: () => cardEligible,
        NameField: vi.fn(field),
        NumberField: vi.fn(field),
        ExpiryField: vi.fn(field),
        CVVField: vi.fn(field),
        submit: vi.fn().mockResolvedValue(undefined),
        close: vi.fn(),
      }
      cardFields.push(made)
      return made
    }),
  }
  return sdk
}
