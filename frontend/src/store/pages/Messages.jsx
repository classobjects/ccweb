// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { api } from '../../shared/api'
import MessageBubble from '../../shared/MessageBubble'
import { MAX_MESSAGE_LENGTH, messageLength, useThread } from '../../shared/useThread'

//: The server's own sentence for a blocked buyer (messaging.py), so page and server agree.
const BLOCKED = 'Messages to the seller are turned off for this account'

/** Tell the shell the owner's messages were read, so its count is read again. */
function announceRead() {
  window.dispatchEvent(new Event('ccweb:messages-read'))
}

/** A positive whole number from the address, or null. */
function idFrom(value) {
  return /^[1-9]\d*$/.test(value ?? '') && Number.isSafeInteger(Number(value))
    ? Number(value)
    : null
}

const listingTo = (message) => `/coins/${message.listing_id}`
const orderTo = () => '/orders'
const offerTo = () => '/offers'

/**
 * The buyer's conversation with the shop owner.
 *
 * Opening the page, and sending, marks the owner's messages read through the
 * newest one shown. A message is always shown as text, never as markup.
 */
export default function Messages() {
  const [params] = useSearchParams()
  const [text, setText] = useState('')
  const [about, setAbout] = useState(() => {
    const listing = idFrom(params.get('listing'))
    if (listing !== null) return { listing_id: listing }
    const order = idFrom(params.get('order'))
    if (order !== null) return { sales_order_id: order }
    const offer = idFrom(params.get('offer'))
    return offer === null ? null : { buyer_offer_id: offer }
  })
  const { thread, loadError, loadingEarlier, showEarlier, busy, sendError, submit } =
    useThread({
      getPage: (before) => api.getThread(before),
      send: (body, subject) => api.sendMessage(body, subject),
      markRead: (through) => api.markMessagesRead(through).then(announceRead),
    })

  async function send(event) {
    event.preventDefault()
    if (await submit(text, about ?? {})) {
      setText('')
      setAbout(null)
    }
  }

  if (loadError && !thread) {
    return (
      <section>
        <h1>Messages</h1>
        <p className="error">{loadError}</p>
      </section>
    )
  }
  if (!thread) return <p className="muted">Loading...</p>

  const length = messageLength(text)
  const aboutText = about?.listing_id
    ? `Listing #${about.listing_id}`
    : about?.sales_order_id
      ? `Order #${about.sales_order_id}`
      : about?.buyer_offer_id
        ? `Offer #${about.buyer_offer_id}`
        : null

  let composer
  if (thread.cannot_send_reason === 'email_unverified') {
    composer = (
      <p className="notice">
        <Link to="/account">Confirm your email address</Link> to send messages
      </p>
    )
  } else if (thread.cannot_send_reason === 'blocked') {
    composer = <p className="notice">{BLOCKED}</p>
  } else {
    composer = (
      <form className="composer" onSubmit={send}>
        {sendError && <p className="error">{sendError}</p>}
        {aboutText && (
          <p className="about small">
            About: {aboutText}{' '}
            <button type="button" className="link" onClick={() => setAbout(null)}>
              Remove
            </button>
          </p>
        )}
        <textarea
          aria-label="Your message"
          rows={4}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="composer-foot">
          <span
            className={`composer-count small ${length > MAX_MESSAGE_LENGTH ? 'over' : 'muted'}`}
          >
            {length} / {MAX_MESSAGE_LENGTH}
          </span>
          <button
            type="submit"
            disabled={busy || length === 0 || length > MAX_MESSAGE_LENGTH}
          >
            Send
          </button>
        </div>
      </form>
    )
  }

  return (
    <section className="messages">
      <h1>Messages</h1>
      {loadError && <p className="error">{loadError}</p>}
      {thread.older && (
        <button type="button" disabled={loadingEarlier} onClick={showEarlier}>
          Show earlier messages
        </button>
      )}
      {thread.messages.length === 0 && <p className="muted">No messages yet.</p>}
      {thread.messages.map((message) => (
        <MessageBubble
          key={message.id}
          message={message}
          who={message.from_owner ? 'Seller' : 'You'}
          mine={!message.from_owner}
          listingTo={listingTo}
          orderTo={orderTo}
          offerTo={offerTo}
        />
      ))}
      {composer}
    </section>
  )
}
