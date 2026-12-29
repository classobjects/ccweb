// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { useRequest } from '../../../shared/useRequest'
import { api } from '../../api'
import HelpScope from '../../HelpScope'
import ModalDialog from '../../ModalDialog'
import { useMounted } from '../../useMounted'
import { fieldName } from './fieldMerge'

/** What goes with a piece, in words; empty when nothing was entered on it. */
function entered(piece) {
  const said = piece.changed.map(fieldName)
  if (piece.photographs > 0) {
    said.push(`${piece.photographs} photograph${piece.photographs === 1 ? '' : 's'}`)
  }
  return said.join(', ')
}

/**
 * Making a split lot one item again (`/api/inventory/{id}/undo-split`,
 * `app/splitting.py`'s `undo_split`).
 *
 * Opened from the lot or from any of its pieces, so `lotId` names the lot,
 * not the item the editor holds. It shows every piece that would be deleted
 * and what was entered on it since the split; when anything was, that has
 * to be ticked away. A split that can no longer be undone says why instead.
 *
 * Once undone it stays open to say so: opened from a piece, the editor
 * behind it holds an item that is gone. `onUndone` runs when it is closed
 * after that, `onClose` when it is closed with nothing done.
 */
export default function UndoSplitDialog({ lotId, lotCode, onUndone, onClose }) {
  const plan = useRequest(`undo-split:${lotId}`, () => api.previewUndoSplit(lotId))
  const [discard, setDiscard] = useState(false)
  const [undoing, setUndoing] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState(null)
  const mounted = useMounted()

  const pieces = plan.data?.pieces ?? []
  const loses = pieces.some((piece) => entered(piece) !== '')
  const leave = done ? onUndone : onClose

  async function undo() {
    setUndoing(true)
    setError('')
    try {
      const result = await api.undoSplit(lotId, { discard_changes: discard })
      if (mounted.current) setDone(result)
    } catch (err) {
      if (mounted.current) setError(err.message)
    } finally {
      if (mounted.current) setUndoing(false)
    }
  }

  const label = `Undo the split of ${lotCode}`
  return (
    <ModalDialog label={label} onClose={leave} wide>
      <HelpScope>
        <h2>{label}</h2>
        {(plan.error || error) && <p className="error">{error || plan.error}</p>}
        {!plan.data && !plan.error && <p className="muted">Loading...</p>}
        {done && (
          <output className="status-line">
            {done.item_code} is one item again, costing {done.total_cost}. Its{' '}
            {done.pieces.length} pieces were deleted.
          </output>
        )}
        {plan.data && !done && (
          <>
            <p>
              {lotCode} becomes one item again, with its code, purchase and its cost of{' '}
              {plan.data.total_cost}. These pieces are deleted:
            </p>
            <table className="stacks">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Description</th>
                  <th>Entered since the split</th>
                </tr>
              </thead>
              <tbody>
                {pieces.map((piece) => (
                  <tr key={piece.item_code}>
                    <td data-label="Item">{piece.item_code}</td>
                    <td data-label="Description">
                      <div className="cell-scroll">{piece.description}</div>
                    </td>
                    <td data-label="Entered since the split">
                      <div className="cell-scroll">{entered(piece) || 'nothing'}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {loses && (
              <label className="row" data-help="undo_split_discard">
                <input
                  type="checkbox"
                  checked={discard}
                  onChange={(event) => setDiscard(event.target.checked)}
                />
                <span>Discard what was entered on the pieces</span>
              </label>
            )}
          </>
        )}
        <div className="row">
          {plan.data && !done && (
            <button disabled={undoing || (loses && !discard)} onClick={undo}>
              {undoing ? 'Undoing...' : 'Undo the split'}
            </button>
          )}
          <button className="link" onClick={leave}>
            {done ? 'Done' : 'Cancel'}
          </button>
        </div>
      </HelpScope>
    </ModalDialog>
  )
}
