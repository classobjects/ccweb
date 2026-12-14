// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../../shared/api'
import { toCents } from '../../shared/cents'
import { dateTime, money } from '../../shared/format'
import { useRequest } from '../../shared/useRequest'
import OfferAmount from '../OfferAmount'

//: What each status is called on the card.
const STATUS = {
  open: 'Open',
  accepted: 'Accepted',
  declined: 'Declined',
  expired: 'Expired',
  withdrawn: 'Withdrawn',
}

const HOUR_MS = 3600 * 1000

/** Whole hours until `expiresAt`, rounded up, and never below one. */
function hoursLeft(expiresAt) {
  return Math.max(1, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / HOUR_MS))
}

/** One step, as the buyer reads it: who put which amount forward, and when. */
function Step({ step }) {
  return (
    <li>
      <span>
        {step.from_owner ? 'Seller countered' : 'You offered'} {money(step.amount)}
      </span>{' '}
      <span className="muted small">{dateTime(step.created_at)}</span>
    </li>
  )
}

/**
 * The buyer's answers to the seller's counter: accept it for the total its
 * step carries, decline it, or counter with an amount of their own -- above
 * their last and below the seller's, as the server also insists.
 */
function Answer({ offer, act, onChanged }) {
  const [countering, setCountering] = useState(false)
  const last = offer.steps[offer.steps.length - 1]
  const mine = offer.steps.filter((s) => !s.from_owner).at(-1)
  const floor = mine ? toCents(String(mine.amount)) : 0
  const ceiling = toCents(String(last.amount))

  function check(cents) {
    if (cents <= floor) {
      return `A counter must be above your last offer of ${money(mine.amount)}`
    }
    if (cents >= ceiling) {
      return `A counter must be below the seller's counter of ${money(last.amount)}, or accept it`
    }
    return ''
  }

  return (
    <>
      <p className="small">
        Accepting places the order and charges your default payment method{' '}
        {money(last.total)}, with shipping and sales tax.
      </p>
      <div className="offer-actions">
        <button type="button" onClick={() => act(() => api.acceptMyOffer(offer.id))}>
          Accept for {money(last.total)}
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => act(() => api.declineMyOffer(offer.id))}
        >
          Decline
        </button>
        {!countering && (
          <button
            type="button"
            className="secondary"
            onClick={() => setCountering(true)}
          >
            Counter
          </button>
        )}
      </div>
      {countering && (
        <OfferAmount
          listingId={offer.listing_id}
          label="Your counter, in dollars"
          sendLabel="Send counter"
          check={check}
          note="Nothing is charged now. If the seller accepts, your default payment method is charged this total."
          onSend={async (amount, total) =>
            onChanged(await api.counterMyOffer(offer.id, amount, total))
          }
        />
      )}
    </>
  )
}

/**
 * One negotiation as a card: the item, its steps oldest first, how it
 * stands, and what the buyer may do now.
 */
function OfferCard({ offer, onChanged }) {
  const titleId = useId()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  /** Make one of the calls that answer the offer, and show what it answers. */
  async function act(call) {
    setBusy(true)
    setError('')
    try {
      onChanged(await call())
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const open = offer.status === 'open'
  return (
    <article className="offer-card" aria-labelledby={titleId}>
      <div className="offer-photo">
        {offer.item_photo_url ? (
          <img src={offer.item_photo_url} alt={offer.listing_title} loading="lazy" />
        ) : (
          <span className="card-thumb-empty" />
        )}
      </div>
      <div className="offer-body">
        <header className="offer-head">
          <h2 id={titleId}>
            <Link to={`/coins/${offer.listing_id}`}>{offer.listing_title}</Link>
          </h2>
          <span className={`status status-${offer.status}`}>
            {STATUS[offer.status]}
          </span>
        </header>
        <ol className="offer-steps">
          {offer.steps.map((step) => (
            <Step key={step.created_at + step.amount} step={step} />
          ))}
        </ol>
        {offer.ended_reason && <p className="muted small">{offer.ended_reason}</p>}
        {open && offer.waiting_on === 'buyer' && offer.expires_at && (
          <p className="offer-due">Answer within {hoursLeft(offer.expires_at)} h</p>
        )}
        {open && offer.waiting_on === 'owner' && (
          <p className="muted small">
            Waiting for the seller
            {offer.expires_at && `, who has ${hoursLeft(offer.expires_at)} h to answer`}
            .
          </p>
        )}
        {offer.status === 'accepted' && offer.sales_order_id && (
          <p>
            <Link to="/orders">Order #{offer.sales_order_id}</Link>{' '}
            <span className="muted small">
              is in your orders; pay there if it asks.
            </span>
          </p>
        )}
        {error && <p className="error">{error}</p>}
        <fieldset className="offer-answer" disabled={busy}>
          {open && offer.waiting_on === 'buyer' && (
            <Answer offer={offer} act={act} onChanged={onChanged} />
          )}
          {open && offer.waiting_on === 'owner' && (
            <div className="offer-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => act(() => api.withdrawMyOffer(offer.id))}
              >
                Withdraw
              </button>
            </div>
          )}
        </fieldset>
        <p className="small">
          <Link to={`/messages?offer=${offer.id}`}>Message the seller</Link>
        </p>
      </div>
    </article>
  )
}

/**
 * The buyer's offers: open ones first, then the newest, each as a card.
 *
 * What an answer returns replaces its card at once, so the buyer sees the
 * offer as it now stands without the list being read again.
 */
export default function Offers() {
  const { data, error, busy } = useRequest('my-offers', () => api.listMyOffers())
  const [changed, setChanged] = useState({})
  const offers = (data ?? []).map((offer) => changed[offer.id] ?? offer)

  if (busy) return <p className="muted">Loading...</p>

  return (
    <section className="offers">
      <h1>Your offers</h1>
      {error && <p className="error">{error}</p>}
      {!error && offers.length === 0 && (
        <p className="muted">
          No offers yet. An item that takes offers has <strong>Make an offer</strong> on
          its page.
        </p>
      )}
      {offers.map((offer) => (
        <OfferCard
          key={offer.id}
          offer={offer}
          onChanged={(next) => setChanged((all) => ({ ...all, [next.id]: next }))}
        />
      ))}
    </section>
  )
}
