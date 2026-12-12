// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { messageLength, useThread } from './useThread'

const message = (id) => ({ id, body: `message ${id}` })
const page = (messages, older = false) => ({ messages, older })

let getPage
let send
let markRead

beforeEach(() => {
  getPage = vi.fn()
  send = vi.fn()
  markRead = vi.fn().mockResolvedValue(null)
})

const load = async (first) => {
  getPage.mockResolvedValueOnce(first)
  const hook = renderHook(() => useThread({ getPage, send, markRead }))
  await waitFor(() => expect(hook.result.current.thread).not.toBeNull())
  return hook
}

describe('useThread', () => {
  it('loads the newest page once', async () => {
    const { result } = await load(page([message(1)]))
    expect(result.current.thread.messages).toEqual([message(1)])
    expect(getPage).toHaveBeenCalledTimes(1)
    expect(getPage).toHaveBeenCalledWith(undefined)
  })

  it('reports a load failure', async () => {
    getPage.mockRejectedValueOnce(new Error('Request failed'))
    const { result } = renderHook(() => useThread({ getPage, send, markRead }))
    await waitFor(() => expect(result.current.loadError).toBe('Request failed'))
    expect(result.current.thread).toBeNull()
  })

  it('marks read through the newest message, and not on an empty thread', async () => {
    await load(page([message(3), message(7)]))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith(7))

    markRead.mockClear()
    await load(page([]))
    expect(markRead).not.toHaveBeenCalled()
  })

  it('survives a failing mark-read', async () => {
    markRead.mockRejectedValue(new Error('no'))
    const { result } = await load(page([message(2)]))
    await waitFor(() => expect(markRead).toHaveBeenCalled())
    expect(result.current.loadError).toBe('')
  })

  it('asks for the earlier page once when called twice before a re-render', async () => {
    let resolve
    const { result } = await load(page([message(5)], true))
    getPage.mockReturnValueOnce(new Promise((r) => (resolve = r)))

    await act(async () => {
      result.current.showEarlier()
      result.current.showEarlier()
    })
    expect(getPage).toHaveBeenCalledTimes(2)
    expect(getPage).toHaveBeenLastCalledWith(5)

    await act(async () => resolve(page([message(4), message(5)])))
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([4, 5])
    expect(result.current.thread.older).toBe(false)
    expect(result.current.loadingEarlier).toBe(false)
  })

  it('can load earlier messages again after one load finishes', async () => {
    const { result } = await load(page([message(5)], true))
    getPage.mockResolvedValueOnce(page([message(4)], true))
    await act(async () => result.current.showEarlier())
    getPage.mockResolvedValueOnce(page([message(3)]))
    await act(async () => result.current.showEarlier())
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([3, 4, 5])
  })

  it('shows a failed earlier load, then clears the error when a later one works', async () => {
    const { result } = await load(page([message(5)], true))
    getPage.mockRejectedValueOnce(new Error('Request failed'))
    await act(async () => result.current.showEarlier())
    expect(result.current.loadError).toBe('Request failed')
    expect(result.current.thread.messages).toHaveLength(1)

    getPage.mockResolvedValueOnce(page([message(4)]))
    await act(async () => result.current.showEarlier())
    expect(result.current.loadError).toBe('')
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([4, 5])
  })

  it('sends once when called twice before a re-render', async () => {
    let resolve
    send.mockReturnValueOnce(new Promise((r) => (resolve = r)))
    const { result } = await load(page([]))

    let outcomes
    await act(async () => {
      outcomes = [result.current.submit('hi', {}), result.current.submit('hi', {})]
    })
    expect(send).toHaveBeenCalledTimes(1)
    expect(await outcomes[1]).toBe(false)

    await act(async () => resolve(message(9)))
    expect(await outcomes[0]).toBe(true)
    expect(result.current.thread.messages).toEqual([message(9)])
    expect(result.current.busy).toBe(false)
  })

  it('refetches the newest page after a send and merges it, oldest first', async () => {
    const { result } = await load(page([message(1), message(3)], true))
    send.mockResolvedValueOnce(message(5))
    // The other side wrote 4 while the sender was away; 5 is the sent message.
    getPage.mockResolvedValueOnce(page([message(3), message(4), message(5)], true))
    markRead.mockClear()

    await act(async () => {
      await result.current.submit('hi', {})
    })

    expect(getPage).toHaveBeenLastCalledWith(undefined)
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([1, 3, 4, 5])
    expect(result.current.thread.older).toBe(true)
    await waitFor(() => expect(markRead).toHaveBeenCalledWith(5))
  })

  it('shows the newest page alone when it leaves a gap after what was shown', async () => {
    const { result } = await load(page([message(1)]))
    send.mockResolvedValueOnce(message(9))
    getPage.mockResolvedValueOnce(page([message(7), message(8), message(9)], true))

    await act(async () => {
      await result.current.submit('hi', {})
    })

    expect(result.current.thread.messages.map((m) => m.id)).toEqual([7, 8, 9])
    expect(result.current.thread.older).toBe(true)
  })

  it('shows the sent message when the refetch fails, without an error', async () => {
    const { result } = await load(page([message(1)]))
    send.mockResolvedValueOnce(message(2))
    getPage.mockRejectedValueOnce(new Error('Request failed'))

    let ok
    await act(async () => {
      ok = await result.current.submit('hi', {})
    })

    expect(ok).toBe(true)
    expect(result.current.thread.messages.map((m) => m.id)).toEqual([1, 2])
    expect(result.current.sendError).toBe('')
    expect(result.current.loadError).toBe('')
  })

  it('marks nothing read through a sent message it could not refetch around', async () => {
    // Without the newest page, the other side may have written between the
    // last message shown and the sent one. Marking through the sent id would
    // mark those read unseen, which the server's send deliberately avoids.
    const { result } = await load(page([message(1)]))
    await waitFor(() => expect(markRead).toHaveBeenCalledWith(1))
    send.mockResolvedValueOnce(message(5))
    getPage.mockRejectedValueOnce(new Error('Request failed'))

    await act(async () => {
      await result.current.submit('hi', {})
    })

    expect(result.current.thread.messages.map((m) => m.id)).toEqual([1, 5])
    expect(markRead).not.toHaveBeenCalledWith(5)
  })

  it('keeps the thread and reports a refused send', async () => {
    send.mockRejectedValueOnce(new Error('Not found'))
    const { result } = await load(page([message(1)]))
    let ok
    await act(async () => {
      ok = await result.current.submit('hi', { listing_id: 3 })
    })
    expect(ok).toBe(false)
    expect(send).toHaveBeenCalledWith('hi', { listing_id: 3 })
    expect(result.current.sendError).toBe('Not found')
    expect(result.current.thread.messages).toHaveLength(1)
  })
})

describe('messageLength', () => {
  it('counts trimmed characters, an emoji as one', () => {
    expect(messageLength('  ab  ')).toBe(2)
    expect(messageLength('\u{1F600}'.repeat(3))).toBe(3)
    expect(messageLength('   ')).toBe(0)
  })
})
