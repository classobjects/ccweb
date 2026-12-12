// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { dateTime } from '../../shared/format'
import { api } from '../api'

//: The longest message, in characters; the server refuses more.
const MAX_LENGTH = 4000

/** The message of a failure, whatever was thrown. */
function problem(err) {
  return err?.message ?? String(err)
}

/** What a message is about, as a link into the console; nothing when it is about nothing. */
function Subject({ message }) {
  if (message.listing_id !== null) {
    return (
      <Link to="/listings">
        {message.listing_title || `Listing #${message.listing_id}`}
      </Link>
    )
  }
  if (message.sales_order_id !== null) {
    return <Link to="/sales">Order #{message.sales_order_id}</Link>
  }
  return null
}

/** One message as a bubble: who, when, what it is about, then its text. */
function Bubble({ message, buyer }) {
  return (
    <article className={`bubble ${message.from_owner ? 'from-owner' : 'from-buyer'}`}>
      <header className="bubble-head small muted">
        <strong>{message.from_owner ? 'You' : buyer}</strong>
        <span>{dateTime(message.created_at)}</span>
        <span className="bubble-subject">
          <Subject message={message} />
        </span>
      </header>
      <p className="bubble-body" data-testid="message-body">
        {message.body}
      </p>
    </article>
  )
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
          <th />
        </tr>
      </thead>
      <tbody>
        {ordered.map((c) => (
          <tr key={c.id}>
            <td data-label="Customer">
              <Link to={`/messages/${c.id}`}>{c.customer_name}</Link>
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
            <td>{c.unread > 0 && <span className="badge">{c.unread} unread</span>}</td>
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
 */
function Conversation({ id }) {
  const [thread, setThread] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [text, setText] = useState('')
  const [sendError, setSendError] = useState('')
  const [busy, setBusy] = useState(false)
  const [blockBusy, setBlockBusy] = useState(false)
  const [blockError, setBlockError] = useState('')
  const [loadingEarlier, setLoadingEarlier] = useState(false)

  const newest = thread?.messages.at(-1)?.id ?? null

  useEffect(() => {
    let canceled = false
    api.getConversation(id, undefined).then(
      (first) => {
        if (!canceled) setThread(first)
      },
      (err) => {
        if (!canceled) setLoadError(problem(err))
      },
    )
    return () => {
      canceled = true
    }
  }, [id])

  // The newest id shown, whoever wrote it: the server only counts the buyer's.
  useEffect(() => {
    if (newest === null) return
    api.markConversationRead(id, newest).catch(() => {})
  }, [id, newest])

  async function showEarlier() {
    if (loadingEarlier) return
    setLoadingEarlier(true)
    setLoadError('')
    try {
      const page = await api.getConversation(id, thread.messages[0].id)
      setThread((now) => {
        const have = new Set(now.messages.map((m) => m.id))
        return {
          ...now,
          older: page.older,
          messages: [...page.messages.filter((m) => !have.has(m.id)), ...now.messages],
        }
      })
    } catch (err) {
      setLoadError(problem(err))
    } finally {
      setLoadingEarlier(false)
    }
  }

  async function send(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setSendError('')
    try {
      const sent = await api.sendConversationMessage(id, text, {})
      setThread((now) => ({ ...now, messages: [...now.messages, sent] }))
      setText('')
    } catch (err) {
      setSendError(problem(err))
    } finally {
      setBusy(false)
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

  const length = [...text.trim()].length

  return (
    <section className="messages">
      <p>
        <Link to="/messages">All conversations</Link>
      </p>
      <h1>Conversation with {thread.customer_name}</h1>
      {thread.customer_email && <p className="mono small">{thread.customer_email}</p>}
      <div className="block-control">
        {blockError && <p className="error">{blockError}</p>}
        <button type="button" disabled={blockBusy} onClick={toggleBlocked}>
          {thread.blocked ? 'Unblock messages' : 'Block messages'}
        </button>
        <p className="small muted">
          {thread.blocked
            ? 'This buyer cannot send you messages or offers. You can still write to them.'
            : 'Blocking this buyer also stops offers. You can still write to them.'}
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
        <Bubble key={message.id} message={message} buyer={thread.customer_name} />
      ))}
      <form className="composer" onSubmit={send}>
        {sendError && <p className="error">{sendError}</p>}
        <textarea
          aria-label="Your reply"
          rows={4}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="composer-foot">
          <span
            className={`composer-count small ${length > MAX_LENGTH ? 'over' : 'muted'}`}
          >
            {length} / {MAX_LENGTH}
          </span>
          <button type="submit" disabled={busy || length === 0 || length > MAX_LENGTH}>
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
  return <Conversation key={number} id={number} />
}
