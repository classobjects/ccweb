// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor, within } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: {
    listBuyerOffers: vi.fn(),
    acceptBuyerOffer: vi.fn(),
    declineBuyerOffer: vi.fn(),
    counterBuyerOffer: vi.fn(),
    openCustomerConversation: vi.fn(),
  },
}))

import { api } from '../api'
import BuyerOffers from './BuyerOffers'
import { ApiError } from '../../shared/api'
import { dateMinute } from '../../shared/format'
import { adminAuth, renderWithProviders } from '../../test/helpers'
import { uncovered } from '../../test/helpCoverage'

const HOUR = 3600 * 1000

const step = (amount, total, fromOwner = false) => ({
  amount,
  subtotal: amount,
  shipping: '5.00',
  tax: '0.00',
  total,
  from_owner: fromOwner,
  created_at: '2026-12-13T12:00:00Z',
})

// The buyer's first offer, waiting on the owner, with a day left.
const OPEN = {
  id: 5,
  listing_id: 31,
  listing_title: '1881-S Morgan Dollar MS64',
  item_photo_url: null,
  item_code: 'CC-000007',
  item_kind: 'coin',
  status: 'open',
  ended_reason: null,
  waiting_on: 'owner',
  expires_at: new Date(Date.now() + 24 * HOUR).toISOString(),
  sales_order_id: null,
  steps: [step('70.00', '75.00')],
  customer: { id: 12, name: 'Pat Buyer' },
}

// An offer on a note, the owner's counter waiting on the buyer.
const COUNTERED = {
  ...OPEN,
  id: 6,
  listing_id: 32,
  listing_title: '1899 $1 Silver Certificate',
  item_code: 'CC-000009',
  item_kind: 'currency',
  waiting_on: 'buyer',
  steps: [step('70.00', '75.00'), step('90.00', '95.00', true)],
  customer: { id: 13, name: 'Lee Collector' },
}

// One that is over: the buyer withdrew it.
const ENDED = {
  ...OPEN,
  id: 4,
  status: 'withdrawn',
  ended_reason: 'The buyer withdrew the offer',
  waiting_on: null,
  expires_at: null,
}

const page = (rows, total = rows.length) => ({ rows, total })

function show(route = '/buyer-offers') {
  return renderWithProviders(
    <Routes>
      <Route path="/buyer-offers" element={<BuyerOffers />} />
      <Route path="/messages/:id" element={<p>conversation page</p>} />
    </Routes>,
    { auth: adminAuth(), route },
  )
}

const rowOf = (code) => screen.getByRole('row', { name: new RegExp(code) })

beforeEach(() => {
  vi.resetAllMocks()
  api.listBuyerOffers.mockResolvedValue(page([OPEN, COUNTERED]))
})

