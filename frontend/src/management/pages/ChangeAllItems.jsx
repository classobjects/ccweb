// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { useReference } from '../../shared/reference-context'
import { api } from '../api'
import HelpScope from '../HelpScope'
import ModalDialog from '../ModalDialog'
import { purchaseNumber } from '../purchase-number'
import { useMounted } from '../useMounted'
import ForSaleNotice from './ForSaleNotice'
import { isValidRate } from './tax-rate'

/** Each different value and how many lines hold it, the commonest first. */
function tally(values) {
  const counts = new Map()
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1)
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .map(([value, count]) => `${count} ${value}`)
    .join(', ')
}

/** How a line was taxed, in words. */
function taxed(line) {
  const rate = Number(line.tax_rate)
  return rate === 0 ? 'with no sales tax' : `taxed at ${rate}`
}

/**
 * Set the status, the sales tax, or both, of every item on a purchase: an
 * order returned whole, or one the seller charged no tax on.
 *
 * It says what the items hold now, since a purchase can be part changed
 * already. One request (`POST /api/inventory/bulk`), all or nothing, and each
 * item that changes keeps the change in its History. As in the bulk bar, items
 * up for sale are refused until the box that then appears is ticked.
 *
 * `onChanged` is told the changes made once they are saved.
 */
export default function ChangeAllItems({ purchase, onChanged, onClose }) {
  const statuses = useReference('item_status')
  const [status, setStatus] = useState('')
  const [tax, setTax] = useState('')
  const [rate, setRate] = useState(String(Number(purchase.default_tax_rate ?? 0)))
  const [forSale, setForSale] = useState(false)
  const [acknowledged, setAcknowledged] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mounted = useMounted()

  const lines = purchase.lines ?? []
  const nameOf = (code) => statuses?.find((s) => s.code === code)?.label ?? code

  async function apply() {
    if (!status && !tax) {
      setError('Choose a status or a sales tax first.')
      return
    }
    if (tax === 'charged' && !isValidRate(rate)) {
      setError('Enter a rate between 0 and 1, with up to 4 decimal places.')
      return
    }
    const changes = {}
    if (status) changes.status = status
    if (tax) changes.tax_rate = tax === 'none' ? '0' : rate.trim()
    setBusy(true)
    setError('')
    try {
      await api.bulkEditInventory(
        lines.map((line) => line.id),
        acknowledged ? { ...changes, acknowledge_for_sale: true } : changes,
      )
      if (mounted.current) onChanged(changes)
    } catch (err) {
      if (!mounted.current) return
      setError(err.message)
      if (err.body?.for_sale) setForSale(true)
      setBusy(false)
    }
  }

  const label = `Change all ${lines.length} items on ${purchase.order_number ?? purchaseNumber(purchase.id)}`
  return (
    <ModalDialog label={label} onClose={onClose}>
      <HelpScope>
        <h2>{label}</h2>
        <p>
          Now: {tally(lines.map((line) => nameOf(line.status)))};{' '}
          {tally(lines.map(taxed))}.
        </p>
        <div className="filter-grid">
          <label data-help="change_all_status">
            Status{' '}
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Leave as it is</option>
              {(statuses ?? []).map((s) => (
                <option key={s.code} value={s.code}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label data-help="change_all_tax">
            Sales tax{' '}
            <select value={tax} onChange={(e) => setTax(e.target.value)}>
              <option value="">Leave as it is</option>
              <option value="none">No sales tax charged</option>
              <option value="charged">Sales tax charged</option>
            </select>
          </label>
          {tax === 'charged' && (
            <label data-help="change_all_tax">
              Rate{' '}
              <input
                type="text"
                inputMode="decimal"
                value={rate}
                onChange={(e) => setRate(e.target.value)}
              />
            </label>
          )}
        </div>
        <ForSaleNotice
          show={forSale}
          heading="Some of these items are for sale"
          checked={acknowledged}
          onChange={setAcknowledged}
          action="Change the items for sale too"
        />
        {error && <p className="error">{error}</p>}
        <div className="row">
          <button type="button" disabled={busy} onClick={apply}>
            {busy ? 'Changing...' : `Change all ${lines.length}`}
          </button>
          <button type="button" className="link" onClick={onClose}>
            Cancel
          </button>
        </div>
      </HelpScope>
    </ModalDialog>
  )
}
