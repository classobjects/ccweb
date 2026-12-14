// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Link } from 'react-router-dom'

import { dateTime } from './format'

/**
 * What a message is about, as a link; nothing when it is about nothing.
 * `listingTo(message)`, `orderTo(message)` and `offerTo(message)` give the
 * targets, which differ between the shop and the console. An offer with no
 * `offerTo` is named without a link.
 */
function Subject({ message, listingTo, orderTo, offerTo }) {
  if (message.listing_id !== null) {
    return (
      <Link to={listingTo(message)}>
        {message.listing_title || `Listing #${message.listing_id}`}
      </Link>
    )
  }
  if (message.sales_order_id !== null) {
    return <Link to={orderTo(message)}>Order #{message.sales_order_id}</Link>
  }
  if (message.buyer_offer_id) {
    const name = `Offer #${message.buyer_offer_id}`
    return offerTo ? <Link to={offerTo(message)}>{name}</Link> : name
  }
  return null
}

/**
 * One message as a bubble: who, when, what it is about, then its text.
 *
 * `who` is the label for this message's writer and `mine` says it is the
 * reader's own (it sits to the right). The text is shown as text, never as
 * markup, wrapped inside the bubble.
 */
export default function MessageBubble({
  message,
  who,
  mine,
  listingTo,
  orderTo,
  offerTo,
}) {
  return (
    <article
      className={`bubble ${message.from_owner ? 'from-owner' : 'from-buyer'}${mine ? ' mine' : ''}`}
    >
      <header className="bubble-head small muted">
        <strong>{who}</strong>
        <span>{dateTime(message.created_at)}</span>
        <span className="bubble-subject">
          <Subject
            message={message}
            listingTo={listingTo}
            orderTo={orderTo}
            offerTo={offerTo}
          />
        </span>
      </header>
      <p className="bubble-body" data-testid="message-body">
        {message.body}
      </p>
    </article>
  )
}
