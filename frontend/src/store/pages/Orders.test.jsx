// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', () => ({
  api: { listMyOrders: vi.fn() },
}))

import { api } from '../../shared/api'
import Orders from './Orders'
import { adminAuth, customerAuth, renderWithProviders } from '../../test/helpers'

const ORDER = {
  id: 42,
  status: 'shipped',
  placed_at: '2026-03-14T12:00:00Z',
  subtotal_amount: '250.00',
  shipping_amount: '5.00',
  tax_amount: '16.25',
  total_amount: '271.25',
  items: [
    {
      id: 7,
      listing_id: 3,
      title: '1881-S Morgan Silver Dollar',
      quantity: 1,
      unit_price: '250.00',
    },
  ],
}

beforeEach(() => vi.clearAllMocks())

describe('Orders', () => {
  it('says so plainly when there are no orders', async () => {
    api.listMyOrders.mockResolvedValue([])
    renderWithProviders(<Orders />, { auth: customerAuth() })
    expect(await screen.findByText('No orders yet.')).toBeInTheDocument()
  })

  it('lists an order with its number, status, date, contents and total', async () => {
    api.listMyOrders.mockResolvedValue([ORDER])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    expect(await screen.findByText(/order #42/i)).toBeInTheDocument()
    expect(screen.getByText('shipped')).toBeInTheDocument()
    // placed_at is what the API sends; a page reading any other field shows
    // no date at all.
    expect(screen.getByText(/2026/)).toBeInTheDocument()
    expect(screen.getByText('1881-S Morgan Silver Dollar')).toBeInTheDocument()
    expect(screen.getAllByText('$271.25').length).toBeGreaterThan(0)
  })

  it("shows the order's subtotal, shipping, sales tax and total", async () => {
    api.listMyOrders.mockResolvedValue([ORDER])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    const row = (label) => screen.getByRole('row', { name: new RegExp(`^${label}`) })
    await screen.findByText(/order #42/i)
    expect(row('Subtotal')).toHaveTextContent('$250.00')
    expect(row('Shipping')).toHaveTextContent('$5.00')
    expect(row('Sales tax')).toHaveTextContent('$16.25')
    expect(row('Total')).toHaveTextContent('$271.25')
  })

  it("is the shopper's own orders, and has no admin view even for an administrator", async () => {
    // Everyone's orders, and changing their status, live in the management console.
    api.listMyOrders.mockResolvedValue([ORDER])
    renderWithProviders(<Orders />, { auth: adminAuth() })

    expect(
      await screen.findByRole('heading', { name: 'Your orders' }),
    ).toBeInTheDocument()
    expect(api.listMyOrders).toHaveBeenCalled()
    expect(screen.queryByRole('combobox')).toBeNull()
    expect(screen.queryByText(/all orders/i)).toBeNull()
  })

  it('surfaces a load failure instead of rendering an empty page', async () => {
    api.listMyOrders.mockRejectedValue(new Error('service unavailable'))
    renderWithProviders(<Orders />, { auth: customerAuth() })
    expect(await screen.findByText('service unavailable')).toBeInTheDocument()
  })

  it('says what a paid order was paid with, and nothing for an unpaid one', async () => {
    api.listMyOrders.mockResolvedValue([
      { ...ORDER, id: 42, paid_with: 'Visa ending 4242' },
      { ...ORDER, id: 43, paid_with: null },
    ])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    expect(await screen.findByText('Paid by Visa ending 4242')).toBeInTheDocument()
    expect(screen.getAllByText(/^Paid by /)).toHaveLength(1)
  })

  it('says a payment PayPal still holds is pending, and only for that order', async () => {
    api.listMyOrders.mockResolvedValue([
      { ...ORDER, id: 42, status: 'pending', payment_pending: true },
      { ...ORDER, id: 43, payment_pending: false },
    ])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    expect(await screen.findAllByText(/^Payment pending/)).toHaveLength(1)
  })

  it('shows the notice a payment left on its way here', async () => {
    api.listMyOrders.mockResolvedValue([ORDER])
    renderWithProviders(<Orders />, {
      auth: customerAuth(),
      route: { pathname: '/orders', state: { notice: 'Paid. Thank you.' } },
    })

    expect(await screen.findByText('Paid. Thank you.')).toBeInTheDocument()
  })

  it('offers staff no Message the seller', async () => {
    api.listMyOrders.mockResolvedValue([ORDER])
    renderWithProviders(<Orders />, { auth: adminAuth() })

    await screen.findByText(/order #42/i)
    expect(screen.queryByRole('link', { name: 'Message the seller' })).toBeNull()
  })

  it('offers Message the seller on each order', async () => {
    api.listMyOrders.mockResolvedValue([ORDER, { ...ORDER, id: 43 }])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    const links = await screen.findAllByRole('link', { name: 'Message the seller' })
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      '/messages?order=42',
      '/messages?order=43',
    ])
  })
})
