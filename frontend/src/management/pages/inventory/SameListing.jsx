// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { api } from '../../api'
import { useDebounced } from '../../../shared/useDebounced'
import { useRequest } from '../../../shared/useRequest'

//: How long typing must pause before the collection is searched again.
const LISTING_DELAY_MS = 250

/** One item, as a person would check it: code, how many, which purchase. */
function describe(item) {
  const pieces = item.piece_count === 1 ? '1 piece' : `${item.piece_count} pieces`
  const where = item.same_purchase ? 'on this purchase' : 'on another purchase'
  return `${item.item_code} (${pieces}, ${where})`
}

/**
 * Says so when the listing an item is being entered from already has items
 * recorded (`GET /api/inventory/{id}/same-listing`, `app.same_listing`): the
 * moment one purchase entered twice can still be noticed.
 *
 * It only says; several are often bought from one listing. `listing` is the
 * seller's item id as the form shows it, typed or read from the address. A
 * convenience: a search that fails shows nothing rather than an error.
 */
export default function SameListing({ itemId, listing }) {
  const typed = useDebounced((listing ?? '').trim(), LISTING_DELAY_MS)
  const key = typed ? `${itemId}:${typed}` : null
  const found = useRequest(key, () => api.getSameListing(itemId, typed))

  // `busy` while the id has moved on: the last listing's items are not
  // this one's.
  if (key === null || found.busy || found.error || !found.data?.total) return null
  const { total, items } = found.data
  const more = total - items.length
  return (
    <output className="notice same-listing">
      This listing is already recorded as {items.map(describe).join(', ')}
      {more > 0 && ` and ${more} more`}. If this is not another one, close without
      saving.
    </output>
  )
}
