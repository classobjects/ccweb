// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', async (importOriginal) => ({
  ApiError: (await importOriginal()).ApiError,
  api: {
    getAccount: vi.fn(),
    updateAccount: vi.fn(),
    setShippingAddress: vi.fn(),
    resendVerification: vi.fn(),
    getShop: vi.fn(),
    getPayPalIdToken: vi.fn(),
    listPaymentMethods: vi.fn(),
    createSetupToken: vi.fn(),
    savePaymentMethod: vi.fn(),
    setDefaultPaymentMethod: vi.fn(),
    removePaymentMethod: vi.fn(),
  },
}))
vi.mock('../paypal', () => ({ loadPayPal: vi.fn(), removePayPal: vi.fn() }))

import { ApiError, api } from '../../shared/api'
import { loadPayPal, removePayPal } from '../paypal'
import Account from './Account'
import { customerAuth, renderWithProviders } from '../../test/helpers'
import { fakePayPal } from '../../test/paypal-fake'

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
  api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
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

describe('Account payment methods', () => {
  const CARD = {
    id: 1,
    kind: 'card',
    display_hint: 'Visa ending 4242',
    is_default: true,
  }
  const PAYPAL = {
    id: 2,
    kind: 'paypal',
    display_hint: 'buyer@example.com',
    is_default: false,
  }
  let sdk

  beforeEach(() => {
    sdk = fakePayPal()
    loadPayPal.mockResolvedValue(sdk)
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: 'CLIENT' })
    api.listPaymentMethods.mockResolvedValue([CARD, PAYPAL])
    api.getPayPalIdToken.mockResolvedValue({ id_token: 'ID-TOKEN' })
  })

  it('is hidden while payments are off', async () => {
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
    renderWithProviders(<Account />, { auth: customerAuth() })

    await screen.findByText('Shipping address')
    expect(screen.queryByText('Payment methods')).toBeNull()
    expect(api.listPaymentMethods).not.toHaveBeenCalled()
  })

  it('lists the methods with their hints and which is the default', async () => {
    renderWithProviders(<Account />, { auth: customerAuth() })

    expect(await screen.findByText('Visa ending 4242')).toBeInTheDocument()
    expect(screen.getByText('PayPal buyer@example.com')).toBeInTheDocument()
    expect(screen.getByText('Default')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Make default' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(2)
  })

  it('makes a method the default and shows the list the server answered', async () => {
    const user = userEvent.setup()
    api.setDefaultPaymentMethod.mockResolvedValue([
      { ...CARD, is_default: false },
      { ...PAYPAL, is_default: true },
    ])
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Make default' }))

    expect(api.setDefaultPaymentMethod).toHaveBeenCalledWith(2)
    expect(
      await screen.findByRole('button', { name: 'Make default' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Default').closest('li')).toHaveTextContent('PayPal')
  })

  it('removes a method only after the buyer confirms', async () => {
    const user = userEvent.setup()
    api.removePaymentMethod.mockResolvedValue(null)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    renderWithProviders(<Account />, { auth: customerAuth() })
    await screen.findByText('Visa ending 4242')
    const [, removePayPal] = screen.getAllByRole('button', { name: 'Remove' })

    await user.click(removePayPal)
    expect(api.removePaymentMethod).not.toHaveBeenCalled()

    confirm.mockReturnValueOnce(true)
    await user.click(removePayPal)
    expect(api.removePaymentMethod).toHaveBeenCalledWith(2)
    await waitFor(() =>
      expect(screen.queryByText(/^PayPal buyer@example.com/)).toBeNull(),
    )
    expect(screen.getByText('Visa ending 4242')).toBeInTheDocument()
  })

  it('shows why a change was refused', async () => {
    const user = userEvent.setup()
    api.setDefaultPaymentMethod.mockRejectedValue(new ApiError(404, 'Not found'))
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Make default' }))

    expect(await screen.findByText('Not found')).toBeInTheDocument()
  })

  it('loads PayPal in vault mode with a fresh id token, offering no Venmo', async () => {
    const user = userEvent.setup()
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )

    await waitFor(() => expect(sdk.buttons).toHaveLength(1))
    expect(api.getPayPalIdToken).toHaveBeenCalledTimes(1)
    expect(loadPayPal).toHaveBeenCalledWith({
      clientId: 'CLIENT',
      purpose: 'vault',
      idToken: 'ID-TOKEN',
    })
    expect(sdk.buttons[0].options.fundingSource).toBeUndefined()
    expect(sdk.cardFields).toHaveLength(1)
  })

  it('saves a PayPal account through a setup token, then refreshes the list', async () => {
    const user = userEvent.setup()
    api.createSetupToken.mockResolvedValue({ setup_token_id: 'SETUP-1' })
    api.savePaymentMethod.mockResolvedValue(PAYPAL)
    renderWithProviders(<Account />, { auth: customerAuth() })
    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )
    await waitFor(() => expect(sdk.buttons).toHaveLength(1))
    api.listPaymentMethods.mockResolvedValue([CARD, PAYPAL, { ...PAYPAL, id: 3 }])

    await expect(sdk.buttons[0].options.createVaultSetupToken()).resolves.toBe(
      'SETUP-1',
    )
    expect(api.createSetupToken).toHaveBeenCalledWith('paypal')
    await sdk.buttons[0].options.onApprove({ vaultSetupToken: 'SETUP-1' })

    expect(api.savePaymentMethod).toHaveBeenCalledWith('SETUP-1')
    await waitFor(() =>
      expect(screen.getAllByText(/^PayPal buyer@example.com/)).toHaveLength(2),
    )
    expect(
      screen.getByRole('button', { name: 'Add a payment method' }),
    ).toBeInTheDocument()
  })

  it('saves a card through its own setup token', async () => {
    const user = userEvent.setup()
    api.createSetupToken.mockResolvedValue({ setup_token_id: 'SETUP-2' })
    renderWithProviders(<Account />, { auth: customerAuth() })
    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )
    await waitFor(() => expect(sdk.cardFields).toHaveLength(1))

    await sdk.cardFields[0].options.createVaultSetupToken()
    expect(api.createSetupToken).toHaveBeenCalledWith('card')
    const save = screen.getByRole('button', { name: 'Save card' })
    await waitFor(() => expect(save).toBeEnabled())
    await user.click(save)
    expect(sdk.cardFields[0].submit).toHaveBeenCalledTimes(1)
  })

  it('shows why the id token could not be had', async () => {
    const user = userEvent.setup()
    api.getPayPalIdToken.mockRejectedValue(new ApiError(502, 'PayPal is unavailable'))
    renderWithProviders(<Account />, { auth: customerAuth() })

    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )

    expect(await screen.findByText('PayPal is unavailable')).toBeInTheDocument()
    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('removes the vault script, and its id token, when the page is left', async () => {
    const user = userEvent.setup()
    const { unmount } = renderWithProviders(<Account />, { auth: customerAuth() })
    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )
    await waitFor(() => expect(sdk.buttons).toHaveLength(1))
    removePayPal.mockClear()

    unmount()

    expect(removePayPal).toHaveBeenCalled()
  })

  it('loads no script for a panel closed before its id token came', async () => {
    const user = userEvent.setup()
    let release
    api.getPayPalIdToken.mockReturnValue(
      new Promise((resolve) => {
        release = resolve
      }),
    )
    const { unmount } = renderWithProviders(<Account />, { auth: customerAuth() })
    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )
    unmount()

    release({ id_token: 'LATE' })
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('says it saved the method when only the list could not be refreshed', async () => {
    const user = userEvent.setup()
    api.savePaymentMethod.mockResolvedValue(PAYPAL)
    renderWithProviders(<Account />, { auth: customerAuth() })
    await user.click(
      await screen.findByRole('button', { name: 'Add a payment method' }),
    )
    await waitFor(() => expect(sdk.buttons).toHaveLength(1))
    api.listPaymentMethods.mockRejectedValue(new Error('down'))

    await sdk.buttons[0].options.onApprove({ vaultSetupToken: 'SETUP-1' })

    expect(await screen.findByText('Saved; reload to see it.')).toBeInTheDocument()
  })
})
