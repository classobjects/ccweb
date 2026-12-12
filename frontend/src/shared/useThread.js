// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useCallback, useEffect, useRef, useState } from 'react'

/** The message of a failure, whatever was thrown. */
function problem(err) {
  return err?.message ?? String(err)
}

/**
 * The thread shown plus the sent message and, when it was fetched, the newest page.
 *
 * Deduped by id, oldest first. A newest page that starts after everything
 * shown, with older messages still behind it, would leave a gap that "show
 * earlier" could never fill, so that page then replaces what was shown.
 */
function mergeNewest(now, sent, newest) {
  if (!newest?.messages) return { ...now, messages: [...now.messages, sent] }
  const shownLast = now.messages.at(-1)?.id ?? 0
  const first = newest.messages[0]?.id ?? 0
  if (newest.older && first > shownLast) return { ...now, ...newest }
  const byId = new Map()
  for (const m of [...now.messages, ...newest.messages, sent]) byId.set(m.id, m)
  return { ...now, messages: [...byId.values()].sort((a, b) => a.id - b.id) }
}

/**
 * A conversation's thread, shared by the shop's Messages page and the console's.
 *
 * `getPage(before)` returns `{messages, older, ...}`, oldest first: the newest
 * page when `before` is undefined, else the page before message id `before`.
 * `send(body, about)` returns the sent message; `markRead(through)` marks the
 * other side's messages read. The three are read when called, so a caller may
 * pass a new function each render; the thread loads once, on mount.
 *
 * Both guards are refs, not state: two clicks in one event turn run before
 * any re-render, and only a ref is already set for the second.
 *
 * Returns `thread` (null until loaded; the page fields plus `messages`),
 * `setThread`, `loadError`, `loadingEarlier`, `showEarlier()`, `busy`,
 * `sendError` and `submit(text, about)`, which resolves true when the
 * message was sent.
 */
export function useThread({ getPage, send, markRead }) {
  const [thread, setThread] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const [busy, setBusy] = useState(false)
  const [sendError, setSendError] = useState('')
  const calls = useRef({ getPage, send, markRead })
  const latest = useRef(null)
  const earlierBusy = useRef(false)
  const sendBusy = useRef(false)
  // A sent message shown without the newest page around it: not marked read
  // through, since the other side may have written in between unseen.
  const unrefetched = useRef(null)

  // Kept current after each render, before the effects below read them.
  useEffect(() => {
    calls.current = { getPage, send, markRead }
    latest.current = thread
  })

  useEffect(() => {
    let canceled = false
    calls.current.getPage(undefined).then(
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
  }, [])

  // The newest id shown, whoever wrote it: the server counts only the other
  // side's. An empty thread has nothing to mark.
  const newest = thread?.messages.at(-1)?.id ?? null
  useEffect(() => {
    if (newest === null || newest === unrefetched.current) return
    Promise.resolve(calls.current.markRead(newest)).catch(() => {})
  }, [newest])

  const showEarlier = useCallback(async () => {
    if (earlierBusy.current || !latest.current) return
    earlierBusy.current = true
    setLoadingEarlier(true)
    setLoadError('')
    try {
      const page = await calls.current.getPage(latest.current.messages[0].id)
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
      earlierBusy.current = false
      setLoadingEarlier(false)
    }
  }, [])

  const submit = useCallback(async (text, about) => {
    if (sendBusy.current) return false
    sendBusy.current = true
    setBusy(true)
    setSendError('')
    try {
      const sent = await calls.current.send(text, about)
      // The other side may have written while this side was away, and the
      // server no longer marks those read on a send. Fetch the true newest page
      // so mark-read runs through what is really newest; if that fails, the
      // sent message is still shown and no error is raised for it.
      let newest = null
      try {
        newest = await calls.current.getPage(undefined)
      } catch {
        newest = null
      }
      unrefetched.current = newest ? null : sent.id
      setThread((now) => mergeNewest(now, sent, newest))
      return true
    } catch (err) {
      setSendError(problem(err))
      return false
    } finally {
      sendBusy.current = false
      setBusy(false)
    }
  }, [])

  return {
    thread,
    setThread,
    loadError,
    loadingEarlier,
    showEarlier,
    busy,
    sendError,
    submit,
  }
}

//: The longest message, in characters; the server refuses more.
export const MAX_MESSAGE_LENGTH = 4000

/** A message's length as the server counts it: characters after trimming, an emoji one. */
export function messageLength(text) {
  return [...text.trim()].length
}
