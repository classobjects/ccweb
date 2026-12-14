// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', async (importOriginal) => ({
  ApiError: (await importOriginal()).ApiError,
  api: {
    listMyOffers: vi.fn(),
    quoteOffer: vi.fn(),
    counterMyOffer: vi.fn(),
    acceptMyOffer: vi.fn(),
    declineMyOffer: vi.fn(),
    withdrawMyOffer: vi.fn(),
  },
}))

import { ApiError, api } from '../../shared/api'
import Offers from './Offers'
import { customerAuth, renderWithProviders } from '../../test/helpers'

const HOUR = 3600 * 1000

const step = (amount, fromOwner, total) => ({
  amount,
  subtotal: amount,
  shipping: '5.00',
  tax: '6.25',
  total,
  from_owner: fromOwner,
  created_at: '2026-12-13T12:00:00Z',
})

/** An open offer: the buyer's $70.00, the seller's $95.00 counter. */
const COUNTERED = {
  id: 3,
  listing_id: 7,
  listing_title: 'Morgan Dollar 1921',
  item_photo_url: '/photos/7-thumb.jpg',
  status: 'open',
  ended_reason: null,
  waiting_on: 'buyer',
  expires_at: null,
  sales_order_id: null,
  steps: [step('70.00', false, '81.25'), step('95.00', true, '107.94')],
}

/** An open offer the seller has not answered yet. */
const SENT = {
  ...COUNTERED,
  id: 4,
  listing_id: 8,
  listing_title: 'Peace Dollar 1923',
  item_photo_url: null,
  waiting_on: 'owner',
  steps: [step('40.00', false, '50.00')],
}

/** `offer`, running out `hours` from now (less a minute, so it rounds up). */
const runningOut = (offer, hours) => ({
  ...offer,
  expires_at: new Date(Date.now() + hours * HOUR - 60 * 1000).toISOString(),
})

const show = () => renderWithProviders(<Offers />, { auth: customerAuth() })

/** The card for the item titled `title`. */
const card = (title) => screen.getByRole('article', { name: title })

beforeEach(() => vi.clearAllMocks())

