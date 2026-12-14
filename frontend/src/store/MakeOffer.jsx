// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../shared/api'
import { useAuth } from '../shared/auth-context'
import { toCents } from '../shared/cents'
import { dateMinute } from '../shared/format'
import { useRequest } from '../shared/useRequest'
import { MISSING, methodLabel } from './account'
import OfferAmount from './OfferAmount'

//: The server's own sentence for an offer at or above the price (buyer_offers.py).
const NOT_BELOW_PRICE = 'Offer less than the price, or buy it now'
//: How long the buyer has to pay an accepted offer whose charge was refused
//: (buyer_offers.PAY_HOURS); the deadline itself comes as `pay_by`.
const PAY_HOURS = 48

/** What a signed-in buyer's offer box needs first: the account and methods. */
function useOfferReady() {
  const account = useRequest('account', () => api.getAccount())
  const methods = useRequest('methods', () => api.listPaymentMethods())
  return {
    busy: account.busy || methods.busy,
    error: account.error || methods.error,
    missing: account.data?.missing ?? [],
    method: (methods.data ?? []).find((m) => m.is_default) ?? null,
  }
}

/**
 * What the buyer is told once the offer is sent, by how it stands.
 *
 * An offer accepted at once has charged the default method: paid, refused
 * (the order waits for payment until `pay_by`), or not yet confirmed by
 * PayPal (`charge_pending`), each as the order itself says.
 */
function Sent({ offer }) {
  if (offer.status === 'accepted') {
    const order = <Link to="/orders">See your order</Link>
    if (offer.order_status === 'pending' && offer.pay_by) {
      return (
        <p className="notice">
          Your offer was accepted, but the charge did not go through, so payment is
          needed: pay it from your Orders within {PAY_HOURS} hours, by{' '}
          {dateMinute(offer.pay_by)}, or the order is canceled. {order}
        </p>
      )
    }
    if (offer.order_status === 'pending' && offer.charge_pending) {
      return (
        <p className="notice">
          Your offer was accepted. PayPal has not yet confirmed the charge for your
          order; we will email you when it does. {order}
        </p>
      )
    }
    return (
      <p className="notice">
        Your offer was accepted, and your order is placed. {order}
      </p>
    )
  }
  return (
    <p className="notice">
      Offer sent. We will email you when the seller answers.{' '}
      <Link to="/offers">See your offers</Link>
    </p>
  )
}

/**
 * The offer box once it is open: what is missing, or the amount to offer.
 *
 * An account that cannot buy yet, or one with no default saved payment
 * method, is told what to do with a link to Account, since accepting an offer
 * charges that method with no further step.
 */
function OfferBox({ coin }) {
  const ready = useOfferReady()
  const [sent, setSent] = useState(null)

  if (ready.busy) return <p className="muted">Loading...</p>
  if (ready.error) return <p className="error">{ready.error}</p>
  if (sent) return <Sent offer={sent} />

  const account = (
    <Link to="/account" className="small">
      Go to your account
    </Link>
  )
  if (ready.missing.length > 0) {
    return (
      <div className="offer-box">
        <p>To make an offer you still need to:</p>
        <ul>
          {ready.missing.map((code) => (
            <li key={code}>{MISSING[code] ?? code}</li>
          ))}
        </ul>
        {account}
      </div>
    )
  }
  if (!ready.method) {
    return (
      <div className="offer-box">
        <p>
          To make an offer, choose a default payment method. It is charged if your offer
          is accepted.
        </p>
        {account}
      </div>
    )
  }

  const price = toCents(String(coin.price))
  return (
    <div className="offer-box">
      <OfferAmount
        listingId={coin.id}
        label="Your offer, in dollars"
        sendLabel="Send offer"
        check={(cents) => (cents >= price ? NOT_BELOW_PRICE : '')}
        note={`Nothing is charged now. If your offer is accepted, your default payment method (${methodLabel(ready.method)}) is charged this total.`}
        onSend={async (amount, total) =>
          setSent(await api.makeOffer(coin.id, amount, total))
        }
      />
    </div>
  )
}

/**
 * Make an offer, on the page of a listing that takes offers.
 *
 * A signed-out visitor is sent to sign in and brought back to the item. A
 * buyer with an open offer on it is pointed to that offer instead. While the
 * shop takes no payments (no PayPal client), no offer can be made -- the
 * server refuses one -- so nothing is offered, and nothing is shown until the
 * shop has said; an open offer is still pointed to, since it can be answered.
 * The account is not asked for until the buyer opens the box.
 */
export default function MakeOffer({ coin }) {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const shop = useRequest('shop', () => api.getShop())
  const payments = Boolean(shop.data?.paypal_client_id)

  if (user && coin.open_offer_id) {
    return (
      <span>
        You have an open offer on this item. <Link to="/offers">See your offer</Link>
      </span>
    )
  }
  if (!payments) return null
  if (!user) {
    return (
      <Link to="/login" state={{ from: `/coins/${coin.id}` }}>
        Sign in to make an offer
      </Link>
    )
  }
  if (!open) {
    return (
      <button type="button" className="secondary" onClick={() => setOpen(true)}>
        Make an offer
      </button>
    )
  }
  return (
    <section className="make-offer" aria-label="Make an offer">
      <h2>Make an offer</h2>
      <OfferBox coin={coin} />
    </section>
  )
}
