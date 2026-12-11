// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'

import { api } from '../api'
import { date, money } from '../../shared/format'
import ModalDialog from '../ModalDialog'
import HelpScope from '../HelpScope'
import Pager from '../Pager'
import OrderEditor from './orders/OrderEditor'
import OrderHistory from './orders/OrderHistory'
import OrderPayments from './orders/OrderPayments'

/**
 * Every order, for working through them.
 *
 * The shop shows a customer their own orders. The console is a superset of
 * the shop, so the owner gets all of them here, with who placed each and
 * what is in it, and a picker over the whole status vocabulary, which the
 * shop only displays.
 */

//: `sales_order_status` codes, in the order an order moves through them.
const STATUSES = [
  'pending',
  'paid',
  'packed',
  'shipped',
  'delivered',
  'canceled',
  'refunded',
]

//: The statuses from which canceling returns no stock, mirroring
//: `order_writes.NO_STOCK_RETURN_STATUSES` (less `canceled`, which is
//: disabled on its own). The goods have left, or the money went back, so
//: nothing is put back and nothing can be stranded. Kept in the same order
//: as STATUSES above for reading, not because anything here depends on it.
const NO_STOCK_RETURN_STATUSES = new Set(['packed', 'shipped', 'delivered', 'refunded'])

//: The statuses PayPal alone sets on an order it took the money for: its
//: capture says `paid` and its refunds say `refunded`, so the server refuses
//: either chosen by hand and the dropdown does not offer them.
const PAYPAL_ONLY_STATUSES = new Set(['paid', 'refunded'])

/**
 * The statuses `order`'s dropdown offers. An order paid through PayPal is
 * not offered `paid` or `refunded`, except the one it is in, which the
 * dropdown must still show as chosen.
 */
const statusesFor = (order) =>
  order.paid_by_paypal
    ? STATUSES.filter((s) => !PAYPAL_ONLY_STATUSES.has(s) || s === order.status)
    : STATUSES

//: Orders asked for at a time. The server pages the list (`limit`, `offset`)
//: and says how many there are in all.
const PAGE_SIZE = 100

/**
 * Why the server would refuse moving `order` to `status`, or null when it
 * would not. Every option stays live; choosing a refused one sends nothing
 * and shows this instead, the reason the server's 409 would give.
 *
 * A canceled order's stock is back on sale, so it cannot be moved on.
 * Canceling or refunding an unshipped order returns its stock, which has
 * nowhere to go when a listing has ended: a sale recorded from another
 * platform ended its listing, and a lot bought in the shop ends its listing
 * at checkout (each line says so, `listing_ended`). Once shipped, either
 * returns no stock -- canceling is how a refund is recorded, and an
 * `auction_house` sale is created `delivered` -- so it is not refused.
 * "Unshipped" is read here from the current status; the server reads the
 * order's history as well, so an order set back from `shipped` is refused
 * here though the server would take it.
 */
function refusal(order, status) {
  if (order.status === 'canceled' && status !== 'canceled') {
    return (
      `Order #${order.id} is canceled and its stock has been returned. ` +
      'Place a new order instead.'
    )
  }
  const returnsStock = status === 'canceled' || status === 'refunded'
  if (!returnsStock || NO_STOCK_RETURN_STATUSES.has(order.status)) return null
  if (order.sales_venue_code !== 'store') {
    return (
      `Sold on ${order.sales_venue_name}, whose listing ended with the sale ` +
      `-- there is no stock to return, so order #${order.id} cannot be ${status} ` +
      'before it ships.'
    )
  }
  if (order.items.some((line) => line.listing_ended)) {
    return (
      'Its listing has ended (a lot ends when it is bought) -- there is no ' +
      `stock to return, so order #${order.id} cannot be ${status} before it ships.`
    )
  }
  return null
}

/**
 * The Sales page: the orders a page at a time, newest first, filtered by
 * status on the server, each with a status picker, its history, and an
 * editor while it is pending or paid.
 *
 * A status is saved as it is chosen, and the order the server answers with
 * takes its row's place. A change that would put stock back on sale -- a
 * cancellation, or a refund before shipping -- is asked about first, and is
 * refused with its reason where there is no listing to return it to. A
 * refused change, and a placed or revised order, read the page again.
 */
