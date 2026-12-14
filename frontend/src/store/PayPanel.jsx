// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../shared/api'
import { loadPayPal } from './paypal'

const COULD_NOT_COMPLETE = 'PayPal could not complete the payment. Try again.'
//: The server's 409 for a payment PayPal took after the order was canceled.
const LATE_CAPTURE = 'This order was canceled; the owner will refund your payment.'
const COULD_NOT_SHOW =
  'PayPal could not show its payment options. Reload and try again.'
//: Said when a capture's outcome is not known: PayPal may have taken the money.
const UNCONFIRMED =
  'We could not confirm your payment. You may have been charged -- check your Orders before paying again.'

/**
 * PayPal's buttons (PayPal, and Venmo where offered) and its card fields, for
 * paying the cart.
 *
 * Choosing a way to pay places the order (`startCheckout`), and approving it
 * takes the money (`captureCheckout`); `onPaid` is then given the order.
 *
 * - A method PayPal refuses (INSTRUMENT_DECLINED) leaves the payment open:
 *   the buyer chooses another.
 * - A payment declined outright (PAYMENT_DENIED), or one the shop says is
 *   closed or canceled, is over: the order is abandoned if need be and the
 *   controls are drawn afresh, so the next try is a new checkout.
 * - A capture whose outcome is not known (the network failed, PayPal erred)
 *   may have taken the money. The order is kept, no new checkout can start,
 *   and Retry asks to capture the same order again, which the server answers
 *   from what it already holds.
 * - Closing PayPal's window, or an error in it, abandons the open order so
 *   its stock goes back.
 *
 * One order is open at a time: choosing again with the same method and card
 * choice reuses it; a different one abandons it first. Saving the method is
 * offered for a card only; PayPal and Venmo are saved from the Account page.
 * `onStale` is called when the server refused the figures shown, so the page
 * quotes again.
 *
 * `start({method, saveMethod})`, when given, opens the PayPal order in place
 * of placing the cart (`items`, `expectedTotal`): an order placed already,
 * such as an accepted offer's, is paid through `api.payOrder` this way, and
 * captured and abandoned as a cart's is.
 */
