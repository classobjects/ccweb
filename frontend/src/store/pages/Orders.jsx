// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { api } from '../../shared/api'
import { useAuth } from '../../shared/auth-context'
import { date, dateMinute, money } from '../../shared/format'
import { useRequest } from '../../shared/useRequest'
import { shippingLines } from '../../shared/shipping-lines'
import PayPanel from '../PayPanel'

/**
 * PayPal's ways to pay, for an order the shop drew up for the buyer -- the
 * order an accepted offer placed, when charging the saved method did not go
 * through. Nothing is asked of PayPal until the buyer chooses Pay now.
 */
function PayNow({ order, onPaid, onStale }) {
  const [open, setOpen] = useState(false)
  const shop = useRequest(open ? 'shop' : null, () => api.getShop())
  const clientId = shop.data?.paypal_client_id || ''

  return (
    <div className="pay-now">
      <p className="notice small">
        Your accepted offer is waiting for payment. Pay by {dateMinute(order.pay_by)},
        or the order is canceled.
      </p>
      {!open && (
        <button type="button" onClick={() => setOpen(true)}>
          Pay now
        </button>
      )}
      {open && shop.busy && <p className="muted">Loading...</p>}
      {open && shop.error && <p className="error">{shop.error}</p>}
      {open && shop.data && !clientId && (
        <p className="muted">The shop is not taking payments right now.</p>
      )}
      {open && clientId && (
        <PayPanel
          clientId={clientId}
          start={(choice) => api.payOrder(order.id, choice)}
          onPaid={onPaid}
          onStale={onStale}
        />
      )}
    </div>
  )
}

/** One of an order's four figures, as a row of the table's foot. */
function Figure({ label, value }) {
  return (
    <tr>
      <th colSpan={2}>{label}</th>
      <th>{money(value)}</th>
    </tr>
  )
}

/**
 * The shopper's own orders.
 *
 * Only their own, whoever is signed in, an administrator included. Every
 * order, and changing an order's status, is the console's Sales page; the
 * shop has no admin view.
 */
export default function Orders() {
  const { user } = useAuth()
  const { data, error, busy, reload } = useRequest('mine', () => api.listMyOrders())
  const orders = data ?? []
  // What the page the buyer came from has to say, such as that a payment went through.
  const arrived = useLocation().state?.notice
  // What a payment made here has to say, once made.
  const [paidNotice, setPaidNotice] = useState('')
  const notice = paidNotice || arrived

  /** An order paid from here: say so, and read the orders again. */
  function paid(order) {
    setPaidNotice(
      order.status === 'paid'
        ? 'Paid. Thank you.'
        : "Payment pending at PayPal. We'll email you when it clears.",
    )
    reload()
  }

  if (busy && data === undefined) return <p className="muted">Loading...</p>

  return (
    <section>
      <h1>Your orders</h1>
      {notice && <output className="notice">{notice}</output>}
      {error && <p className="error">{error}</p>}
      {!error && orders.length === 0 && <p className="muted">No orders yet.</p>}

      {orders.map((order) => (
        <article
          key={order.id}
          className="order"
          aria-labelledby={`order-${order.id}-title`}
        >
          <header>
            <strong id={`order-${order.id}-title`}>Order #{order.id}</strong>
            <span className={`status status-${order.status}`}>{order.status}</span>
            <span className="muted small">{date(order.placed_at)}</span>
            <span className="grow" />
            <strong>{money(order.total_amount)}</strong>
          </header>
          {user?.role === 'customer' && (
            <p className="small">
              <Link to={`/messages?order=${order.id}`}>Message the seller</Link>
            </p>
          )}
          {order.paid_with && <p className="muted small">Paid by {order.paid_with}</p>}
          {order.payment_pending && (
            <p className="notice small">
              Payment pending: PayPal is still clearing it. Nothing more is needed from
              you.
            </p>
          )}
          {order.charge_pending &&
            order.status === 'pending' &&
            !order.payment_pending && (
              <p className="notice small">
                PayPal has not yet confirmed the charge for your accepted offer.
              </p>
            )}
          {order.pay_by && order.status === 'pending' && !order.payment_pending && (
            <PayNow order={order} onPaid={paid} onStale={reload} />
          )}

          <table className="table">
            <thead>
              <tr>
                <th>Item</th>
                <th>Qty</th>
                <th>Unit price</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((item) => (
                <tr key={item.id}>
                  <td>{item.title}</td>
                  <td>{item.quantity}</td>
                  <td>{money(item.unit_price)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <Figure label="Subtotal" value={order.subtotal_amount} />
              {shippingLines(order.shipping_amount, order.insurance_amount).map(
                ([label, value]) => (
                  <Figure key={label} label={label} value={value} />
                ),
              )}
              <Figure label="Sales tax" value={order.tax_amount} />
              <Figure label="Total" value={order.total_amount} />
            </tfoot>
          </table>
        </article>
      ))}
    </section>
  )
}