export default function Orders() {
  // `{rows, total}` for the page on screen; null until the first answer.
  const [page, setPage] = useState(null)
  // The latest load failed. Cleared by the next one that succeeds.
  const [loadError, setLoadError] = useState('')
  // A failed status change, which stays said while the list reloads.
  const [actionError, setActionError] = useState('')
  const error = actionError || loadError
  const [show, setShow] = useState('')
  // Only the orders flagged for the owner's attention.
  const [attentionOnly, setAttentionOnly] = useState(false)
  const [offset, setOffset] = useState(0)
  // Bumped to read the page again after a write.
  const [reloads, setReloads] = useState(0)
  // 'new' or an order being placed or revised; null when the editor is closed.
  const [editing, setEditing] = useState(null)
  // The order whose history dialog is open; null when it is closed.
  const [historyOf, setHistoryOf] = useState(null)
  // The id of the order whose Payment dialog is open; the order itself is read
  // from the page, so a refund or a reload shows through.
  const [paymentOf, setPaymentOf] = useState(null)

  // Held here rather than in a `useRequest`, which would own the list: a
  // status change puts its one order back in place without asking again.
  useEffect(() => {
    let canceled = false
    api
      .listOrders({
        status: show,
        limit: PAGE_SIZE,
        offset,
        attention: attentionOnly || undefined,
      })
      .then((answer) => {
        if (canceled) return
        setPage(answer)
        setLoadError('')
      })
      .catch((err) => !canceled && setLoadError(err.message))
    return () => {
      canceled = true
    }
  }, [show, attentionOnly, offset, reloads])

  const reload = () => setReloads((n) => n + 1)

  // An order the server answered with takes its row's place.
  const replaceRow = (saved) =>
    setPage((current) => ({
      ...current,
      rows: current.rows.map((o) => (o.id === saved.id ? saved : o)),
    }))

  async function changeStatus(order, status) {
    const refused = refusal(order, status)
    if (refused) {
      setActionError(refused)
      return
    }
    // Canceling an unshipped order puts its stock back on sale, and the
    // server then refuses to move the order on again -- so it is asked about.
    // Refunding one before it ships does the same.
    if (
      status === 'canceled' &&
      !window.confirm(
        `Cancel order #${order.id} for ${order.customer_name}? Unshipped stock goes ` +
          'back on sale, and a canceled order cannot be reopened.',
      )
    ) {
      return
    }
    if (
      status === 'refunded' &&
      !NO_STOCK_RETURN_STATUSES.has(order.status) &&
      !window.confirm(
        `Refund order #${order.id} for ${order.customer_name}? It has not shipped, ` +
          'so its stock goes back on sale and the order cannot then be shipped.',
      )
    ) {
      return
    }
    try {
      // The version the list was read at, so a status chosen from a page
      // someone else has since moved on is refused rather than applied.
      const saved = await api.setOrderStatus(order.id, status, order.version)
      setActionError('')
      // A status change touches that order and no other, so its row takes
      // the answer -- new status and version -- and the page is not read
      // again. It stays on screen under a status filter it no longer
      // matches, showing what was just done, until the next load.
      replaceRow(saved)
    } catch (err) {
      setActionError(err.message)
      // Refused, often because someone else moved the order on: read the
      // page again to show where it stands now.
      reload()
    }
  }

  if (!page && error) return <p className="error">{error}</p>
  if (!page) return <p className="muted">Loading...</p>

  const shown = page.rows
  const payingFor = shown.find((o) => o.id === paymentOf)

  return (
    <section>
      <h1>Sales</h1>

      <div className="row">
        <button onClick={() => setEditing('new')}>New order</button>
      </div>

      <HelpScope>
        <div className="row">
          <label data-help="order_status_filter">
            Show{/* */}
            <select
              value={show}
              onChange={(e) => {
                setShow(e.target.value)
                setOffset(0)
              }}
            >
              <option value="">every status</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label data-help="order_attention_filter">
            <input
              type="checkbox"
              checked={attentionOnly}
              onChange={(e) => {
                setAttentionOnly(e.target.checked)
                setOffset(0)
              }}
            />{' '}
            Needs attention
          </label>
          <Pager
            offset={offset}
            shown={shown.length}
            total={page.total}
            pageSize={PAGE_SIZE}
            onOffset={setOffset}
          />
        </div>

        {error && <p className="error">{error}</p>}
        {shown.length === 0 && <p className="muted">No orders to show.</p>}

        {shown.length > 0 && (
          // On a phone each row stacks into a card, a line per labeled cell.
          <table className="table stacks">
            <thead>
              <tr>
                <th>Order</th>
                <th>Placed</th>
                <th>Customer</th>
                <th>Items</th>
                <th>Total</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {shown.map((order) => (
                <tr key={order.id}>
                  <td data-label="Order" className="mono">
                    #{order.id}
                  </td>
                  <td data-label="Placed">{date(order.placed_at)}</td>
                  <td data-label="Customer">
                    <div className="cell-scroll">
                      {order.customer_name}
                      {order.customer_email && (
                        <div className="muted">{order.customer_email}</div>
                      )}
                      {order.placed_by_email &&
                        order.placed_by_email !== order.customer_email && (
                          <div className="muted">
                            entered by {order.placed_by_email}
                          </div>
                        )}
                    </div>
                  </td>
                  <td data-label="Items">
                    <div className="cell-scroll">
                      {order.items.map((line) => (
                        <div key={line.id}>
                          {line.title} x {line.quantity}{' '}
                          <span className="muted">@ {money(line.unit_price)}</span>
                        </div>
                      ))}
                    </div>
                  </td>
                  <td data-label="Total">
                    {money(order.total_amount)}
                    {order.payment_adjustment_due && (
                      <span className="badge">payment adjustment due</span>
                    )}
                  </td>
                  <td data-label="Status" data-help="order_status">
                    <div className="status-cell">
                      <select
                        aria-label={`Status of order ${order.id}`}
                        value={order.status}
                        onChange={(e) => changeStatus(order, e.target.value)}
                      >
                        {/* Every status stays live: one the server would refuse
                          is answered with its reason when chosen (`refusal`). */}
                        {statusesFor(order).map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                      {order.paid_with && (
                        <div className="muted paid-with">
                          paid with {order.paid_with}
                        </div>
                      )}
                      {order.attention && (
                        <span className="badge">Needs attention</span>
                      )}
                    </div>
                  </td>
                  <td>
                    <div className="row-actions">
                      {['pending', 'paid'].includes(order.status) && (
                        <button className="link" onClick={() => setEditing(order)}>
                          Edit
                        </button>
                      )}
                      {(order.payments?.length > 0 || order.attention) && (
                        <button className="link" onClick={() => setPaymentOf(order.id)}>
                          Payment
                        </button>
                      )}
                      <button className="link" onClick={() => setHistoryOf(order)}>
                        History
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </HelpScope>

      {editing && (
        <ModalDialog label="Order" onClose={() => setEditing(null)}>
          <OrderEditor
            order={editing === 'new' ? null : editing}
            onClose={() => setEditing(null)}
            onSaved={() => {
              setEditing(null)
              reload()
            }}
          />
        </ModalDialog>
      )}
      {paymentOf !== null && (
        <ModalDialog label="Order payment" onClose={() => setPaymentOf(null)}>
          {payingFor ? (
            <OrderPayments
              order={payingFor}
              onClose={() => setPaymentOf(null)}
              onSaved={replaceRow}
              onReload={reload}
            />
          ) : (
            <p className="muted">That order is not on this page.</p>
          )}
        </ModalDialog>
      )}
      {historyOf && (
        <ModalDialog label="Order history" onClose={() => setHistoryOf(null)}>
          <OrderHistory order={historyOf} onClose={() => setHistoryOf(null)} />
        </ModalDialog>
      )}
    </section>
  )
}