describe('BuyerOffers', () => {
  it('asks for the open offers first and lists them in the order given', async () => {
    show()
    await screen.findByText('Pat Buyer')
    expect(api.listBuyerOffers).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'open', offset: 0 }),
    )
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows.map((row) => within(row).getAllByRole('link')[0].textContent)).toEqual([
      'CC-000007',
      'CC-000009',
    ])
  })

  it('lists open offers before ended ones when showing every offer', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('Pat Buyer')
    api.listBuyerOffers.mockResolvedValue(page([OPEN, ENDED]))
    await user.selectOptions(screen.getByLabelText('Show'), 'all')
    await screen.findByText('Withdrawn')
    expect(api.listBuyerOffers).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: undefined }),
    )
    const statuses = screen
      .getAllByRole('row')
      .slice(1)
      .map((row) => within(row).getByTestId('offer-status').textContent)
    expect(statuses[0]).toMatch(/^Open/)
    expect(statuses[1]).toMatch(/^Withdrawn/)
  })

  it('links each row to its item, by kind, and its buyer to People', async () => {
    show()
    await screen.findByText('Pat Buyer')
    expect(
      within(rowOf('CC-000007')).getByRole('link', { name: 'CC-000007' }),
    ).toHaveAttribute('href', '/inventory/coins?item=CC-000007')
    expect(
      within(rowOf('CC-000009')).getByRole('link', { name: 'CC-000009' }),
    ).toHaveAttribute('href', '/inventory/currency?item=CC-000009')
    expect(
      within(rowOf('CC-000007')).getByRole('link', { name: 'Pat Buyer' }),
    ).toHaveAttribute('href', '/people?tab=customers')
  })

  it('shows each step with its amount and the total it would charge', async () => {
    show()
    await screen.findByText('Pat Buyer')
    const row = rowOf('CC-000009')
    expect(within(row).getByText(/Buyer offered \$70\.00/)).toBeInTheDocument()
    expect(within(row).getByText(/You countered \$90\.00/)).toBeInTheDocument()
    expect(within(row).getByTestId('offer-status').textContent).toMatch(
      /Waiting on the buyer/,
    )
  })

  it('times each step to the minute, without seconds', async () => {
    show()
    await screen.findByText('Pat Buyer')
    const steps = within(rowOf('CC-000009')).getAllByRole('listitem')
    for (const item of steps) {
      expect(item.textContent).toContain(dateMinute('2026-12-13T12:00:00Z'))
      expect(item.textContent).not.toMatch(/\d:\d\d:\d\d/)
    }
  })

  it('drops an answer’s result once the list is read again', async () => {
    const user = userEvent.setup()
    api.acceptBuyerOffer.mockResolvedValue({
      ...OPEN,
      status: 'accepted',
      waiting_on: null,
      expires_at: null,
      sales_order_id: 88,
    })
    show()
    await screen.findByText('Pat Buyer')
    await user.click(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Accept for $75.00' }),
    )
    await within(rowOf('CC-000007')).findByRole('link', { name: 'Order #88' })

    // Read again, the server's answer is what shows, not the earlier result.
    await user.selectOptions(screen.getByLabelText('Show'), 'ended')
    await user.selectOptions(screen.getByLabelText('Show'), 'open')
    await waitFor(() =>
      expect(
        within(rowOf('CC-000007')).getByTestId('offer-status').textContent,
      ).toMatch(/^Open/),
    )
    expect(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Accept for $75.00' }),
    ).toBeVisible()
  })

  it('starts from the first page when the narrowing changes', async () => {
    const user = userEvent.setup()
    api.listBuyerOffers.mockResolvedValue(page([OPEN, COUNTERED], 150))
    show('/buyer-offers?listing_id=31')
    await screen.findByText('Pat Buyer')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() =>
      expect(api.listBuyerOffers).toHaveBeenLastCalledWith(
        expect.objectContaining({ listing_id: 31, offset: 100 }),
      ),
    )
    await screen.findByText('Pat Buyer')
    await user.click(screen.getByRole('link', { name: 'Show every offer' }))
    await waitFor(() =>
      expect(api.listBuyerOffers).toHaveBeenLastCalledWith(
        expect.objectContaining({ listing_id: undefined, offset: 0 }),
      ),
    )
  })

  it('answers only an offer waiting on the owner, showing the total Accept charges', async () => {
    show()
    await screen.findByText('Pat Buyer')
    const mine = rowOf('CC-000007')
    expect(
      within(mine).getByRole('button', { name: 'Accept for $75.00' }),
    ).toBeVisible()
    expect(
      within(mine).getByText(/charges the buyer's default payment method \$75\.00/),
    ).toBeVisible()
    expect(within(mine).getByRole('button', { name: 'Decline' })).toBeVisible()
    expect(within(mine).getByRole('button', { name: 'Counter' })).toBeVisible()
    const theirs = rowOf('CC-000009')
    expect(within(theirs).queryByRole('button', { name: /Accept/ })).toBeNull()
  })

  it('accepts, and shows the offer as accepted with its order', async () => {
    const user = userEvent.setup()
    api.acceptBuyerOffer.mockResolvedValue({
      ...OPEN,
      status: 'accepted',
      waiting_on: null,
      expires_at: null,
      sales_order_id: 88,
    })
    show()
    await screen.findByText('Pat Buyer')
    await user.click(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Accept for $75.00' }),
    )
    expect(api.acceptBuyerOffer).toHaveBeenCalledWith(5)
    await waitFor(() =>
      expect(
        within(rowOf('CC-000007')).getByTestId('offer-status').textContent,
      ).toMatch(/^Accepted/),
    )
    expect(
      within(rowOf('CC-000007')).getByRole('link', { name: 'Order #88' }),
    ).toHaveAttribute('href', '/sales')
    expect(
      within(rowOf('CC-000007')).queryByRole('button', { name: /Accept/ }),
    ).toBeNull()
  })

  it('shows a refusal in the row, in the server’s words', async () => {
    const user = userEvent.setup()
    api.declineBuyerOffer.mockRejectedValue(
      new ApiError(409, 'This offer has run out', { detail: 'This offer has run out' }),
    )
    show()
    await screen.findByText('Pat Buyer')
    await user.click(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Decline' }),
    )
    expect(api.declineBuyerOffer).toHaveBeenCalledWith(5)
    expect(
      await within(rowOf('CC-000007')).findByText('This offer has run out'),
    ).toBeVisible()
  })

  it('refuses an empty counter without calling the API', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('Pat Buyer')
    const row = rowOf('CC-000007')
    await user.click(within(row).getByRole('button', { name: 'Counter' }))
    await user.click(within(row).getByRole('button', { name: 'Send counter' }))
    expect(
      within(row).getByText('Type your counter as an amount, like 90.00.'),
    ).toBeVisible()
    expect(api.counterBuyerOffer).not.toHaveBeenCalled()
  })

  it('refuses a counter at or below the buyer’s offer without calling the API', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('Pat Buyer')
    const row = rowOf('CC-000007')
    await user.click(within(row).getByRole('button', { name: 'Counter' }))
    await user.type(within(row).getByLabelText('Your counter'), '70.00')
    await user.click(within(row).getByRole('button', { name: 'Send counter' }))
    expect(
      within(row).getByText(
        "A counter must be above the buyer's offer of $70.00, or accept it.",
      ),
    ).toBeVisible()
    expect(api.counterBuyerOffer).not.toHaveBeenCalled()
  })

  it('sends a counter and shows the offer as it now stands', async () => {
    const user = userEvent.setup()
    api.counterBuyerOffer.mockResolvedValue({
      ...OPEN,
      waiting_on: 'buyer',
      steps: [...OPEN.steps, step('90.00', '95.00', true)],
    })
    show()
    await screen.findByText('Pat Buyer')
    const row = rowOf('CC-000007')
    await user.click(within(row).getByRole('button', { name: 'Counter' }))
    await user.type(within(row).getByLabelText('Your counter'), '90.00')
    await user.click(within(row).getByRole('button', { name: 'Send counter' }))
    expect(api.counterBuyerOffer).toHaveBeenCalledWith(5, '90.00')
    expect(
      await within(rowOf('CC-000007')).findByText(/You countered \$90\.00/),
    ).toBeVisible()
  })

  it('reads the offers on one listing, and says so with a way back to all', async () => {
    show('/buyer-offers?listing_id=31')
    await screen.findByText('Pat Buyer')
    expect(api.listBuyerOffers).toHaveBeenCalledWith(
      expect.objectContaining({ listing_id: 31 }),
    )
    expect(screen.getByText(/the offers on listing #31/)).toBeVisible()
    expect(screen.getByRole('link', { name: 'Show every offer' })).toHaveAttribute(
      'href',
      '/buyer-offers',
    )
  })

  it('reads one offer, open or ended, as a message about it links to', async () => {
    api.listBuyerOffers.mockResolvedValue(page([ENDED]))
    show('/buyer-offers?offer_id=4')
    await screen.findByText('Withdrawn')
    expect(api.listBuyerOffers).toHaveBeenCalledWith(
      expect.objectContaining({ offer_id: 4, status: undefined }),
    )
    expect(screen.getByText(/offer #4/)).toBeVisible()
  })

  it('opens a conversation with the buyer about the offer', async () => {
    const user = userEvent.setup()
    api.openCustomerConversation.mockResolvedValue({ id: 3 })
    show()
    await screen.findByText('Pat Buyer')
    await user.click(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Message the buyer' }),
    )
    expect(api.openCustomerConversation).toHaveBeenCalledWith(12)
    expect(await screen.findByText('conversation page')).toBeVisible()
  })

  it('says so when there are no offers', async () => {
    api.listBuyerOffers.mockResolvedValue(page([]))
    show()
    expect(await screen.findByText(/No open offers/)).toBeVisible()
  })

  it('shows a failed load', async () => {
    api.listBuyerOffers.mockRejectedValue(new Error('Network down'))
    show()
    expect(await screen.findByText('Network down')).toBeVisible()
  })
})

describe('Every field on the Offers page has help', () => {
  it('in the filter and an open counter', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('Pat Buyer')
    await user.click(
      within(rowOf('CC-000007')).getByRole('button', { name: 'Counter' }),
    )
    expect(uncovered(document.body)).toEqual([])
  })
})
