// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'

import { api } from '../../api'
import ConfirmDialog from '../../ConfirmDialog'

//: The most purchases listed at once; typing narrows the rest.
const SHOWN = 50

/** A purchase as the list names it: number, vendor, seller and date. */
function purchaseName(order) {
  return [
    order.order_number ?? `no order number (#${order.id})`,
    order.vendor,
    order.seller,
    order.ordered_on,
  ]
    .filter(Boolean)
    .join(' · ')
}

/**
 * Put an item entered on the wrong purchase on the right one.
 *
 * Every purchase but the item's own is listed, narrowed by what is typed:
 * any part of the number, vendor, seller or date. What is moved to is the
 * row shown selected: the list opens with its first row selected (React
 * selects it when the value matches no row), and clicking a row already
 * selected fires no change, so a pick held apart from what is shown would
 * say nothing was picked while a row stood highlighted.
 * The item's cost goes with it, and a split lot moves whole (the server's
 * `move_item`), which the dialog says when the item is part of one.
 * `onMoved` is told once the server has moved it.
 */
export default function MovePurchaseDialog({ item, onMoved, onCancel }) {
  const [orders, setOrders] = useState(null)
  const [typed, setTyped] = useState('')
  const [picked, setPicked] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let live = true
    api
      .listPurchaseOrders()
      .then((all) => {
        if (live) setOrders(all.filter((o) => o.id !== item.purchase_order_id))
      })
      .catch((err) => {
        if (live) setError(err.message)
      })
    return () => {
      live = false
    }
  }, [item.purchase_order_id])

  const wanted = typed.trim().toLowerCase()
  const matching = (orders ?? []).filter(
    (o) => !wanted || purchaseName(o).toLowerCase().includes(wanted),
  )
  const shown = matching.slice(0, SHOWN)
  const chosen = shown.some((o) => String(o.id) === picked)
    ? picked
    : String(shown[0]?.id ?? '')
  const inLot = item.parent_item_code || item.piece_codes?.length > 0

  function move() {
    if (!chosen) {
      setError('Pick the purchase to move it to.')
      return
    }
    setBusy(true)
    setError('')
    api
      .moveItem(item.id, Number(chosen), item.version)
      .then((body) => onMoved(body))
      .catch((err) => {
        setError(err.message)
        setBusy(false)
      })
  }

  return (
    <ConfirmDialog
      question={`Move ${item.item_code} to another purchase`}
      confirmLabel="Move"
      busyLabel="Moving..."
      cancelLabel="Cancel"
      busy={busy}
      help
      onConfirm={move}
      onCancel={onCancel}
    >
      <p>
        Now on {item.order_number ?? 'a purchase with no order number'}
        {item.vendor ? ` · ${item.vendor}` : ''}. Its cost moves with it
        {inLot
          ? ', and so does the rest of its split lot: the lot and every piece'
          : ''}
        .
      </p>
      <label data-help="move_purchase">
        Find a purchase{' '}
        <input
          type="search"
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value)
            setPicked('')
          }}
          placeholder="order number, vendor, seller or date"
          autoFocus
        />
      </label>
      {orders === null && !error && <p className="muted">Reading the purchases...</p>}
      {orders !== null && (
        <label data-help="move_purchase">
          Purchase{' '}
          <select
            size={Math.min(10, Math.max(2, shown.length))}
            value={chosen}
            onChange={(e) => setPicked(e.target.value)}
          >
            {shown.map((o) => (
              <option key={o.id} value={String(o.id)}>
                {purchaseName(o)}
              </option>
            ))}
          </select>
        </label>
      )}
      {orders !== null && matching.length === 0 && (
        <p className="muted">No other purchase matches.</p>
      )}
      {matching.length > SHOWN && (
        <p className="muted">
          Showing {SHOWN} of {matching.length}: type more to narrow them.
        </p>
      )}
      {error && <p className="error">{error}</p>}
    </ConfirmDialog>
  )
}
