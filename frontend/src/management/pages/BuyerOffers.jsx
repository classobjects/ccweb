// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'

import { isMoney, toCents } from '../../shared/cents'
import { dateMinute, money } from '../../shared/format'
import { idFrom } from '../../shared/ids'
import { sideFor } from '../../shared/kinds'
import { useRequest } from '../../shared/useRequest'
import { api } from '../api'
import HelpScope from '../HelpScope'
import Pager from '../Pager'

/**
 * The Offers page: buyers' offers on store listings, and the owner's answers.
 *
 * Each row is one negotiation: the item, the buyer, every amount put forward
 * oldest first with the total it would charge, and how it stands. An offer
 * waiting on the owner can be accepted -- the button says the total that
 * will be charged -- declined, or countered. What an answer returns replaces
 * its row at once; a refusal is shown in the row in the server's words.
 *
 * `?listing_id=` narrows the list to one listing (the item editor's Offers
 * panel links here so), and `?offer_id=` to one offer (a message about an
 * offer links here so), open or ended.
 */

//: Offers asked for at a time; the server says how many there are in all.
const PAGE_SIZE = 100

//: What each status is called.
const STATUS = {
  open: 'Open',
  accepted: 'Accepted',
  declined: 'Declined',
  expired: 'Expired',
  withdrawn: 'Withdrawn',
}

//: The filter's choices: the value in the address, and what it is called.
const SHOWN = [
  ['open', 'Open: waiting on an answer'],
  ['ended', 'Ended'],
  ['all', 'All'],
]

const HOUR_MS = 3600 * 1000

/** Whole hours until `expiresAt`, rounded up, and never below one. */
function hoursLeft(expiresAt) {
  return Math.max(1, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / HOUR_MS))
}

/** One step: who put which amount forward, what it would charge, and when. */
function Step({ step }) {
  return (
    <li>
      {step.from_owner ? 'You countered' : 'Buyer offered'} {money(step.amount)}
      <span className="muted">
        {' '}
        (total {money(step.total)}) {dateMinute(step.created_at)}
      </span>
    </li>
  )
}

/** How the offer stands, in words, with its order once accepted. */
function Standing({ offer }) {
  const open = offer.status === 'open'
  return (
    <div className="cell-stack" data-testid="offer-status">
      <strong>{STATUS[offer.status]}</strong>
      {open && offer.waiting_on === 'owner' && (
        <div>
          Waiting on you
          {offer.expires_at && `, ${hoursLeft(offer.expires_at)} h left`}
        </div>
      )}
      {open && offer.waiting_on === 'buyer' && (
        <div className="muted">
          Waiting on the buyer
          {offer.expires_at && `, ${hoursLeft(offer.expires_at)} h left`}
        </div>
      )}
      {offer.ended_reason && <div className="muted">{offer.ended_reason}</div>}
      {offer.status === 'accepted' && offer.sales_order_id && (
        <div>
          <Link to="/sales">Order #{offer.sales_order_id}</Link>
        </div>
      )}
    </div>
  )
}

/**
 * The owner's answers to the buyer's step: accept it for the total the step
 * carries, decline it, or counter -- above the buyer's last amount and
 * below the owner's own last counter, as the server also insists.
 */
