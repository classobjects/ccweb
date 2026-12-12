// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Link } from 'react-router-dom'

import { dateTime } from './format'

/**
 * What a message is about, as a link; nothing when it is about nothing.
 * `listingTo(message)` and `orderTo(message)` give the two targets, which
 * differ between the shop and the console.
 */
function Subject({ message, listingTo, orderTo }) {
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
  return null
}

/**
 * One message as a bubble: who, when, what it is about, then its text.
 *
 * `who` is the label for this message's writer and `mine` says it is the
 * reader's own (it sits to the right). The text is shown as text, never as
 * markup, wrapped inside the bubble.
 */
export default function MessageBubble({ message, who, mine, listingTo, orderTo }) {
  return (
    <article
      className={`bubble ${message.from_owner ? 'from-owner' : 'from-buyer'}${mine ? ' mine' : ''}`}
    >
      <header className="bubble-head small muted">
        <strong>{who}</strong>
        <span>{dateTime(message.created_at)}</span>
        <span className="bubble-subject">
          <Subject message={message} listingTo={listingTo} orderTo={orderTo} />
        </span>
      </header>
      <p className="bubble-body" data-testid="message-body">
        {message.body}
      </p>
    </article>
  )
}
