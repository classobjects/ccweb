// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { dateTime } from '../../shared/format'
import MessageBubble from '../../shared/MessageBubble'
import { MAX_MESSAGE_LENGTH, messageLength, useThread } from '../../shared/useThread'
import { api } from '../api'
import HelpScope from '../HelpScope'

/** The message of a failure, whatever was thrown. */
function problem(err) {
  return err?.message ?? String(err)
}

const listingTo = () => '/listings'
const orderTo = () => '/sales'
const offerTo = (message) => `/buyer-offers?offer_id=${message.buyer_offer_id}`

/** A positive whole number from the address, or null. */
function idFrom(value) {
  if (!/^[1-9]\d*$/.test(value ?? '')) return null
  const number = Number(value)
  return Number.isSafeInteger(number) ? number : null
}

/** The conversations, those with unread messages first. */
function ConversationList() {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let canceled = false
    api.listConversations().then(
      (body) => {
        if (!canceled) setRows(body)
      },
      (err) => {
        if (!canceled) setError(problem(err))
      },
    )
    return () => {
      canceled = true
    }
  }, [])

  if (error) return <p className="error">{error}</p>
  if (!rows) return <p className="muted">Loading...</p>
  if (rows.length === 0) {
    return (
      <p className="muted">
        No conversations yet. A buyer starts one from the shop&apos;s Messages page, and
        you can start one from a customer on the People page.
      </p>
    )
  }

  // A stable sort: within each half the server's order (newest first) holds.
  const ordered = [...rows].sort((a, b) => Number(b.unread > 0) - Number(a.unread > 0))

  return (
    // On a phone each row stacks into a card, a line per labeled cell.
    <table className="table stacks">
      <thead>
        <tr>
          <th>Customer</th>
          <th>Email</th>
          <th>Last message</th>
          <th>Message</th>
          <th>Unread</th>
        </tr>
      </thead>
      <tbody>
        {ordered.map((c) => (
          <tr key={c.id}>
            <td data-label="Customer">
              <Link className="wrap-anywhere" to={`/messages/${c.id}`}>
                {c.customer_name}
              </Link>
            </td>
            <td className="mono" data-label="Email">
              <div className="cell-scroll">
                {c.customer_email || <span className="muted">-</span>}
              </div>
            </td>
            <td data-label="Last message">
              {c.last_message_at ? dateTime(c.last_message_at) : <span>-</span>}
            </td>
            <td data-label="Message">
              <div className="cell-scroll">{c.preview}</div>
            </td>
            <td data-label="Unread">
              {c.unread > 0 ? (
                <span className="badge">{c.unread} unread</span>
              ) : (
                <span className="muted">0</span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/**
 * One conversation: the thread, the reply box, and blocking the buyer.
 *
 * Opening it, and replying, marks the buyer's messages read through the newest
 * one shown. A message is always shown as text, never as markup.
 *
 * `?offer=` names a buyer's offer as what the next reply is about, as the
 * Offers page's Message the buyer does; it is sent with that reply only,
 * and Remove sends the reply about nothing named.
 */
function Conversation({ id }) {
  const [params] = useSearchParams()
  const [text, setText] = useState('')
  const [about, setAbout] = useState(() => {
    const offer = idFrom(params.get('offer'))
    return offer === null ? null : { buyer_offer_id: offer }
  })
  const [blockBusy, setBlockBusy] = useState(false)
  const [blockError, setBlockError] = useState('')
  const {
    thread,
    setThread,
    loadError,
    loadingEarlier,
    showEarlier,
    busy,
    sendError,
    submit,
  } = useThread({
    getPage: (before) => api.getConversation(id, before),
    send: (body, about) => api.sendConversationMessage(id, body, about),
    markRead: (through) => api.markConversationRead(id, through),
  })

  async function send(event) {
    event.preventDefault()
    if (await submit(text, about ?? {})) {
      setText('')
      setAbout(null)
    }
  }

  async function toggleBlocked() {
    if (blockBusy) return
    setBlockBusy(true)
    setBlockError('')
    try {
      await api.setCustomerBlocked(thread.customer_id, !thread.blocked)
      setThread((now) => ({ ...now, blocked: !now.blocked }))
    } catch (err) {
      setBlockError(problem(err))
    } finally {
      setBlockBusy(false)
    }
  }

  if (loadError && !thread) return <p className="error">{loadError}</p>
  if (!thread) return <p className="muted">Loading...</p>

  const length = messageLength(text)

  return (
    <section className="messages">
      <p>
        <Link to="/messages">All conversations</Link>
      </p>
      <h1>Conversation with {thread.customer_name}</h1>
      {thread.customer_email && (
        <p className="mono small thread-email">{thread.customer_email}</p>
      )}
      <div className="block-control">
        {blockError && <p className="error">{blockError}</p>}
        <button type="button" disabled={blockBusy} onClick={toggleBlocked}>
          {thread.blocked ? 'Unblock messages' : 'Block messages'}
        </button>
        <p className="small muted">
          {thread.blocked
            ? 'This buyer cannot send you messages. You can still write to them.'
            : 'Blocking this buyer stops their messages. You can still write to them.'}
        </p>
      </div>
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
          who={message.from_owner ? 'You' : thread.customer_name}
          mine={message.from_owner}
          listingTo={listingTo}
          orderTo={orderTo}
          offerTo={offerTo}
        />
      ))}
      <form className="composer" onSubmit={send}>
        {sendError && <p className="error">{sendError}</p>}
        {about && (
          <p className="small">
            About: Offer #{about.buyer_offer_id}{' '}
            <button type="button" className="link" onClick={() => setAbout(null)}>
              Remove
            </button>
          </p>
        )}
        <HelpScope>
          <div data-help="reply">
            <textarea
              aria-label="Your reply"
              rows={4}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </div>
        </HelpScope>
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
    </section>
  )
}

/** The Messages page: the list at `/messages`, one conversation at `/messages/:id`. */
export default function Messages() {
  const { id } = useParams()
  if (id === undefined) {
    return (
      <section>
        <h1>Messages</h1>
        <ConversationList />
      </section>
    )
  }
  const number = Number(id)
  if (!/^[1-9]\d*$/.test(id) || !Number.isSafeInteger(number)) {
    return <p className="error">Not found</p>
  }
  // Keyed by id: the shared `useThread` loads once, on mount, and relies on this
  // remount to load another conversation when the address changes.
  return <Conversation key={number} id={number} />
}
