// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { useReference } from '../../shared/reference-context'
import { api } from '../api'
import ModalDialog from '../ModalDialog'
import { purchaseNumber } from '../purchase-number'
import { useMounted } from '../useMounted'

/**
 * Delete a purchase that should not be on record: a canceled order, or one
 * with nothing left on it. The items that go with it are listed first, each
 * with its status, since one that arrived is seldom one to delete.
 *
 * The server is told how many were shown (`DELETE /api/purchase-orders/{id}`)
 * and refuses when it holds another number, or when an item must stay on
 * record; its reason is shown here and nothing is deleted.
 */
export default function DeletePurchase({ purchase, onDeleted, onClose }) {
  const statuses = useReference('item_status')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mounted = useMounted()

  const lines = purchase.lines ?? []
  const nameOf = (code) => statuses?.find((s) => s.code === code)?.label ?? code
  const items = lines.length === 1 ? '1 item' : `${lines.length} items`

  async function remove() {
    setBusy(true)
    setError('')
    try {
      await api.deletePurchaseOrder(purchase.id, lines.length)
      if (mounted.current) onDeleted()
    } catch (err) {
      if (!mounted.current) return
      setError(err.message)
      setBusy(false)
    }
  }

  const label = `Delete purchase ${purchase.order_number ?? purchaseNumber(purchase.id)}`
  return (
    <ModalDialog label={label} onClose={onClose}>
      <h2>{label}</h2>
      {lines.length === 0 ? (
        <p>It has no items. The purchase leaves every list and report.</p>
      ) : (
        <>
          <p>
            The purchase and {items} on it leave every list and report, as if never
            entered:
          </p>
          <ul>
            {lines.map((line) => (
              <li key={line.id}>
                {line.item_code} ({nameOf(line.status)}):{' '}
                {line.description || line.source_title}
              </li>
            ))}
          </ul>
          <p>
            To keep a record of the order instead, press Cancel and set the status with
            Change all items.
          </p>
        </>
      )}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button type="button" disabled={busy} onClick={remove}>
          {busy
            ? 'Deleting...'
            : `Delete purchase${lines.length > 0 ? ` and ${items}` : ''}`}
        </button>
        <button type="button" className="link" onClick={onClose}>
          Cancel
        </button>
      </div>
    </ModalDialog>
  )
}
