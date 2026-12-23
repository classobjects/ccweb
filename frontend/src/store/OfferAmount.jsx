// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useId, useState } from 'react'

import { api } from '../shared/api'
import { fromCents, isMoney, toCents } from '../shared/cents'
import { money } from '../shared/format'
import { useDebounced } from '../shared/useDebounced'
import { useRequest } from '../shared/useRequest'
import { shippingLines } from '../shared/shipping-lines'

//: How long the box must sit still before the amount is quoted.
const QUOTE_AFTER_MS = 300

//: Said when Send is pressed before the total for the amount typed is shown.
const NO_QUOTE_YET = 'Type an amount and wait for the total to appear.'

/** The typed text as a canonical amount ('70' is '70.00'), or null. */
function amountOf(text) {
  const trimmed = text.trim()
  if (!isMoney(trimmed)) return null
  const cents = toCents(trimmed)
  return cents > 0 ? fromCents(cents) : null
}

/** One figure of the quote, as a row. */
function Figure({ label, value }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td>{money(value)}</td>
    </tr>
  )
}

/**
 * An amount box, what an offer of that amount would come to, and the button
 * that sends it -- for a new offer and for a counter alike.
 *
 * Once the box holds an amount in dollars and cents and has sat still a
 * moment, the server quotes it for the buyer's shipping address: the item,
 * shipping, sales tax and the total charged if the offer is accepted. Send
 * sends only while the quote shown is the quote for the amount in the box,
 * and `onSend(amount, total)` is given exactly those two; pressed before
 * then, it says so and sends nothing. It is off only while sending. `check(cents)` may
 * refuse an amount before it is quoted, with the sentence it returns.
 * `note` is shown above the button. A refusal is shown as the server words
 * it, and a 409 -- the total moved, say -- quotes again.
 */
export default function OfferAmount({
  listingId,
  label,
  sendLabel,
  note,
  check,
  onSend,
}) {
  const id = useId()
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const settledText = useDebounced(text, QUOTE_AFTER_MS)

  const amount = amountOf(text)
  const settled = amountOf(settledText)
  const problem = amount && check ? check(toCents(amount)) : ''
  const quote = useRequest(
    settled && !problem && settled === amount ? `${listingId}:${settled}` : null,
    () => api.quoteOffer(listingId, settled),
  )
  const quoted = !quote.busy && !quote.error ? quote.data : undefined
  const typedBadly = text.trim() !== '' && amount === null

  async function send(event) {
    event.preventDefault()
    if (!quoted) {
      setError(NO_QUOTE_YET)
      return
    }
    setSending(true)
    setError('')
    try {
      await onSend(settled, quoted.total)
    } catch (err) {
      setError(err.message)
      if (err.status === 409) quote.reload()
    } finally {
      setSending(false)
    }
  }

  return (
    <form className="offer-amount" onSubmit={send}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        placeholder="Dollars and cents"
        value={text}
        onChange={(event) => {
          setText(event.target.value)
          setError('')
        }}
      />
      {typedBadly && (
        <p className="error small">Type an amount in dollars and cents.</p>
      )}
      {problem && <p className="error small">{problem}</p>}
      {quote.error && <p className="error small">{quote.error}</p>}
      {quoted && (
        <table className="offer-figures">
          <tbody>
            <Figure label="Item" value={quoted.subtotal} />
            {shippingLines(quoted.shipping, quoted.insurance).map(([label, value]) => (
              <Figure key={label} label={label} value={value} />
            ))}
            <Figure label="Sales tax" value={quoted.tax} />
            <Figure label="Total if accepted" value={quoted.total} />
          </tbody>
        </table>
      )}
      {note && <p className="small">{note}</p>}
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={sending}>
        {sending ? 'Sending...' : sendLabel}
      </button>
    </form>
  )
}
