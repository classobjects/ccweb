// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { isMoney, toCents } from '../../../shared/cents'
import { dateTime, money } from '../../../shared/format'
import { api } from '../../api'
import HelpScope from '../../HelpScope'

/** Whole cents as the decimal text the server reads: 2550 is `25.50`. */
const fromCents = (cents) =>
  `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`

/**
 * The payment a refund goes against: the newest captured one, as the server
 * picks it, whether or not money is left on it.
 */
function refundablePayment(order) {
  return [...(order.payments ?? [])].reverse().find((p) => p.status === 'captured')
}

/**
 * What the buyer paid with: PayPal's own name for it, else the kind. A
 * capture PayPal still holds names neither yet.
 */
const paidWith = (payment) => payment.display_hint ?? payment.method ?? 'PayPal'

/**
 * An order's payments for the owner: what was paid and with what, the refunds
 * made and the disputes opened against it, a Refund, and the note saying why
 * the order needs attention, with Mark handled.
 *
 * The amount to refund starts as all that is left. The question names the
 * amount and says it goes back through PayPal; a refund PayPal may have made
 * without saying so is shown as the server words it, the order is read again,
 * and nothing is sent a second time unless the owner presses Refund again.
 * The button is off while a request is out.
 */
export default function OrderPayments({ order, onClose, onSaved, onReload }) {
  const payment = refundablePayment(order)
  const left = payment?.refundable ?? '0.00'
  // What the owner typed; null shows all that is left, whatever that becomes.
  const [typed, setTyped] = useState(null)
  const amount = typed ?? left
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [note, setNote] = useState('')

  async function refund() {
    setNote('')
    if (!isMoney(amount)) {
      setError('Enter the amount to refund as an amount like 25.00.')
      return
    }
    const cents = toCents(amount)
    if (cents <= 0 || cents > toCents(left)) {
      setError(`A refund must be more than $0.00 and at most ${money(left)}.`)
      return
    }
    const text = fromCents(cents)
    if (
      !window.confirm(
        `Refund ${money(text)} to the buyer through PayPal? This cannot be undone here.`,
      )
    ) {
      return
    }
    setError('')
    setBusy('refund')
    try {
      const saved = await api.refundOrder(order.id, text, order.version)
      setNote(saved.refund_note ?? '')
      setTyped(null)
      onSaved(saved)
    } catch (err) {
      setError(err.message)
      // PayPal may or may not have made it: show where the order stands now.
      onReload()
    } finally {
      setBusy('')
    }
  }

  async function markHandled() {
    setError('')
    setBusy('clear')
    try {
      onSaved(await api.clearOrderAttention(order.id, order.version))
    } catch (err) {
      setError(err.message)
      onReload()
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="edit-form">
      <div className="row">
        <h2>Payment for order #{order.id}</h2>
        <button className="link" onClick={onClose}>
          Close
        </button>
      </div>

      {order.attention && (
        <div className="notice" role="alert">
          <strong>Needs attention:</strong> {order.attention}{' '}
          <button disabled={Boolean(busy)} onClick={markHandled}>
            Mark handled
          </button>
        </div>
      )}

      {(order.payments ?? []).length === 0 && <p className="muted">No payment.</p>}
      {(order.payments ?? []).map((p, i) => (
        <section key={i} className="payment-detail">
          <dl className="order-figures">
            <dt>Paid with</dt>
            <dd>{paidWith(p)}</dd>
            <dt>Amount</dt>
            <dd>{money(p.amount)}</dd>
            <dt>Status</dt>
            <dd>{p.pending ? 'Pending at PayPal' : p.status}</dd>
            {p.captured_at && (
              <>
                <dt>Captured</dt>
                <dd>{dateTime(p.captured_at)}</dd>
              </>
            )}
          </dl>
          {p.refunds.length > 0 && (
            <>
              <strong>Refunds</strong>
              <ul>
                {p.refunds.map((r, j) => (
                  <li key={j}>
                    refunded {money(r.amount)} {dateTime(r.refunded_at)}{' '}
                    <span className="muted">
                      ({r.source === 'paypal' ? 'on PayPal' : 'in this console'})
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {p.disputes.length > 0 && (
            <>
              <strong>Disputes</strong>
              <ul>
                {p.disputes.map((d, j) => (
                  <li key={j}>
                    {d.reason ?? 'no reason given'}: {d.status}, opened{' '}
                    {dateTime(d.opened_at)}
                    {d.resolved_at && `, resolved ${dateTime(d.resolved_at)}`}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      ))}

      {payment && isMoney(left) && toCents(left) > 0 && (
        <HelpScope>
          <p>{money(left)} can still be refunded.</p>
          <div className="row">
            <label data-help="order_refund_amount">
              Refund amount
              <input value={amount} onChange={(e) => setTyped(e.target.value)} />
            </label>
            <button disabled={Boolean(busy)} onClick={refund}>
              {busy === 'refund' ? 'Refunding...' : 'Refund'}
            </button>
          </div>
        </HelpScope>
      )}
      {note && <p className="notice">{note}</p>}
      {error && <p className="error">{error}</p>}
    </div>
  )
}
