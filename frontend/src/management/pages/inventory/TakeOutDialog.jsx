// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../api'
import HelpScope from '../../HelpScope'
import ModalDialog from '../../ModalDialog'
import { fromCents, isMoney, toCents } from '../../../shared/cents'
import ForSaleNotice from '../ForSaleNotice'
import { useMounted } from '../../useMounted'

const WHOLE = /^\d+$/

/**
 * Taking pieces out of a roll, tube or lot as they are used
 * (`POST /api/inventory/{id}/take-out`, `app/splitting.py`'s `take_out`).
 *
 * The roll stays the item it is -- its code, its label, its place -- and
 * holds fewer pieces; the pieces taken out become one new item with their
 * share of its cost and shipping, per piece. Splitting, beside it, ends the
 * roll and makes every piece an item at once; this makes one as it is used.
 *
 * The share shown is this dialog's estimate; the server's, which hands out
 * the odd cent, is the real one and is reported once it is made.
 */
export default function TakeOutDialog({ item, onTaken, onClose }) {
  const [countText, setCountText] = useState('1')
  const [acknowledged, setAcknowledged] = useState(false)
  const [error, setError] = useState('')
  const [taking, setTaking] = useState(false)
  const mounted = useMounted()

  // Only a listing can be acknowledged; an order refuses it outright, and
  // the server says so.
  const listed = (item.sale_state ?? []).filter((use) => use.kind === 'listing')
  const holds = Number(item.piece_count)
  const count = WHOLE.test(countText) ? Number(countText) : null
  const problem =
    count === null || count < 1 || count >= holds
      ? `Take out at least 1 and fewer than ${holds}: the rest stay in ${item.item_code}.`
      : ''
  const cost = isMoney(item.item_cost) ? toCents(item.item_cost) : null
  const share =
    problem === '' && cost !== null ? Math.floor((cost * count) / holds) : null
  const canTake = !taking && problem === '' && (listed.length === 0 || acknowledged)

  async function takeOut() {
    setTaking(true)
    setError('')
    try {
      const result = await api.takeOut(item.id, {
        count,
        ...(acknowledged && { acknowledge_for_sale: true }),
      })
      if (!mounted.current) return
      onTaken(result)
    } catch (err) {
      if (!mounted.current) return
      setError(err.message)
      setTaking(false)
    }
  }

  const label = `Take pieces out of ${item.item_code}`
  return (
    <ModalDialog label={label} onClose={onClose}>
      <HelpScope>
        <h2>{label}</h2>
        <p className="muted">
          It holds {holds}. What you take out becomes an item of its own, with its share
          of the cost; {item.item_code} keeps its code and label and holds the rest.
        </p>
        {error && <p className="error">{error}</p>}
        <ForSaleNotice
          uses={listed}
          checked={acknowledged}
          onChange={setAcknowledged}
          action="Take them out anyway"
        />
        <label className="field" data-help="take_out_count">
          <span>How many</span>
          <input
            aria-label="How many to take out"
            inputMode="numeric"
            size={4}
            value={countText}
            onChange={(event) => setCountText(event.target.value.trim())}
          />
        </label>
        {share !== null && (
          <p className="muted">
            They carry about {fromCents(share)} of its {item.item_cost} cost, and
            shipping the same way.
          </p>
        )}
        {problem && <p className="error">{problem}</p>}
        <div className="row">
          <button disabled={!canTake} onClick={takeOut}>
            {taking ? 'Taking out...' : `Take out ${count ?? ''}`.trim()}
          </button>
          <button className="link" onClick={onClose}>
            Cancel
          </button>
        </div>
      </HelpScope>
    </ModalDialog>
  )
}