function Answer({ offer, busy, act }) {
  const [countering, setCountering] = useState(false)
  const [amount, setAmount] = useState('')
  const [problem, setProblem] = useState('')
  const last = offer.steps[offer.steps.length - 1]
  const mine = offer.steps.filter((s) => s.from_owner).at(-1)

  function counter() {
    const typed = amount.trim()
    if (!isMoney(typed) || toCents(typed) === 0) {
      setProblem('Type your counter as an amount, like 90.00.')
      return
    }
    if (toCents(typed) <= toCents(String(last.amount))) {
      setProblem(
        `A counter must be above the buyer's offer of ${money(last.amount)}, or accept it.`,
      )
      return
    }
    if (mine && toCents(typed) >= toCents(String(mine.amount))) {
      setProblem(`A counter must be below your last counter of ${money(mine.amount)}.`)
      return
    }
    setProblem('')
    act(() => api.counterBuyerOffer(offer.id, typed))
  }

  return (
    <>
      <p className="buyer-offer-note">
        Accepting places the order and charges the buyer&apos;s default payment method{' '}
        {money(last.total)}, with shipping and sales tax.
      </p>
      <div className="row-actions">
        <button
          type="button"
          disabled={busy}
          onClick={() => act(() => api.acceptBuyerOffer(offer.id))}
        >
          Accept for {money(last.total)}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => act(() => api.declineBuyerOffer(offer.id))}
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
        <div className="offer-counter">
          {problem && <p className="error">{problem}</p>}
          <label data-help="buyer_offer_counter">
            Your counter
            <input
              inputMode="decimal"
              value={amount}
              placeholder="amount, like 90.00"
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <div className="row-actions">
            <button type="button" disabled={busy} onClick={counter}>
              Send counter
            </button>
            <button type="button" className="link" onClick={() => setCountering(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </>
  )
}

/** One negotiation as a row of the table, with what may be done about it. */
function OfferRow({ offer, onChanged }) {
  const navigate = useNavigate()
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

  /** Open the buyer's conversation, made if there was none, about this offer. */
  async function message() {
    setError('')
    try {
      const { id } = await api.openCustomerConversation(offer.customer.id)
      navigate(`/messages/${id}?offer=${offer.id}`)
    } catch (err) {
      setError(err.message)
    }
  }

  const waitingOnMe = offer.status === 'open' && offer.waiting_on === 'owner'
  const side = sideFor(offer.item_kind) === 'currency' ? 'currency' : 'coins'

  return (
    <tr>
      <td data-label="Item">
        <div className="cell-stack">
          {offer.item_code ? (
            <Link className="mono" to={`/inventory/${side}?item=${offer.item_code}`}>
              {offer.item_code}
            </Link>
          ) : (
            <span className="muted">Listing #{offer.listing_id}</span>
          )}
          <div>{offer.listing_title}</div>
        </div>
      </td>
      <td data-label="Buyer">
        <div className="cell-stack">
          <Link to="/people?tab=customers">{offer.customer.name}</Link>
        </div>
      </td>
      <td data-label="Offers">
        <div className="cell-stack">
          <ol className="buyer-offer-steps">
            {offer.steps.map((step, index) => (
              <Step key={index} step={step} />
            ))}
          </ol>
        </div>
      </td>
      <td data-label="Status">
        <Standing offer={offer} />
      </td>
      <td data-label="Answer">
        <div className="cell-stack">
          {error && <p className="error">{error}</p>}
          {waitingOnMe && <Answer offer={offer} busy={busy} act={act} />}
          <button type="button" className="link" onClick={message}>
            Message the buyer
          </button>
        </div>
      </td>
    </tr>
  )
}

/** The Offers page at `/buyer-offers`. */
export default function BuyerOffers() {
  const [params, setParams] = useSearchParams()
  const shown = SHOWN.some(([value]) => value === params.get('status'))
    ? params.get('status')
    : null
  const listingId = idFrom(params.get('listing_id'))
  const offerId = idFrom(params.get('offer_id'))
  // One offer is asked for whatever its state; otherwise open ones by default.
  const status = shown ?? (offerId !== null ? 'all' : 'open')
  // The page shown, kept with the narrowing it was chosen under: any other
  // narrowing -- a filter, a listing, one offer -- starts from the first,
  // and so does a narrowing come back to.
  const narrowing = JSON.stringify({ status, listingId, offerId })
  const [paged, setPaged] = useState({ narrowing, offset: 0 })
  if (paged.narrowing !== narrowing) setPaged({ narrowing, offset: 0 })
  const offset = paged.narrowing === narrowing ? paged.offset : 0
  const setOffset = (next) => setPaged({ narrowing, offset: next })

  const key = JSON.stringify({ status, listingId, offerId, offset })
  // What an answer returned, by offer id, kept with the list it was
  // answered on and dropped as soon as the key changes: the list read again
  // -- even under a key seen before -- is the server's word, and an earlier
  // answer must not stand over it.
  const [changed, setChanged] = useState({ key, offers: {} })
  if (changed.key !== key) setChanged({ key, offers: {} })
  const answered = changed.key === key ? changed.offers : {}
  const { data, error, busy } = useRequest(key, () =>
    api.listBuyerOffers({
      status: status === 'all' ? undefined : status,
      listing_id: listingId ?? undefined,
      offer_id: offerId ?? undefined,
      limit: PAGE_SIZE,
      offset,
    }),
  )
  // Only the rows read for this key: while another is out, nothing, rather
  // than the last list without the answers given on it.
  const rows = busy
    ? []
    : (data?.rows ?? []).map((offer) => answered[offer.id] ?? offer)

  function choose(event) {
    const next = new URLSearchParams(params)
    next.set('status', event.target.value)
    setParams(next)
  }

  let narrowed = null
  if (offerId !== null) narrowed = `Showing offer #${offerId} only.`
  else if (listingId !== null) narrowed = `Showing the offers on listing #${listingId}.`

  const none =
    status === 'open'
      ? 'No open offers. A buyer makes one from Make an offer on a store listing that accepts offers.'
      : 'No offers here.'

  return (
    <section>
      <h1>Offers</h1>
      <p className="muted">
        Buyers&apos; offers on store listings that accept them. An offer waiting on you
        runs out 48 hours after the buyer&apos;s last step.
      </p>
      {narrowed && (
        <p className="notice">
          {narrowed} <Link to="/buyer-offers">Show every offer</Link>
        </p>
      )}
      <HelpScope>
        <div className="filter-grid buyer-offer-filters">
          <label data-help="buyer_offer_status_filter">
            Show
            <select value={status} onChange={choose}>
              {SHOWN.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        {busy && <p className="muted">Loading...</p>}
        {!busy && data && rows.length === 0 && !error && (
          <p className="muted">{none}</p>
        )}
        {rows.length > 0 && (
          <>
            <div className="row">
              <Pager
                offset={offset}
                shown={rows.length}
                total={data.total}
                pageSize={PAGE_SIZE}
                onOffset={setOffset}
                earlier="Previous"
                later="Next"
              />
            </div>
            {/* On a phone each row stacks into a card, a line per labeled cell. */}
            <table className="table stacks buyer-offers">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Buyer</th>
                  <th>Offers</th>
                  <th>Status</th>
                  <th>Answer</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((offer) => (
                  <OfferRow
                    key={offer.id}
                    offer={offer}
                    onChanged={(next) =>
                      setChanged((now) => ({
                        key,
                        offers: {
                          ...(now.key === key ? now.offers : {}),
                          [next.id]: next,
                        },
                      }))
                    }
                  />
                ))}
              </tbody>
            </table>
          </>
        )}
      </HelpScope>
    </section>
  )
}
