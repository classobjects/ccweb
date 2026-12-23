// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { act, screen, waitFor } from '@testing-library/react'
import { Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', async (importOriginal) => ({
  ApiError: (await importOriginal()).ApiError,
  api: {
    createOrder: vi.fn(),
    quoteOrder: vi.fn(),
    getShop: vi.fn(),
    startCheckout: vi.fn(),
    captureCheckout: vi.fn(),
    abandonCheckout: vi.fn(),
  },
}))
vi.mock('../paypal', () => ({ loadPayPal: vi.fn() }))

import { ApiError, api } from '../../shared/api'
import { loadPayPal } from '../paypal'
import Cart from './Cart'
import {
  adminAuth,
  customerAuth,
  emptyCart,
  renderWithProviders,
} from '../../test/helpers'
import { fakePayPal } from '../../test/paypal-fake'

const QUOTE = {
  subtotal: '20.00',
  shipping: '5.00',
  tax: '1.50',
  total: '26.50',
  missing: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  api.quoteOrder.mockResolvedValue(QUOTE)
  api.getShop.mockResolvedValue({
    open: true,
    paypal_client_id: null,
    paypal_env: 'sandbox',
  })
})

const COIN = {
  id: 7,
  title: 'Morgan Dollar 1921',
  price: '10.00',
  currency: 'USD',
  quantity_available: 5,
}

function renderCart(options = {}) {
  const cart = emptyCart({
    lines: [{ coin: COIN, quantity: 2 }],
    count: 2,
    total: '20.00',
  })
  renderWithProviders(<Cart />, { cart, ...options })
  return cart
}

describe('Cart quantity', () => {
  it('keeps the line while its quantity box is cleared to type another', async () => {
    // A cleared box read as quantity 0 would be a removal: the line would
    // vanish between deleting "2" and typing "3".
    const user = userEvent.setup()
    const cart = renderCart()
    const box = screen.getByRole('spinbutton')

    await user.clear(box)
    expect(cart.setQuantity).not.toHaveBeenCalled()

    await user.type(box, '3')
    expect(cart.setQuantity).toHaveBeenCalledWith(7, 3)
  })

  it('never sets a fractional quantity', async () => {
    const user = userEvent.setup()
    const cart = renderCart()
    const box = screen.getByRole('spinbutton')

    await user.clear(box)
    await user.type(box, '1.5')

    for (const [, quantity] of cart.setQuantity.mock.calls) {
      expect(Number.isInteger(quantity)).toBe(true)
    }
  })

  it('shows the quantity in the cart again when the box is left empty', async () => {
    const user = userEvent.setup()
    renderCart()
    const box = screen.getByRole('spinbutton')

    await user.clear(box)
    await user.tab()

    expect(box).toHaveValue(2)
  })

  it('does not go on showing a number past the stock, and says what the stock is', async () => {
    // The cart holds a line to the stock on hand. A box still reading 9
    // beside a line total for fewer is two different quantities on one row.
    const user = userEvent.setup()
    renderCart()
    const box = screen.getByRole('spinbutton')

    await user.clear(box)
    await user.type(box, '9')

    expect(box).not.toHaveValue(9)
    expect(screen.getByText('Only 5 available.')).toBeInTheDocument()
  })

  it('says nothing about stock for a quantity within it', async () => {
    const user = userEvent.setup()
    renderCart()
    const box = screen.getByRole('spinbutton')

    await user.clear(box)
    await user.type(box, '4')

    expect(box).toHaveValue(4)
    expect(screen.queryByText(/^Only \d+ available\.$/)).toBeNull()
  })
})

