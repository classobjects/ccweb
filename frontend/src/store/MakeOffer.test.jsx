// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { act, screen, waitFor } from '@testing-library/react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../shared/api', async (importOriginal) => ({
  ApiError: (await importOriginal()).ApiError,
  api: {
    getShop: vi.fn(),
    getAccount: vi.fn(),
    listPaymentMethods: vi.fn(),
    quoteOffer: vi.fn(),
    makeOffer: vi.fn(),
  },
}))

import { ApiError, api } from '../shared/api'
import MakeOffer from './MakeOffer'
import {
  anonymousAuth,
  customerAuth,
  renderWithProviders,
  rowNamed,
} from '../test/helpers'

const COIN = { id: 7, title: 'Morgan Dollar 1921', price: '89.50', currency: 'USD' }

const QUOTE = { subtotal: '70.00', shipping: '5.00', tax: '6.25', total: '81.25' }

const VISA = { id: 1, kind: 'card', display_hint: 'Visa ending 4242', is_default: true }

/** Where a link took the page, and what it carried. */
function Landed() {
  const location = useLocation()
  return <p>landed: {location.state?.from}</p>
}

const show = (auth = customerAuth()) =>
  renderWithProviders(
    <Routes>
      <Route path="/coins/7" element={<MakeOffer coin={COIN} />} />
      <Route path="/login" element={<Landed />} />
    </Routes>,
    { auth, route: '/coins/7' },
  )

/** Open the offer box as a signed-in buyer; the user-event session. */
async function open() {
  const user = userEvent.setup()
  show()
  await user.click(await screen.findByRole('button', { name: 'Make an offer' }))
  return user
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getShop.mockResolvedValue({ open: true, paypal_client_id: 'CLIENT' })
  api.getAccount.mockResolvedValue({ missing: [] })
  api.listPaymentMethods.mockResolvedValue([VISA])
  api.quoteOffer.mockResolvedValue(QUOTE)
})