describe('Offers', () => {
  it('says so plainly when there are none', async () => {
    api.listMyOffers.mockResolvedValue([])
    show()
    expect(await screen.findByText(/No offers yet/)).toBeInTheDocument()
  })

  it('shows each negotiation with its photo, title, steps oldest first and time left', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(COUNTERED, 31)])
    show()

    const offer = await screen.findByRole('article', { name: 'Morgan Dollar 1921' })
    expect(within(offer).getByRole('img')).toHaveAttribute('src', '/photos/7-thumb.jpg')
    expect(
      within(offer).getByRole('link', { name: 'Morgan Dollar 1921' }),
    ).toHaveAttribute('href', '/coins/7')
    const steps = within(offer).getAllByRole('listitem')
    expect(steps[0]).toHaveTextContent('You offered $70.00')
    expect(steps[1]).toHaveTextContent('Seller countered $95.00')
    // When, to the minute, in the store's date style (the suite runs in UTC).
    expect(steps[0]).toHaveTextContent('Dec 13, 2026, 12:00 PM')
    expect(within(offer).getByText('Answer within 31 h')).toBeInTheDocument()
  })

  it('accepts the seller counter for its total, and shows it accepted', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(COUNTERED, 31)])
    api.acceptMyOffer.mockResolvedValue({
      ...COUNTERED,
      status: 'accepted',
      waiting_on: null,
      expires_at: null,
      sales_order_id: 42,
    })
    const user = userEvent.setup()
    show()

    await user.click(await screen.findByRole('button', { name: 'Accept for $107.94' }))

    expect(api.acceptMyOffer).toHaveBeenCalledWith(3)
    const offer = card('Morgan Dollar 1921')
    expect(await within(offer).findByText('Accepted')).toBeInTheDocument()
    expect(within(offer).getByRole('link', { name: /Order #42/ })).toHaveAttribute(
      'href',
      '/orders',
    )
    expect(within(offer).queryByRole('button', { name: /Accept/ })).toBeNull()
  })

  it('declines the seller counter', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(COUNTERED, 31)])
    api.declineMyOffer.mockResolvedValue({
      ...COUNTERED,
      status: 'declined',
      waiting_on: null,
      ended_reason: null,
    })
    const user = userEvent.setup()
    show()

    await user.click(await screen.findByRole('button', { name: 'Decline' }))

    expect(api.declineMyOffer).toHaveBeenCalledWith(3)
    expect(await screen.findByText('Declined')).toBeInTheDocument()
  })

  it('counters with an amount, its quote, then the total shown', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(COUNTERED, 31)])
    api.quoteOffer.mockResolvedValue({
      subtotal: '80.00',
      shipping: '5.00',
      tax: '7.00',
      total: '92.00',
    })
    api.counterMyOffer.mockResolvedValue({
      ...COUNTERED,
      waiting_on: 'owner',
      steps: [...COUNTERED.steps, step('80.00', false, '92.00')],
    })
    const user = userEvent.setup()
    show()

    await user.click(await screen.findByRole('button', { name: 'Counter' }))
    await user.type(screen.getByLabelText('Your counter, in dollars'), '80')
    await waitFor(() => expect(api.quoteOffer).toHaveBeenLastCalledWith(7, '80.00'))
    expect(await screen.findByText('$92.00')).toBeInTheDocument()
    const send = screen.getByRole('button', { name: 'Send counter' })
    await user.click(send)

    expect(api.counterMyOffer).toHaveBeenCalledWith(3, '80.00', '92.00')
    expect(await screen.findByText('You offered $80.00')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeInTheDocument()
  })

  it('offers Withdraw only while the offer waits on the seller', async () => {
    api.listMyOffers.mockResolvedValue([
      runningOut(COUNTERED, 31),
      runningOut(SENT, 20),
    ])
    show()

    const waiting = await screen.findByRole('article', { name: 'Peace Dollar 1923' })
    expect(
      within(waiting).getByRole('button', { name: 'Withdraw' }),
    ).toBeInTheDocument()
    expect(within(waiting).queryByRole('button', { name: /Accept/ })).toBeNull()
    expect(within(waiting).getByText(/Waiting for the seller/)).toBeInTheDocument()

    const mine = card('Morgan Dollar 1921')
    expect(within(mine).queryByRole('button', { name: 'Withdraw' })).toBeNull()
  })

  it('withdraws an offer the seller has not answered', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(SENT, 20)])
    api.withdrawMyOffer.mockResolvedValue({
      ...SENT,
      status: 'withdrawn',
      waiting_on: null,
    })
    const user = userEvent.setup()
    show()

    await user.click(await screen.findByRole('button', { name: 'Withdraw' }))

    expect(api.withdrawMyOffer).toHaveBeenCalledWith(4)
    expect(await screen.findByText('Withdrawn')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Withdraw' })).toBeNull()
  })

  it('shows an ended offer with why, and nothing to press', async () => {
    api.listMyOffers.mockResolvedValue([
      {
        ...COUNTERED,
        status: 'expired',
        waiting_on: null,
        ended_reason: 'No answer within 48 hours',
      },
    ])
    show()

    expect(await screen.findByText('Expired')).toBeInTheDocument()
    expect(screen.getByText('No answer within 48 hours')).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('shows a refusal on the card as the server words it', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(COUNTERED, 31)])
    api.acceptMyOffer.mockRejectedValue(new ApiError(409, 'This offer has expired'))
    const user = userEvent.setup()
    show()

    await user.click(await screen.findByRole('button', { name: 'Accept for $107.94' }))

    expect(
      await within(card('Morgan Dollar 1921')).findByText('This offer has expired'),
    ).toBeInTheDocument()
  })

  it('links each offer to a message about it', async () => {
    api.listMyOffers.mockResolvedValue([runningOut(SENT, 20)])
    show()

    expect(
      await screen.findByRole('link', { name: 'Message the seller' }),
    ).toHaveAttribute('href', '/messages?offer=4')
  })
})