describe('Cart checkout', () => {
  it('orders each line by its listing, quantity and the price it showed', async () => {
    const user = userEvent.setup()
    api.createOrder.mockResolvedValue({ id: 42, total_amount: '20.00' })
    renderCart({ auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Place order' }))

    expect(api.createOrder).toHaveBeenCalledWith(
      [{ listing_id: 7, quantity: 2, expected_price: '10.00' }],
      '26.50',
    )
  })

  it('keeps the cart and says so when a price changed before checkout', async () => {
    const user = userEvent.setup()
    const refusal = 'The price of listing 7 changed from 10.00 to 12.00'
    api.createOrder.mockRejectedValue(new ApiError(409, refusal))
    const cart = renderCart({ auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Place order' }))

    expect(await screen.findByText(refusal)).toBeInTheDocument()
    expect(cart.clear).not.toHaveBeenCalled()
    expect(await screen.findByRole('button', { name: 'Place order' })).toBeEnabled()
  })

  it('empties the cart and names the order once it is placed', async () => {
    const user = userEvent.setup()
    api.createOrder.mockResolvedValue({ id: 42, total_amount: '20.00' })
    const cart = renderCart({ auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Place order' }))

    expect(await screen.findByText(/Order #42 was placed for \$20\.00/)).toBeVisible()
    expect(cart.clear).toHaveBeenCalledTimes(1)
  })

  it('keeps the cart and shows why when the order is refused', async () => {
    const user = userEvent.setup()
    api.createOrder.mockRejectedValue(new Error('Only 1 of listing 7 remain'))
    const cart = renderCart({ auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Place order' }))

    expect(await screen.findByText('Only 1 of listing 7 remain')).toBeInTheDocument()
    expect(cart.clear).not.toHaveBeenCalled()
    // Still the cart, with its button back, so the order can be tried again.
    expect(await screen.findByRole('button', { name: 'Place order' })).toBeEnabled()
  })

  it('sends a visitor to sign in, to come back to the cart', async () => {
    // Without `from`, signing in lands on the catalog and the cart they were
    // checking out has to be found again.
    const user = userEvent.setup()

    /** Stands in for the sign-in page: says where it was asked to return to. */
    function CameFrom() {
      return <p>sign in, then {useLocation().state?.from}</p>
    }
    const cart = emptyCart({
      lines: [{ coin: COIN, quantity: 2 }],
      count: 2,
      total: '20.00',
    })
    renderWithProviders(
      <Routes>
        <Route path="/cart" element={<Cart />} />
        <Route path="/login" element={<CameFrom />} />
      </Routes>,
      { cart, route: '/cart' },
    )

    expect(screen.queryByRole('button', { name: 'Place order' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Sign in to check out' }))

    expect(screen.getByText('sign in, then /cart')).toBeInTheDocument()
    expect(api.createOrder).not.toHaveBeenCalled()
  })
})

describe('Cart totals', () => {
  it('shows the subtotal, shipping, sales tax and total the server quotes', async () => {
    renderCart({ auth: customerAuth() })

    expect(await screen.findByText('Sales tax')).toBeInTheDocument()
    expect(screen.getByText('Subtotal')).toBeInTheDocument()
    expect(screen.getByText('Shipping')).toBeInTheDocument()
    expect(screen.getByText('$26.50')).toBeInTheDocument()
    expect(screen.getByText('$5.00')).toBeInTheDocument()
    expect(screen.getByText('$1.50')).toBeInTheDocument()
    expect(api.quoteOrder).toHaveBeenCalledWith([
      { listing_id: 7, quantity: 2, expected_price: '10.00' },
    ])
  })

  it('shows the insurance on its own line, taken out of the shipping', async () => {
    api.quoteOrder.mockResolvedValue({ ...QUOTE, shipping: '9.55', insurance: '4.55' })
    renderCart({ auth: customerAuth() })

    const row = (label) => screen.getByRole('row', { name: new RegExp(`^${label}`) })
    expect(await screen.findByText('Insurance')).toBeInTheDocument()
    expect(row('Shipping')).toHaveTextContent('$5.00')
    expect(row('Insurance')).toHaveTextContent('$4.55')
  })

  it('asks for no quote of a visitor who is not signed in', () => {
    renderCart()
    expect(api.quoteOrder).not.toHaveBeenCalled()
  })

  it('replaces Checkout with a link to the account while it lacks something', async () => {
    api.quoteOrder.mockResolvedValue({ ...QUOTE, missing: ['phone'] })
    renderCart({ auth: customerAuth() })

    const link = await screen.findByRole('link', {
      name: 'Complete your account to check out',
    })
    expect(link).toHaveAttribute('href', '/account')
    expect(screen.queryByRole('button', { name: 'Place order' })).toBeNull()
  })

  it('shows a total that changed and quotes again', async () => {
    const user = userEvent.setup()
    const message = 'The total has changed to $27.00; review your cart'
    api.createOrder.mockRejectedValue(new ApiError(409, message))
    renderCart({ auth: customerAuth() })

    await user.click(await screen.findByRole('button', { name: 'Place order' }))

    expect(await screen.findByText(message)).toBeInTheDocument()
    await waitFor(() => expect(api.quoteOrder).toHaveBeenCalledTimes(2))
  })

  it('lets a manager who shops place the order, as the quote asks nothing of them', async () => {
    renderCart({ auth: adminAuth() })

    expect(await screen.findByRole('button', { name: 'Place order' })).toBeEnabled()
    expect(screen.queryByRole('link', { name: /complete your account/i })).toBeNull()
  })

  it('shows why a quote was refused', async () => {
    api.quoteOrder.mockRejectedValue(new ApiError(409, 'Only 1 of listing 7 remain'))
    renderCart({ auth: customerAuth() })

    expect(await screen.findByText('Only 1 of listing 7 remain')).toBeInTheDocument()
  })
})

describe('Cart paying through PayPal', () => {
  const ITEMS = [{ listing_id: 7, quantity: 2, expected_price: '10.00' }]
  let sdk

  /** Stands in for the orders page: shows the notice it was sent with. */
  function OrdersPage() {
    return <p>orders: {useLocation().state?.notice}</p>
  }

  /** Render the cart with payments on, the SDK loaded; the cart's actions. */
  async function renderPaying() {
    const cart = emptyCart({
      lines: [{ coin: COIN, quantity: 2 }],
      count: 2,
      total: '20.00',
    })
    renderWithProviders(
      <Routes>
        <Route path="/cart" element={<Cart />} />
        <Route path="/orders" element={<OrdersPage />} />
      </Routes>,
      { cart, auth: customerAuth(), route: '/cart' },
    )
    await waitFor(() => expect(sdk.buttons.length).toBeGreaterThan(0))
    return cart
  }

  /** The newest PayPal or Venmo button the page made. */
  const button = (source) =>
    sdk.buttons.findLast((b) => b.options.fundingSource === source)

  beforeEach(() => {
    sdk = fakePayPal()
    loadPayPal.mockResolvedValue(sdk)
    api.getShop.mockResolvedValue({
      open: true,
      paypal_client_id: 'CLIENT',
      paypal_env: 'sandbox',
    })
    api.startCheckout.mockResolvedValue({ order_id: 42, paypal_order_id: 'PP-1' })
    api.abandonCheckout.mockResolvedValue(null)
  })

  it('offers PayPal, Venmo and card fields instead of Place order', async () => {
    await renderPaying()

    expect(loadPayPal).toHaveBeenCalledWith({ clientId: 'CLIENT', purpose: 'checkout' })
    expect(button('paypal')).toBeDefined()
    expect(button('venmo')).toBeDefined()
    expect(sdk.cardFields).toHaveLength(1)
    expect(screen.queryByRole('button', { name: 'Place order' })).toBeNull()
    expect(screen.getByText('Total')).toBeInTheDocument()
    expect(screen.getByText('Sales tax')).toBeInTheDocument()
    expect(screen.getByLabelText('Save this card for next time')).not.toBeChecked()
  })

  it('places the order for the button used and never saves PayPal or Venmo', async () => {
    await renderPaying()

    await expect(button('paypal').options.createOrder({}, {})).resolves.toBe('PP-1')
    expect(api.startCheckout).toHaveBeenLastCalledWith(ITEMS, '26.50', {
      method: 'paypal',
      saveMethod: false,
    })
    await button('venmo').options.createOrder({}, {})
    expect(api.startCheckout).toHaveBeenLastCalledWith(ITEMS, '26.50', {
      method: 'venmo',
      saveMethod: false,
    })
  })

  it('saves a card only when the box beside the card fields is checked', async () => {
    const user = userEvent.setup()
    await renderPaying()
    const card = sdk.cardFields[0]

    await card.options.createOrder()
    expect(api.startCheckout).toHaveBeenLastCalledWith(ITEMS, '26.50', {
      method: 'card',
      saveMethod: false,
    })
    await user.click(screen.getByLabelText('Save this card for next time'))
    await card.options.createOrder()
    expect(api.startCheckout).toHaveBeenLastCalledWith(ITEMS, '26.50', {
      method: 'card',
      saveMethod: true,
    })
    // Not offered for a button's payment, even with the box checked.
    await button('paypal').options.createOrder({}, {})
    expect(api.startCheckout).toHaveBeenLastCalledWith(ITEMS, '26.50', {
      method: 'paypal',
      saveMethod: false,
    })
  })

  it('submits the card fields from Pay by card', async () => {
    const user = userEvent.setup()
    await renderPaying()

    const pay = screen.getByRole('button', { name: 'Pay by card' })
    await waitFor(() => expect(pay).toBeEnabled())
    await user.click(pay)

    expect(sdk.cardFields[0].submit).toHaveBeenCalledTimes(1)
  })

  it('captures an approved payment, clears the cart and goes to Orders', async () => {
    api.captureCheckout.mockResolvedValue({ id: 42, status: 'paid' })
    const cart = await renderPaying()
    await button('paypal').options.createOrder({}, {})

    await button('paypal').options.onApprove({ orderID: 'PP-1' }, {})

    expect(api.captureCheckout).toHaveBeenCalledWith(42)
    expect(cart.clear).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('orders: Paid. Thank you.')).toBeInTheDocument()
  })

  it('does not say Paid when PayPal holds the payment pending', async () => {
    api.captureCheckout.mockResolvedValue({ id: 42, status: 'pending' })
    const cart = await renderPaying()
    await button('paypal').options.createOrder({}, {})

    await button('paypal').options.onApprove({ orderID: 'PP-1' }, {})

    expect(cart.clear).toHaveBeenCalledTimes(1)
    expect(
      await screen.findByText(
        "orders: Payment pending at PayPal. We'll email you when it clears.",
      ),
    ).toBeInTheDocument()
  })

  it('restarts PayPal and shows the message when the method is declined', async () => {
    const message = 'That payment method was declined. Choose another.'
    api.captureCheckout.mockRejectedValue(
      new ApiError(422, message, { detail: message, issue: 'INSTRUMENT_DECLINED' }),
    )
    const cart = await renderPaying()
    await button('paypal').options.createOrder({}, {})
    const actions = { restart: vi.fn() }

    await button('paypal').options.onApprove({ orderID: 'PP-1' }, actions)

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(actions.restart).toHaveBeenCalledTimes(1)
    expect(api.abandonCheckout).not.toHaveBeenCalled()
    expect(cart.clear).not.toHaveBeenCalled()
  })

  it('abandons a payment declined outright and draws the buttons afresh', async () => {
    const message = 'That payment method was declined. Choose another.'
    api.captureCheckout.mockRejectedValue(
      new ApiError(422, message, { detail: message, issue: 'PAYMENT_DENIED' }),
    )
    const cart = await renderPaying()
    await button('paypal').options.createOrder({}, {})
    const drawn = sdk.buttons.length
    const actions = { restart: vi.fn() }

    await button('paypal').options.onApprove({ orderID: 'PP-1' }, actions)

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(api.abandonCheckout).toHaveBeenCalledWith(42)
    expect(actions.restart).not.toHaveBeenCalled()
    await waitFor(() => expect(sdk.buttons.length).toBeGreaterThan(drawn))
    expect(cart.clear).not.toHaveBeenCalled()
    // The next attempt is a new checkout.
    await button('paypal').options.createOrder({}, {})
    expect(api.startCheckout).toHaveBeenCalledTimes(2)
  })

  it('abandons the order when the buyer closes PayPal', async () => {
    await renderPaying()
    await button('paypal').options.createOrder({}, {})

    await button('paypal').options.onCancel({ orderID: 'PP-1' })

    expect(api.abandonCheckout).toHaveBeenCalledWith(42)
  })

  it('abandons the order and says so when PayPal reports an error', async () => {
    await renderPaying()
    await button('paypal').options.createOrder({}, {})

    await button('paypal').options.onError(new Error('boom'))

    expect(api.abandonCheckout).toHaveBeenCalledWith(42)
    expect(await screen.findByText('boom')).toBeInTheDocument()
  })

  it('shows why the order was refused and quotes again when the figures moved', async () => {
    const message = 'The total has changed to $27.00; review your cart'
    api.startCheckout.mockRejectedValue(new ApiError(409, message))
    await renderPaying()

    await expect(button('paypal').options.createOrder({}, {})).rejects.toThrow(message)

    expect(await screen.findByText(message)).toBeInTheDocument()
    await waitFor(() => expect(api.quoteOrder).toHaveBeenCalledTimes(2))
    expect(api.abandonCheckout).not.toHaveBeenCalled()
  })

  it('shows a script that could not load, with no buttons', async () => {
    loadPayPal.mockRejectedValue(new Error('PayPal could not be loaded.'))
    renderWithProviders(<Cart />, {
      cart: emptyCart({
        lines: [{ coin: COIN, quantity: 2 }],
        count: 2,
        total: '20.00',
      }),
      auth: customerAuth(),
    })

    expect(await screen.findByText('PayPal could not be loaded.')).toBeInTheDocument()
  })

  it('keeps release 1 Place order while payments are off', async () => {
    api.getShop.mockResolvedValue({ open: true, paypal_client_id: null })
    renderCart({ auth: customerAuth() })

    expect(await screen.findByRole('button', { name: 'Place order' })).toBeEnabled()
    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('offers no way to pay while the account lacks something', async () => {
    api.quoteOrder.mockResolvedValue({ ...QUOTE, missing: ['phone'] })
    renderCart({ auth: customerAuth() })

    expect(
      await screen.findByRole('link', { name: 'Complete your account to check out' }),
    ).toBeInTheDocument()
    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('falls back to Place order when the shop cannot say whether it takes payments', async () => {
    api.getShop.mockRejectedValue(new Error('down'))
    renderCart({ auth: customerAuth() })

    expect(await screen.findByRole('button', { name: 'Place order' })).toBeEnabled()
    expect(loadPayPal).not.toHaveBeenCalled()
  })

  it('reuses the open order when the same method is chosen again', async () => {
    await renderPaying()

    await expect(button('paypal').options.createOrder({}, {})).resolves.toBe('PP-1')
    await expect(button('paypal').options.createOrder({}, {})).resolves.toBe('PP-1')

    expect(api.startCheckout).toHaveBeenCalledTimes(1)
  })

  it('abandons the open order before another method starts its own', async () => {
    api.startCheckout
      .mockResolvedValueOnce({ order_id: 42, paypal_order_id: 'PP-1' })
      .mockResolvedValueOnce({ order_id: 43, paypal_order_id: 'PP-2' })
    await renderPaying()
    await button('paypal').options.createOrder({}, {})

    await expect(sdk.cardFields[0].options.createOrder()).resolves.toBe('PP-2')

    expect(api.abandonCheckout).toHaveBeenCalledWith(42)
    // And the approval of the first window captures the first order.
    api.captureCheckout.mockRejectedValue(
      new ApiError(409, 'This order was canceled; nothing was charged.'),
    )
    await button('paypal').options.onApprove({ orderID: 'PP-1' }, {})
    expect(api.captureCheckout).toHaveBeenCalledWith(42)
  })

  it('captures the order its own PayPal order names', async () => {
    api.startCheckout
      .mockResolvedValueOnce({ order_id: 42, paypal_order_id: 'PP-1' })
      .mockResolvedValueOnce({ order_id: 43, paypal_order_id: 'PP-2' })
    api.captureCheckout.mockResolvedValue({ id: 43, status: 'paid' })
    await renderPaying()
    await button('paypal').options.createOrder({}, {})
    await sdk.cardFields[0].options.createOrder()

    await sdk.cardFields[0].options.onApprove({ orderID: 'PP-2' })

    expect(api.captureCheckout).toHaveBeenCalledWith(43)
  })

  it('keeps Pay by card off while a PayPal window is open on an order', async () => {
    await renderPaying()
    const pay = screen.getByRole('button', { name: 'Pay by card' })
    await waitFor(() => expect(pay).toBeEnabled())

    await act(() => button('paypal').options.createOrder({}, {}))
    expect(pay).toBeDisabled()

    await act(() => button('paypal').options.onCancel({}))
    await waitFor(() => expect(pay).toBeEnabled())
  })

  describe('when a capture cannot be confirmed', () => {
    const UNCONFIRMED =
      'We could not confirm your payment. You may have been charged -- check your Orders before paying again.'

    /** Approve with the server answering 502: the outcome is not known. */
    async function approveUnconfirmed() {
      api.captureCheckout.mockRejectedValue(
        new ApiError(502, 'PayPal could not complete the payment. Try again.'),
      )
      const cart = await renderPaying()
      await button('paypal').options.createOrder({}, {})
      await act(() => button('paypal').options.onApprove({ orderID: 'PP-1' }, {}))
      return cart
    }

    it('says the buyer may have been charged and offers Retry', async () => {
      const cart = await approveUnconfirmed()

      expect(await screen.findByText(UNCONFIRMED)).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled()
      expect(api.abandonCheckout).not.toHaveBeenCalled()
      expect(cart.clear).not.toHaveBeenCalled()
    })

    it('captures the same order again on Retry, and finishes when it was paid', async () => {
      const user = userEvent.setup()
      const cart = await approveUnconfirmed()
      api.captureCheckout.mockResolvedValue({ id: 42, status: 'paid' })

      await user.click(await screen.findByRole('button', { name: 'Retry' }))

      expect(api.captureCheckout).toHaveBeenCalledTimes(2)
      expect(api.captureCheckout).toHaveBeenLastCalledWith(42)
      expect(cart.clear).toHaveBeenCalledTimes(1)
      expect(await screen.findByText('orders: Paid. Thank you.')).toBeInTheDocument()
    })

    it('starts no new checkout and abandons nothing while it is unsettled', async () => {
      await approveUnconfirmed()

      await expect(button('paypal').options.createOrder({}, {})).rejects.toThrow(
        /could not confirm/,
      )
      await button('paypal').options.onError(new Error('later'))
      await button('paypal').options.onCancel({})

      expect(api.startCheckout).toHaveBeenCalledTimes(1)
      expect(api.abandonCheckout).not.toHaveBeenCalled()
    })

    it('treats a network failure the same way', async () => {
      api.captureCheckout.mockRejectedValue(new TypeError('Failed to fetch'))
      await renderPaying()
      await button('paypal').options.createOrder({}, {})
      await act(() => button('paypal').options.onApprove({ orderID: 'PP-1' }, {}))

      expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
    })
  })

  it('keeps the buyer on a late-capture message, with no controls to pay again', async () => {
    const message = 'This order was canceled; the owner will refund your payment.'
    api.captureCheckout.mockRejectedValue(new ApiError(409, message))
    const cart = await renderPaying()
    await button('paypal').options.createOrder({}, {})
    const drawn = sdk.buttons.length

    await act(() => button('paypal').options.onApprove({ orderID: 'PP-1' }, {}))

    expect(await screen.findByText(message)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See your orders' })).toHaveAttribute(
      'href',
      '/orders',
    )
    expect(screen.queryByRole('button', { name: 'Pay by card' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull()
    expect(sdk.buttons).toHaveLength(drawn)
    await expect(button('paypal').options.createOrder({}, {})).rejects.toThrow()
    expect(api.startCheckout).toHaveBeenCalledTimes(1)
    expect(api.abandonCheckout).not.toHaveBeenCalled()
    expect(cart.clear).not.toHaveBeenCalled()
  })

  it('shows a refusal to draw PayPal rather than losing it', async () => {
    sdk = fakePayPal()
    sdk.Buttons.mockImplementation((options) => {
      const made = {
        options,
        isEligible: () => true,
        render: vi.fn().mockRejectedValue(new Error('container')),
        close: vi.fn(),
      }
      sdk.buttons.push(made)
      return made
    })
    loadPayPal.mockResolvedValue(sdk)
    await renderPaying()

    expect(
      await screen.findByText(/could not show its payment options/),
    ).toBeInTheDocument()
  })

  it('hides the card section when PayPal offers no card fields', async () => {
    sdk = fakePayPal({ cardEligible: false })
    loadPayPal.mockResolvedValue(sdk)
    await renderPaying()

    expect(screen.getByText('Or pay by card')).not.toBeVisible()
    expect(screen.queryByRole('button', { name: 'Pay by card' })).toBeNull()
  })
})