describe('MakeOffer', () => {
  it('sends a signed-out visitor to sign in, and back to the item', async () => {
    const user = userEvent.setup()
    show(anonymousAuth())
    await user.click(
      await screen.findByRole('link', { name: 'Sign in to make an offer' }),
    )
    expect(await screen.findByText('landed: /coins/7')).toBeInTheDocument()
    expect(api.getAccount).not.toHaveBeenCalled()
  })

  it('asks for nothing but the shop until the buyer opens it', async () => {
    show()
    expect(
      await screen.findByRole('button', { name: 'Make an offer' }),
    ).toBeInTheDocument()
    expect(api.getAccount).not.toHaveBeenCalled()
    expect(screen.queryByLabelText(/Your offer/)).toBeNull()
  })

  it('says what an incomplete account lacks, with a link to Account', async () => {
    api.getAccount.mockResolvedValue({ missing: ['phone', 'shipping_address'] })
    await open()

    expect(await screen.findByText('Add a phone number.')).toBeInTheDocument()
    expect(screen.getByText('Add a US shipping address.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to your account' })).toHaveAttribute(
      'href',
      '/account',
    )
    expect(screen.queryByLabelText(/Your offer/)).toBeNull()
  })

  it('asks for a default payment method when there is none', async () => {
    api.listPaymentMethods.mockResolvedValue([{ ...VISA, is_default: false }])
    await open()

    expect(
      await screen.findByText(/choose a default payment method/i),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to your account' })).toBeInTheDocument()
    expect(screen.queryByLabelText(/Your offer/)).toBeNull()
  })

  it('offers nothing while the shop takes no payments', async () => {
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
    const { unmount } = show()

    await waitFor(() => expect(api.getShop).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.queryByRole('button', { name: 'Make an offer' })).toBeNull()
    unmount()

    show(anonymousAuth())
    await act(async () => {})
    expect(screen.queryByRole('link', { name: 'Sign in to make an offer' })).toBeNull()
  })

  it('still points to an open offer while the shop takes no payments', async () => {
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
    renderWithProviders(<MakeOffer coin={{ ...COIN, open_offer_id: 3 }} />, {
      auth: customerAuth(),
    })
    expect(screen.getByRole('link', { name: 'See your offer' })).toBeInTheDocument()
  })

  it('shows the quote before Send, then sends the total shown', async () => {
    api.makeOffer.mockResolvedValue({ id: 3, status: 'open', steps: [] })
    const user = await open()

    const send = await screen.findByRole('button', { name: 'Send offer' })
    // Pressed before any total is shown, it says so and sends nothing.
    expect(send).toBeEnabled()
    await user.click(send)
    expect(
      screen.getByText('Type an amount and wait for the total to appear.'),
    ).toBeInTheDocument()
    expect(api.makeOffer).not.toHaveBeenCalled()
    await user.type(screen.getByLabelText('Your offer, in dollars'), '70')

    await waitFor(() => expect(api.quoteOffer).toHaveBeenLastCalledWith(7, '70.00'))
    expect(await screen.findByText('$81.25')).toBeInTheDocument()
    expect(rowNamed('Item')).toHaveTextContent('$70.00')
    expect(rowNamed('Shipping')).toHaveTextContent('$5.00')
    expect(rowNamed('Sales tax')).toHaveTextContent('$6.25')
    expect(rowNamed('Total if accepted')).toHaveTextContent('$81.25')
    expect(
      screen.getByText(
        'Nothing is charged now. If your offer is accepted, your default payment method (Visa ending 4242) is charged this total.',
      ),
    ).toBeInTheDocument()

    await user.click(send)
    expect(api.makeOffer).toHaveBeenCalledWith(7, '70.00', '81.25')
    expect(await screen.findByText(/Offer sent/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See your offers' })).toHaveAttribute(
      'href',
      '/offers',
    )
  })

  it('says so when an offer meets the seller minimum and is accepted at once', async () => {
    api.makeOffer.mockResolvedValue({
      id: 3,
      status: 'accepted',
      sales_order_id: 42,
      steps: [],
    })
    const user = await open()
    await user.type(await screen.findByLabelText('Your offer, in dollars'), '80')
    await screen.findByText('Total if accepted')
    const send = screen.getByRole('button', { name: 'Send offer' })
    await user.click(send)

    expect(await screen.findByText(/Your offer was accepted/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See your order' })).toHaveAttribute(
      'href',
      '/orders',
    )
  })

  it.each([
    [
      'refused',
      {
        order_status: 'pending',
        pay_by: '2026-12-16T12:00:00Z',
        charge_pending: false,
      },
      /payment is needed: pay it from your orders within 48 hours/i,
    ],
    [
      'unconfirmed',
      { order_status: 'pending', pay_by: null, charge_pending: true },
      /PayPal has not yet confirmed the charge/,
    ],
  ])('says what an accepted offer whose charge is %s needs', async (_, order, said) => {
    api.makeOffer.mockResolvedValue({
      id: 3,
      status: 'accepted',
      sales_order_id: 42,
      steps: [],
      ...order,
    })
    const user = await open()
    await user.type(await screen.findByLabelText('Your offer, in dollars'), '80')
    await screen.findByText('Total if accepted')
    await user.click(screen.getByRole('button', { name: 'Send offer' }))

    expect(await screen.findByText(said)).toBeInTheDocument()
    expect(screen.queryByText(/your order is placed\./)).toBeNull()
    expect(screen.getByRole('link', { name: 'See your order' })).toHaveAttribute(
      'href',
      '/orders',
    )
  })

  it('quotes nothing for an amount at or above the price', async () => {
    const user = await open()
    await user.type(await screen.findByLabelText('Your offer, in dollars'), '89.50')

    expect(
      await screen.findByText('Offer less than the price, or buy it now'),
    ).toBeInTheDocument()
    expect(api.quoteOffer).not.toHaveBeenCalledWith(7, '89.50')
    await userEvent.click(screen.getByRole('button', { name: 'Send offer' }))
    expect(api.makeOffer).not.toHaveBeenCalled()
  })

  it('shows a refusal as the server words it', async () => {
    api.makeOffer.mockRejectedValue(
      new ApiError(409, 'You already have an open offer on this item'),
    )
    const user = await open()
    await user.type(await screen.findByLabelText('Your offer, in dollars'), '70')
    await screen.findByText('Total if accepted')
    const send = screen.getByRole('button', { name: 'Send offer' })
    await user.click(send)

    expect(
      await screen.findByText('You already have an open offer on this item'),
    ).toBeInTheDocument()
  })
})