export default function PayPanel({
  clientId,
  items,
  expectedTotal,
  onPaid,
  onStale,
  start,
}) {
  const [error, setError] = useState('')
  const [saveCard, setSaveCard] = useState(false)
  const [cardOffered, setCardOffered] = useState(false)
  const [cardReady, setCardReady] = useState(false)
  const [paying, setPaying] = useState(false)
  // Whether a PayPal or Venmo window is open on an order.
  const [buttonFlow, setButtonFlow] = useState(false)
  // The order whose capture could not be confirmed, until it is settled.
  const [unconfirmed, setUnconfirmed] = useState(null)
  // Whether PayPal took the money for an order already canceled.
  const [late, setLate] = useState(false)
  // Bumped to draw PayPal's controls afresh after a closed payment.
  const [round, setRound] = useState(0)
  const paypalSlot = useRef(null)
  const venmoSlot = useRef(null)
  const nameSlot = useRef(null)
  const numberSlot = useRef(null)
  const expirySlot = useRef(null)
  const cvvSlot = useRef(null)
  const cardFields = useRef(null)
  // The open order: {id, paypalOrderId, signature}, or null.
  const open = useRef(null)
  // Our order id by PayPal order id, so an approval captures its own order.
  const orders = useRef(new Map())
  const unconfirmedRef = useRef(null)
  // What PayPal's callbacks read: they are made once per drawing, and must
  // see the cart and the checkbox as they are when the buyer clicks.
  const latest = useRef({ items, expectedTotal, onPaid, onStale, saveCard, start })
  useEffect(() => {
    latest.current = { items, expectedTotal, onPaid, onStale, saveCard, start }
  })
  // The capture and abandon steps belong to the drawing's effect; Retry,
  // in a handler, calls the capture of the drawing that is current.
  const steps = useRef(null)

  useEffect(() => {
    let canceled = false
    const drawn = []

    /** Give up the open order, if any; a failure is left to the sweeper. */
    async function abandon() {
      const order = open.current
      // Never while a capture is unconfirmed: the money may have been taken.
      if (order === null || unconfirmedRef.current !== null) return
      open.current = null
      setButtonFlow(false)
      try {
        await api.abandonCheckout(order.id)
      } catch {
        /* the order is canceled later by the shop's own sweep */
      }
    }

    /** PayPal's order id for paying with `method`, placing the order if need be. */
    async function create(method) {
      if (unconfirmedRef.current !== null) throw new Error(UNCONFIRMED)
      setError('')
      const current = latest.current
      const save = method === 'card' && current.saveCard
      const signature = `${method}:${save}`
      if (open.current !== null) {
        if (open.current.signature === signature) return open.current.paypalOrderId
        await abandon()
      }
      try {
        const choice = { method, saveMethod: save }
        const out = current.start
          ? await current.start(choice)
          : await api.startCheckout(current.items, current.expectedTotal, choice)
        open.current = {
          id: out.order_id,
          paypalOrderId: out.paypal_order_id,
          signature,
        }
        orders.current.set(out.paypal_order_id, out.order_id)
        setButtonFlow(method !== 'card')
        return out.paypal_order_id
      } catch (err) {
        setError(err.message)
        if (err.status === 409) current.onStale()
        throw err
      }
    }

    /** The order is over, however it ended: draw the controls afresh. */
    function finish() {
      open.current = null
      orders.current.clear()
      unconfirmedRef.current = null
      setUnconfirmed(null)
      setButtonFlow(false)
      if (!canceled) setRound((n) => n + 1)
    }

    /** Take the money for order `id`, or say why not. */
    async function capture(id, actions) {
      setError('')
      try {
        latest.current.onPaid(await api.captureCheckout(id))
        return
      } catch (err) {
        const issue = err.status === 422 ? err.body?.issue : undefined
        if (issue === 'INSTRUMENT_DECLINED' && actions?.restart) {
          // Still open: PayPal lets the buyer choose another method.
          unconfirmedRef.current = null
          setUnconfirmed(null)
          setError(err.message)
          await actions.restart()
        } else if (issue === 'INSTRUMENT_DECLINED' || issue === 'PAYMENT_DENIED') {
          unconfirmedRef.current = null
          setUnconfirmed(null)
          await abandon()
          setError(err.message)
          finish()
        } else if (err.status === 409 && err.message === LATE_CAPTURE) {
          // PayPal DID take the money: the buyer stays on the message with no
          // way to pay again (no controls, no new checkout, nothing abandoned).
          unconfirmedRef.current = id
          setError(err.message)
          setLate(true)
        } else if (err.status >= 400 && err.status < 500) {
          // Closed or canceled: the server is certain nothing was charged.
          setError(err.message)
          finish()
        } else {
          // Not known whether PayPal took the money: keep the order.
          unconfirmedRef.current = id
          setUnconfirmed(id)
          setError(UNCONFIRMED)
        }
      } finally {
        if (!canceled) setPaying(false)
      }
    }

    steps.current = { capture }

    /** The buyer approved PayPal order `paypalOrderId`. */
    function approve(paypalOrderId, actions) {
      const id = orders.current.get(paypalOrderId) ?? open.current?.id
      return capture(id, actions)
    }

    /** PayPal reported a failure of its own. */
    async function failed(err) {
      if (unconfirmedRef.current !== null) return
      setError((shown) => shown || err?.message || COULD_NOT_COMPLETE)
      setPaying(false)
      await abandon()
    }

    /** Draw `control` into `slot`; a refusal is shown, not lost. */
    function draw(control, slot) {
      drawn.push(control)
      return Promise.resolve(control.render(slot.current))
    }

    const shown = () => {
      if (!canceled) setError(COULD_NOT_SHOW)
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
            onApprove: (data, actions) => approve(data?.orderID, actions),
            onCancel: () => abandon(),
            onError: (err) => failed(err),
          })
          if (buttons.isEligible && !buttons.isEligible()) continue
          draw(buttons, slot).catch(shown)
        }
        const fields = paypal.CardFields({
          createOrder: () => create('card'),
          onApprove: (data) => approve(data?.orderID, null),
          onError: (err) => failed(err),
        })
        if (fields.isEligible && !fields.isEligible()) return
        drawn.push(fields)
        cardFields.current = fields
        setCardOffered(true)
        Promise.all([
          fields.NameField().render(nameSlot.current),
          fields.NumberField().render(numberSlot.current),
          fields.ExpiryField().render(expirySlot.current),
          fields.CVVField().render(cvvSlot.current),
        ]).then(() => {
          if (!canceled) setCardReady(true)
        }, shown)
      },
      (err) => {
        if (!canceled) setError(err.message)
      },
    )

    return () => {
      canceled = true
      steps.current = null
      cardFields.current = null
      setCardReady(false)
      setCardOffered(false)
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

  function retry() {
    setPaying(true)
    steps.current.capture(unconfirmed, null)
  }

  return (
    <div className="pay-panel">
      <h2>Pay</h2>
      {unconfirmed !== null && (
        <p>
          <button type="button" onClick={retry} disabled={paying}>
            {paying ? 'Retrying...' : 'Retry'}
          </button>
        </p>
      )}
      <div hidden={unconfirmed !== null || late}>
        <div ref={paypalSlot} />
        <div ref={venmoSlot} />
        <fieldset className="card-fields" hidden={!cardOffered}>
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
          <button
            type="button"
            onClick={payByCard}
            disabled={!cardReady || paying || buttonFlow}
          >
            {paying ? 'Paying...' : 'Pay by card'}
          </button>
        </fieldset>
      </div>
      {error && <p className="error">{error}</p>}
      {late && (
        <p>
          <Link to="/orders">See your orders</Link>
        </p>
      )}
    </div>
  )
}
