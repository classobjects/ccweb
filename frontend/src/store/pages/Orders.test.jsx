// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', () => ({
  api: {
    listMyOrders: vi.fn(),
    getShop: vi.fn(),
    payOrder: vi.fn(),
    captureCheckout: vi.fn(),
    abandonCheckout: vi.fn(),
  },
}))
vi.mock('../paypal', () => ({ loadPayPal: vi.fn() }))

import { api } from '../../shared/api'
import { loadPayPal } from '../paypal'
import Orders from './Orders'
import { adminAuth, customerAuth, renderWithProviders } from '../../test/helpers'
import { fakePayPal } from '../../test/paypal-fake'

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

  it('shows the insurance an order was charged on its own line', async () => {
    api.listMyOrders.mockResolvedValue([
      { ...ORDER, shipping_amount: '9.55', insurance_amount: '4.55' },
    ])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    const row = (label) => screen.getByRole('row', { name: new RegExp(`^${label}`) })
    await screen.findByText(/order #42/i)
    expect(row('Shipping')).toHaveTextContent('$5.00')
    expect(row('Insurance')).toHaveTextContent('$4.55')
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

describe('Pay now on an accepted offer', () => {
  /** An unpaid order an accepted offer placed, to be paid by `pay_by`. */
  const OWED = {
    ...ORDER,
    id: 42,
    status: 'pending',
    pay_by: '2026-12-16T12:00:00Z',
  }
  let sdk

  beforeEach(() => {
    sdk = fakePayPal()
    loadPayPal.mockResolvedValue(sdk)
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: 'CLIENT' })
    api.payOrder.mockResolvedValue({ order_id: 42, paypal_order_id: 'PP-9' })
    api.abandonCheckout.mockResolvedValue(null)
  })

  it('is offered only on an unpaid order an accepted offer placed', async () => {
    api.listMyOrders.mockResolvedValue([OWED, { ...ORDER, id: 43, pay_by: null }])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    const buttons = await screen.findAllByRole('button', { name: 'Pay now' })
    expect(buttons).toHaveLength(1)
    // The deadline to the minute, in the store's date style, no seconds.
    expect(screen.getByText(/Pay by Dec 16, 2026, 12:00 PM,/)).toBeInTheDocument()
    expect(
      screen.getByText(/Your accepted offer is waiting for payment/),
    ).toBeInTheDocument()
    // Nothing is asked of PayPal until the buyer chooses to pay.
    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('says PayPal has yet to confirm the shop charge, with no Pay now', async () => {
    api.listMyOrders.mockResolvedValue([
      { ...OWED, pay_by: null, charge_pending: true },
      { ...ORDER, id: 43, pay_by: null, charge_pending: false },
    ])
    renderWithProviders(<Orders />, { auth: customerAuth() })

    const order = await screen.findByRole('article', { name: 'Order #42' })
    expect(
      within(order).getByText(
        'PayPal has not yet confirmed the charge for your accepted offer.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Pay now' })).toBeNull()
    const other = screen.getByRole('article', { name: 'Order #43' })
    expect(within(other).queryByText(/has not yet confirmed/)).toBeNull()
  })

  it('opens PayPal for that order and captures it', async () => {
    api.listMyOrders.mockResolvedValue([OWED])
    api.captureCheckout.mockResolvedValue({ ...OWED, status: 'paid', pay_by: null })
    const user = userEvent.setup()
    renderWithProviders(<Orders />, { auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Pay now' }))
    await waitFor(() => expect(sdk.buttons.length).toBeGreaterThan(0))
    const paypal = sdk.buttons.findLast((b) => b.options.fundingSource === 'paypal')

    await expect(paypal.options.createOrder({}, {})).resolves.toBe('PP-9')
    expect(api.payOrder).toHaveBeenCalledWith(42, {
      method: 'paypal',
      saveMethod: false,
    })

    api.listMyOrders.mockResolvedValue([{ ...OWED, status: 'paid', pay_by: null }])
    await paypal.options.onApprove({ orderID: 'PP-9' }, {})
    expect(api.captureCheckout).toHaveBeenCalledWith(42)
    expect(await screen.findByText('Paid. Thank you.')).toBeInTheDocument()
    const order = screen.getByRole('article', { name: 'Order #42' })
    expect(within(order).queryByRole('button', { name: 'Pay now' })).toBeNull()
  })
})
