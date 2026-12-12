// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { api } from '../../api'
import { PAGE_SIZE } from './specs'

//: The sort when none is asked for: newest first. Item codes are issued in
//: sequence, so the highest code is the item entered last.
export const NEWEST_FIRST = { sort: 'item_code', desc: 'true' }

/**
 * The search, driven by the URL.
 *
 * The URL is the source of truth, so a filtered view can be bookmarked,
 * shared with someone, or survive a reload.
 *
 * The result is stored *with the query that produced it*, so "still loading"
 * is derived -- it is exactly "what is displayed does not match what is being
 * asked for". A busy flag would be a second piece of state saying the same
 * thing, able to disagree with the first.
 *
 * **`item` is not a filter.** `?item=CC-001234` -- a report's link to one
 * item -- names the item whose editor to open (`itemCode`), and is kept out
 * of the search: the API refuses a filter it does not know, and the address
 * would otherwise turn a page of results into an error. `closeItem()` takes
 * it out of the address again; any change to the filters drops it too.
 *
 * **With no sort in the address, the newest items come first**
 * (`NEWEST_FIRST`). It is filled in for the request and for `current`, so
 * the Code header shows it, but never written into the address: a clean
 * address stays clean, and Clear returns to it.
 */
export function useInventorySearch(view) {
  const [address, setParams] = useSearchParams()
  const itemCode = address.get('item')
  const params = new URLSearchParams(address)
  params.delete('item')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  // Bumped to fetch the same query again. After an edit the URL has not
  // changed, so nothing the effect depends on has either; `apply({})` only
  // rebuilds an identical query string, which re-runs nothing and would
  // leave the edited row showing its old values.
  const [reloads, setReloads] = useState(0)

  const asked = Object.fromEntries(params.entries())
  const current = asked.sort ? asked : { ...asked, ...NEWEST_FIRST }
  const offset = Number(current.offset ?? 0)

  // A plain string, so the dependency is a simple expression the linter and
  // React can both reason about.
  const query = params.toString()

  useEffect(() => {
    // Not only tidiness: filters change in quick succession -- a picker
    // changed twice, pages clicked through -- and without this an early slow
    // response can land after a later fast one and overwrite newer results
    // with older ones.
    let canceled = false

    // The default only when the address names no sort, as for `current`.
    // Merged under an asked sort, its `desc` would fill the gap an ascending
    // sort leaves -- `apply` drops an empty `desc` -- and every column
    // would come back newest-first whichever way its header pointed.
    const asked = Object.fromEntries(new URLSearchParams(query))
    api
      .searchInventory(view, {
        ...(asked.sort ? asked : { ...asked, ...NEWEST_FIRST }),
        facets: true,
        limit: PAGE_SIZE,
      })
      .then((body) => {
        if (canceled) return
        setResult({ query, body })
        setError('')
      })
      .catch((err) => {
        if (canceled) return
        // An answer to this query, though an empty one: the rows of the last
        // query do not stay up as if they matched this one, and nothing is
        // left loading.
        setResult({ query, body: null })
        setError(err.message)
      })

    return () => {
      canceled = true
    }
  }, [view, query, reloads])

  function apply(changes) {
    const next = { ...asked, ...changes }
    // Any change to the filters returns to the first page: staying on page 7
    // of a result set that no longer has one is disorienting.
    if (!('offset' in changes)) delete next.offset
    Object.keys(next).forEach((k) => {
      if (next[k] === '' || next[k] === null || next[k] === undefined) delete next[k]
    })
    setParams(next)
  }

  return {
    current,
    apply,
    clear: () => setParams({}),
    itemCode,
    // The filters as they were, without the item. `replace: true` so
    // closing the editor does not push a history entry -- Back should leave
    // the search, not reopen the editor it just closed.
    closeItem: () => setParams(params, { replace: true }),
    // The same filters, sort and page, fetched again.
    refresh: () => setReloads((n) => n + 1),
    page: result?.body,
    busy: result?.query !== query,
    error,
    offset,
  }
}
