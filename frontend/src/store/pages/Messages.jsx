// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { api } from '../../shared/api'
import { dateTime } from '../../shared/format'

//: The longest message, in characters; the server refuses more.
const MAX_LENGTH = 4000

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

/** What a message is about, as a link; nothing when it is about nothing. */
function Subject({ message }) {
  if (message.listing_id !== null) {
    return (
      <Link to={`/coins/${message.listing_id}`}>
        {message.listing_title || `Listing #${message.listing_id}`}
      </Link>
    )
  }
  if (message.sales_order_id !== null) {
    return <Link to="/orders">Order #{message.sales_order_id}</Link>
  }
  return null
}

/** One message as a bubble: who, when, what it is about, then its text. */
function Bubble({ message }) {
  return (
    <article className={`bubble ${message.from_owner ? 'from-owner' : 'from-buyer'}`}>
      <header className="bubble-head small muted">
        <strong>{message.from_owner ? 'Seller' : 'You'}</strong>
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

/**
 * The buyer's conversation with the shop owner.
 *
 * Opening the page, and sending, marks the owner's messages read through the
 * newest one shown. A message is always shown as text, never as markup.
 */
export default function Messages() {
  const [params] = useSearchParams()
  const [thread, setThread] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [text, setText] = useState('')
  const [sendError, setSendError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const [about, setAbout] = useState(() => {
    const listing = idFrom(params.get('listing'))
    if (listing !== null) return { listing_id: listing }
    const order = idFrom(params.get('order'))
    return order === null ? null : { sales_order_id: order }
  })

  const newest = thread?.messages.at(-1)?.id ?? null

  useEffect(() => {
    let canceled = false
    api.getThread().then(
      (first) => {
        if (!canceled) setThread(first)
      },
      (err) => {
        if (!canceled) setLoadError(err?.message ?? String(err))
      },
    )
    return () => {
      canceled = true
    }
  }, [])

  // The newest id shown, whoever wrote it: the server only counts the owner's.
  useEffect(() => {
    if (newest === null) return
    api
      .markMessagesRead(newest)
      .then(announceRead)
      .catch(() => {})
  }, [newest])

  async function showEarlier() {
    if (loadingEarlier) return
    setLoadingEarlier(true)
    setLoadError('')
    try {
      const page = await api.getThread(thread.messages[0].id)
      setThread((now) => {
        const have = new Set(now.messages.map((m) => m.id))
        return {
          ...now,
          older: page.older,
          messages: [...page.messages.filter((m) => !have.has(m.id)), ...now.messages],
        }
      })
    } catch (err) {
      setLoadError(err?.message ?? String(err))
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
      const sent = await api.sendMessage(text, about ?? {})
      setThread((now) => ({ ...now, messages: [...now.messages, sent] }))
      setText('')
      setAbout(null)
    } catch (err) {
      setSendError(err?.message ?? String(err))
    } finally {
      setBusy(false)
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

  const length = [...text.trim()].length
  const aboutText = about?.listing_id
    ? `Listing #${about.listing_id}`
    : about?.sales_order_id
      ? `Order #${about.sales_order_id}`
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
            className={`composer-count small ${length > MAX_LENGTH ? 'over' : 'muted'}`}
          >
            {length} / {MAX_LENGTH}
          </span>
          <button type="submit" disabled={busy || length === 0 || length > MAX_LENGTH}>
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
        <Bubble key={message.id} message={message} />
      ))}
      {composer}
    </section>
  )
}
