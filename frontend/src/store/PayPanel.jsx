// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'

import { api } from '../shared/api'
import { loadPayPal } from './paypal'

const COULD_NOT_COMPLETE = 'PayPal could not complete the payment. Try again.'

/**
 * PayPal's buttons (PayPal, and Venmo where offered) and its card fields, for
 * paying the cart.
 *
 * Choosing a way to pay places the order (`startCheckout`), and approving it
 * takes the money (`captureCheckout`); `onPaid` is then given the order. A
 * method PayPal refuses (INSTRUMENT_DECLINED) leaves the payment open: the
 * buyer chooses another. A payment declined outright (PAYMENT_DENIED) is
 * closed: the order is abandoned and the buttons are drawn afresh, so the
 * next try is a new checkout. Closing PayPal's window, or an error in it,
 * abandons the order so its stock goes back.
 *
 * Saving the method is offered for a card only; PayPal and Venmo are saved
 * from the Account page. `onStale` is called when the server refused the
 * figures shown, so the page quotes again.
 */
export default function PayPanel({ clientId, items, expectedTotal, onPaid, onStale }) {
  const [error, setError] = useState('')
  const [saveCard, setSaveCard] = useState(false)
  const [cardReady, setCardReady] = useState(false)
  const [paying, setPaying] = useState(false)
  // Bumped to draw PayPal's controls afresh after a closed payment.
  const [round, setRound] = useState(0)
  const paypalSlot = useRef(null)
  const venmoSlot = useRef(null)
  const nameSlot = useRef(null)
  const numberSlot = useRef(null)
  const expirySlot = useRef(null)
  const cvvSlot = useRef(null)
  const cardFields = useRef(null)
  // The order the buyer is paying for now, once it has been placed.
  const orderId = useRef(null)
  // What PayPal's callbacks read: they are made once per drawing, and must
  // see the cart and the checkbox as they are when the buyer clicks.
  const latest = useRef({ items, expectedTotal, onPaid, onStale, saveCard })
  useEffect(() => {
    latest.current = { items, expectedTotal, onPaid, onStale, saveCard }
  })

  useEffect(() => {
    let canceled = false
    const drawn = []

    /** Give up the open order, if any; a failure is left to the sweeper. */
    async function abandon() {
      const id = orderId.current
      orderId.current = null
      if (id === null) return
      try {
        await api.abandonCheckout(id)
      } catch {
        /* the order is canceled later by the shop's own sweep */
      }
    }

    /** Place the order for `method`; PayPal's order id. */
    async function create(method) {
      setError('')
      const current = latest.current
      try {
        const out = await api.startCheckout(current.items, current.expectedTotal, {
          method,
          saveMethod: method === 'card' && current.saveCard,
        })
        orderId.current = out.order_id
        return out.paypal_order_id
      } catch (err) {
        setError(err.message)
        if (err.status === 409) current.onStale()
        throw err
      }
    }

    /** The buyer approved: take the money, or say why not. */
    async function approve(actions) {
      const id = orderId.current
      try {
        latest.current.onPaid(await api.captureCheckout(id))
      } catch (err) {
        setError(err.message)
        const issue = err.status === 422 ? err.body?.issue : undefined
        if (issue === 'INSTRUMENT_DECLINED' && actions?.restart) {
          await actions.restart()
        } else if (issue === 'INSTRUMENT_DECLINED' || issue === 'PAYMENT_DENIED') {
          await abandon()
          if (!canceled) setRound((n) => n + 1)
        }
      } finally {
        if (!canceled) setPaying(false)
      }
    }

    /** PayPal reported a failure of its own. */
    async function failed(err) {
      setError((shown) => shown || err?.message || COULD_NOT_COMPLETE)
      setPaying(false)
      await abandon()
    }

    loadPayPal({ clientId, purpose: 'checkout' }).then(
      (paypal) => {
        if (canceled) return
        for (const [fundingSource, slot] of [
          ['paypal', paypalSlot],
          ['venmo', venmoSlot],
        ]) {
          const buttons = paypal.Buttons({
            fundingSource,
            createOrder: () => create(fundingSource),
            onApprove: (_data, actions) => approve(actions),
            onCancel: () => abandon(),
            onError: (err) => failed(err),
          })
          if (buttons.isEligible && !buttons.isEligible()) continue
          drawn.push(buttons)
          buttons.render(slot.current)
        }
        const fields = paypal.CardFields({
          createOrder: () => create('card'),
          onApprove: () => approve(null),
          onError: (err) => failed(err),
        })
        if (fields.isEligible && !fields.isEligible()) return
        drawn.push(fields)
        cardFields.current = fields
        Promise.all([
          fields.NameField().render(nameSlot.current),
          fields.NumberField().render(numberSlot.current),
          fields.ExpiryField().render(expirySlot.current),
          fields.CVVField().render(cvvSlot.current),
        ]).then(() => {
          if (!canceled) setCardReady(true)
        })
      },
      (err) => {
        if (!canceled) setError(err.message)
      },
    )

    return () => {
      canceled = true
      cardFields.current = null
      setCardReady(false)
      for (const control of drawn) control.close?.()
      for (const slot of [
        paypalSlot,
        venmoSlot,
        nameSlot,
        numberSlot,
        expirySlot,
        cvvSlot,
      ]) {
        if (slot.current) slot.current.replaceChildren()
      }
    }
  }, [clientId, round])

  function payByCard() {
    setPaying(true)
    setError('')
    cardFields.current.submit().catch((err) => {
      setError((shown) => shown || err?.message || COULD_NOT_COMPLETE)
      setPaying(false)
    })
  }

  return (
    <div className="pay-panel">
      <h2>Pay</h2>
      <div ref={paypalSlot} />
      <div ref={venmoSlot} />
      <fieldset className="card-fields">
        <legend>Or pay by card</legend>
        <div ref={nameSlot} />
        <div ref={numberSlot} />
        <div ref={expirySlot} />
        <div ref={cvvSlot} />
        <label className="checkbox">
          <input
            type="checkbox"
            checked={saveCard}
            onChange={(event) => setSaveCard(event.target.checked)}
          />
          Save this card for next time
        </label>
        <button type="button" onClick={payByCard} disabled={!cardReady || paying}>
          {paying ? 'Paying...' : 'Pay by card'}
        </button>
      </fieldset>
      {error && <p className="error">{error}</p>}
    </div>
  )
}
