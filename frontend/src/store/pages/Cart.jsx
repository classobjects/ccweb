// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { api } from '../../shared/api'
import { useAuth } from '../../shared/auth-context'
import { lineCents, useCart } from '../cart-context'
import { fromCents } from '../../shared/cents'
import { money } from '../../shared/format'
import { useRequest } from '../../shared/useRequest'
import { shippingLines } from '../../shared/shipping-lines'
import PayPanel from '../PayPanel'

/** A line's amount, shown as the cart's total reckons it (`lineCents`). */
function lineMoney(line) {
  const cents = lineCents(line)
  return cents === null ? money(null) : money(fromCents(cents), line.coin.currency)
}

/**
 * A line's quantity box.
 *
 * It holds what is typed, and the cart takes it only when it is a whole
 * number of at least one. Passed straight through, clearing the box to type
 * a new number would be a quantity of zero -- a removal -- and "1.5" would be
 * a quantity. Leaving the box shows the cart's quantity again; Remove is the
 * way to drop a line. A number past the stock on hand is taken as the stock,
 * which the box then shows, and the line says how many there are.
 */
function QuantityInput({ coin, quantity, onChange }) {
  const [draft, setDraft] = useState(null)
  // Whether the last number typed was more than the stock on hand.
  const [capped, setCapped] = useState(false)

  function change(event) {
    const text = event.target.value
    const whole = /^\d+$/.test(text) && Number(text) >= 1
    // The cart holds a line to the stock. A number past it is not kept in
    // the box, which then shows what the cart took, with the reason beside.
    const over = whole && Number(text) > coin.quantity_available
    setCapped(over)
    setDraft(over ? null : text)
    if (whole) onChange(Number(text))
  }

  return (
    <>
      <input
        type="number"
        min="1"
        step="1"
        max={coin.quantity_available}
        value={draft ?? quantity}
        onChange={change}
        onBlur={() => setDraft(null)}
        className="qty"
        aria-label={`Quantity of ${coin.title}`}
      />
      {capped && (
        <output className="muted small">
          Only {coin.quantity_available} available.
        </output>
      )}
    </>
  )
}

/** One figure of the quote, as a row of the table's foot. */
function Figure({ label, value }) {
  return (
    <tr>
      <th colSpan={3}>{label}</th>
      <th>{money(value)}</th>
      <th />
    </tr>
  )
}

/**
 * The cart page: a line per listing with its quantity and line total, the
 * total, and the button that places the order.
 *
 * Placing an order needs a sign-in, so a visitor is sent to sign in and
 * brought back here. An order the server accepts empties the cart and is
 * thanked for by number; a refusal -- the stock went or the price changed
 * meanwhile -- is shown and the cart is kept.
 */
