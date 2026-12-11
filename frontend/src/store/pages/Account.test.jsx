// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', async (importOriginal) => ({
  ApiError: (await importOriginal()).ApiError,
  api: {
    getAccount: vi.fn(),
    updateAccount: vi.fn(),
    setShippingAddress: vi.fn(),
    resendVerification: vi.fn(),
  },
}))

import { ApiError, api } from '../../shared/api'
import Account from './Account'
import { customerAuth, renderWithProviders } from '../../test/helpers'

const NEW_ACCOUNT = {
  full_name: 'Buyer',
  email: 'buyer@example.com',
  email_verified: false,
  phone: null,
  shipping_address: null,
  missing: ['email_verified', 'phone', 'shipping_address'],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getAccount.mockResolvedValue(NEW_ACCOUNT)
})

/** Fill the address form with a valid address, leaving the state to the caller. */
async function typeAddress(user) {
  await user.type(screen.getByLabelText('Address'), '1 Main St')
  await user.type(screen.getByLabelText('City'), 'Hartford')
  await user.type(screen.getByLabelText('ZIP code'), '06103')
}

describe('Account', () => {
  it('says in plain words what a purchase still needs', async () => {
    renderWithProviders(<Account />, { auth: customerAuth() })

    expect(await screen.findByText(/Confirm your email address/)).toBeInTheDocument()
    expect(screen.getByText('Add a phone number.')).toBeInTheDocument()
    expect(screen.getByText('Add a US shipping address.')).toBeInTheDocument()
    // The server's codes are not for the buyer.
    expect(screen.queryByText(/email_verified|shipping_address/)).toBeNull()
  })

  it('lists nothing as missing for a complete account', async () => {
    api.getAccount.mockResolvedValue({
      ...NEW_ACCOUNT,
      email_verified: true,
      phone: '203-555-0100',
      shipping_address: {
        line1: '1 Main St',
        line2: null,
        city: 'Hartford',
        state: 'CT',
        postal_code: '06103',
        country: 'US',
      },
      missing: [],
    })
    renderWithProviders(<Account />, { auth: customerAuth() })

    expect(await screen.findByLabelText('Address')).toHaveValue('1 Main St')
    expect(screen.getByLabelText('State')).toHaveValue('CT')
    expect(screen.queryByText(/still need to/)).toBeNull()
    expect(screen.queryByRole('button', { name: 'Resend confirmation' })).toBeNull()
  })

  it('saves the phone number and shows the account the server answers with', async () => {
    const user = userEvent.setup()
    api.updateAccount.mockResolvedValue({
      ...NEW_ACCOUNT,
      phone: '203-555-0100',
      missing: ['email_verified', 'shipping_address'],
    })
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.type(await screen.findByLabelText('Phone'), '203-555-0100')
    await user.click(screen.getByRole('button', { name: 'Save contact details' }))

    expect(api.updateAccount).toHaveBeenCalledWith({
      full_name: 'Buyer',
      phone: '203-555-0100',
    })
    expect(await screen.findByText('Saved')).toBeInTheDocument()
    expect(screen.queryByText('Add a phone number.')).toBeNull()
  })

  it('offers the 50 states and DC, and saves the address as a US one', async () => {
    const user = userEvent.setup()
    api.setShippingAddress.mockResolvedValue({ ...NEW_ACCOUNT, missing: [] })
    renderWithProviders(<Account />, { auth: customerAuth() })

    const state = await screen.findByLabelText('State')
    // The prompt option and the 51 places.
    expect(within(state).getAllByRole('option')).toHaveLength(52)
    expect(
      within(state).getByRole('option', { name: 'District of Columbia' }),
    ).toBeTruthy()

    await typeAddress(user)
    await user.selectOptions(state, 'CT')
    await user.click(screen.getByRole('button', { name: 'Save address' }))

    expect(api.setShippingAddress).toHaveBeenCalledWith({
      line1: '1 Main St',
      line2: null,
      city: 'Hartford',
      state: 'CT',
      postal_code: '06103',
      country: 'US',
    })
  })

  it("shows the server's sentence when the address is refused", async () => {
    const user = userEvent.setup()
    const sentence =
      'The store ships to US addresses only. Message us about shipping elsewhere.'
    api.setShippingAddress.mockRejectedValue(
      new ApiError(422, `country: ${sentence}`, {
        detail: [{ loc: ['body', 'country'], type: 'non_us', msg: sentence }],
      }),
    )
    renderWithProviders(<Account />, { auth: customerAuth() })

    await screen.findByLabelText('Address')
    await typeAddress(user)
    await user.selectOptions(screen.getByLabelText('State'), 'CT')
    await user.click(screen.getByRole('button', { name: 'Save address' }))

    expect(
      await screen.findByText(sentence, { selector: '.error' }),
    ).toBeInTheDocument()
  })

  it('mails the confirmation once per click and says Sent', async () => {
    const user = userEvent.setup()
    api.resendVerification.mockResolvedValue(null)
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Resend confirmation' }))

    expect(api.resendVerification).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Sent')).toBeInTheDocument()
  })

  it('shows why a resend was refused', async () => {
    const user = userEvent.setup()
    api.resendVerification.mockRejectedValue(
      new ApiError(429, 'Too many requests; try again later'),
    )
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Resend confirmation' }))

    expect(await screen.findByText('Too many requests; try again later')).toBeVisible()
    expect(screen.queryByText('Sent')).toBeNull()
  })
})