export default function Cart() {
  const { lines, setQuantity, remove, clear, total } = useCart()
  // The total is in the lines' own currency. Lines in two currencies have no
  // meaningful sum, so it shows as absent rather than as dollars.
  const currencies = [...new Set(lines.map(({ coin }) => coin.currency || 'USD'))]
  const { user } = useAuth()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [placed, setPlaced] = useState(null)
  const [busy, setBusy] = useState(false)
  // What the server would charge, for a signed-in buyer: it knows the
  // shipping address that shipping and sales tax come from. The key holds
  // everything the quote depends on, so a changed cart is quoted again.
  const items = lines.map((l) => ({
    listing_id: l.coin.id,
    quantity: l.quantity,
    expected_price: l.coin.price,
  }))
  const quote = useRequest(
    user && lines.length > 0 ? JSON.stringify(items) : null,
    () => api.quoteOrder(items),
  )
  const quoted = quote.data
  // Payments are on when the shop names a PayPal client; until the shop has
  // answered, nothing to pay with is offered. A shop that cannot say is taken
  // as taking none (the server refuses a payment it cannot take).
  const shop = useRequest('shop', () => api.getShop())
  const clientId = shop.data?.paypal_client_id || ''
  const incomplete = quoted ? quoted.missing.length > 0 : false

  /** The order is paid, or PayPal holds it pending: on to the orders. */
  function paid(order) {
    clear()
    navigate('/orders', {
      state: {
        notice:
          order.status === 'paid'
            ? 'Paid. Thank you.'
            : "Payment pending at PayPal. We'll email you when it clears.",
      },
    })
  }

  async function checkout() {
    setBusy(true)
    setError('')
    try {
      // Each line carries the price it was added at, so a listing repriced
      // since is refused rather than charged at a price never shown.
      // The total shown goes with it, so one that moved is refused too.
      const order = await api.createOrder(items, quoted.total)
      clear()
      setPlaced(order)
    } catch (err) {
      // A 409 here means the stock ran out or the price changed between
      // browsing and checkout; the server's message says which.
      setError(err.message)
      // A changed total or an incomplete account both mean the figures shown
      // are stale; they are fetched again beside the message.
      if (err.status === 409) quote.reload()
    } finally {
      setBusy(false)
    }
  }

  if (placed) {
    return (
      <section className="narrow">
        <h1>Thank you</h1>
        <p>
          Order #{placed.id} was placed for {money(placed.total_amount)}.
        </p>
        <p>
          <Link to="/orders">View your orders</Link> or{' '}
          <Link to="/">continue browsing</Link>.
        </p>
      </section>
    )
  }

  if (lines.length === 0) {
    return (
      <section>
        <h1>Cart</h1>
        <p className="muted">
          Your cart is empty. <Link to="/">Browse the catalog</Link>.
        </p>
      </section>
    )
  }

  return (
    <section>
      <h1>Cart</h1>
      {/* On a phone each row stacks into a card, a line per labeled cell. */}
      <table className="table stacks">
        <thead>
          <tr>
            <th>Item</th>
            <th>Unit price</th>
            <th>Quantity</th>
            <th>Line total</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {lines.map(({ coin, quantity }) => (
            <tr key={coin.id}>
              <td data-label="Item">
                <div className="cell-scroll">
                  <Link to={`/coins/${coin.id}`}>{coin.title}</Link>
                </div>
              </td>
              <td data-label="Unit price">{money(coin.price, coin.currency)}</td>
              <td data-label="Quantity">
                <QuantityInput
                  coin={coin}
                  quantity={quantity}
                  onChange={(next) => setQuantity(coin.id, next)}
                />
              </td>
              <td data-label="Line total">{lineMoney({ coin, quantity })}</td>
              <td>
                <button className="link" onClick={() => remove(coin.id)}>
                  Remove
                </button>
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          {quoted ? (
            <>
              <Figure label="Subtotal" value={quoted.subtotal} />
              {shippingLines(quoted.shipping, quoted.insurance).map(
                ([label, value]) => (
                  <Figure key={label} label={label} value={value} />
                ),
              )}
              <Figure label="Sales tax" value={quoted.tax} />
              <Figure label="Total" value={quoted.total} />
            </>
          ) : (
            <tr>
              <th colSpan={3}>Total</th>
              <th>
                {currencies.length > 1 ? money(null) : money(total, currencies[0])}
              </th>
              <th />
            </tr>
          )}
        </tfoot>
      </table>

      {error && <p className="error">{error}</p>}
      {quote.error && <p className="error">{quote.error}</p>}

      {user ? (
        incomplete ? (
          <p>
            <Link to="/account">Complete your account to check out</Link>
          </p>
        ) : clientId ? (
          quoted && (
            <PayPanel
              clientId={clientId}
              items={items}
              expectedTotal={quoted.total}
              onPaid={paid}
              onStale={quote.reload}
            />
          )
        ) : (
          !shop.busy && (
            <button onClick={checkout} disabled={busy || !quoted}>
              {busy ? 'Placing order...' : 'Place order'}
            </button>
          )
        )
      ) : (
        <p className="muted">
          <button onClick={() => navigate('/login', { state: { from: '/cart' } })}>
            Sign in to check out
          </button>
        </p>
      )}
    </section>
  )
}
