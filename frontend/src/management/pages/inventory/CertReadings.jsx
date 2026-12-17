// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { useMounted } from '../../useMounted'
import { todayLocal } from '../../../shared/format'
import { draftFrom } from './readingKinds'

/**
 * One reading off the grading service's cert page (`readingKinds.js`), for
 * each of the item's certificates: its figures, the day they were read, and
 * a Save of the row's own.
 *
 * One row for each certificate number in the form (`certNumbers`), saved or
 * not. A saved certificate's row saves at once through `onSave(number, body)`,
 * apart from the editor's Save -- a reading is the certificate's, not a field
 * of the item. A certificate typed but not yet saved has no record to hold
 * one until the item's Save makes it, so its row is kept in `pendingRef` and
 * the editor records it right after (`readingsToSave`).
 *
 * `columns` gives each figure its heading, what its box is called and its
 * keyboard; `asOfLabel` is what the date box is called. `renderUnder` adds to
 * the cell of a saved certificate's number.
 */
export default function CertReadings({
  reading,
  legend,
  help,
  columns,
  asOfLabel,
  saveLabel,
  certifications,
  certNumbers,
  pendingRef,
  onSave,
  renderUnder,
}) {
  const savedBy = Object.fromEntries(certifications.map((c) => [c.cert_number, c]))
  const numbers = [...new Set(certNumbers ?? certifications.map((c) => c.cert_number))]
  const [drafts, setDrafts] = useState({})
  const [notes, setNotes] = useState({})
  const mounted = useMounted()

  if (numbers.length === 0) return null

  const draftOf = (number) => drafts[number] ?? draftFrom(reading, savedBy[number])
  const note = (number, text) => setNotes((current) => ({ ...current, [number]: text }))

  // A figure typed into a row with no date dates it today: a figure without
  // its date cannot be trusted later. A row not yet saved is kept for the
  // editor's Save as it is typed.
  const set = (number, key) => (e) => {
    const value = e.target.value
    const draft = { ...draftOf(number), [key]: value }
    if (key !== reading.asOf && value.trim() !== '' && draft[reading.asOf] === '') {
      draft[reading.asOf] = todayLocal()
    }
    setDrafts((current) => ({ ...current, [number]: draft }))
    if (!savedBy[number] && pendingRef) {
      pendingRef.current = { ...pendingRef.current, [number]: draft }
    }
  }

  async function save(number) {
    const draft = draftOf(number)
    const wrong = reading.wrong(draft)
    if (wrong) {
      note(number, wrong)
      return
    }
    note(number, 'Saving...')
    try {
      await onSave(number, reading.bodyOf(draft))
      if (mounted.current) note(number, 'Saved')
    } catch (err) {
      if (mounted.current) note(number, err.message)
    }
  }

  return (
    <fieldset data-help={help}>
      <legend>{legend}</legend>
      <table className="stacks cert-readings">
        <thead>
          <tr>
            <th>Certificate</th>
            {columns.map((column) => (
              <th key={column.key}>{column.heading}</th>
            ))}
            <th>As of</th>
            <th>Save</th>
          </tr>
        </thead>
        <tbody>
          {numbers.map((number) => {
            const draft = draftOf(number)
            return (
              <tr key={number}>
                <td className="mono" data-label="Certificate">
                  {number}
                  {renderUnder?.(savedBy[number])}
                </td>
                {columns.map((column) => (
                  <td key={column.key} data-label={column.heading}>
                    <input
                      inputMode={column.inputMode}
                      size={7}
                      aria-label={`${column.heading} for ${number}`}
                      value={draft[column.key]}
                      onChange={set(number, column.key)}
                    />
                  </td>
                ))}
                <td data-label="As of">
                  <input
                    type="date"
                    aria-label={`${asOfLabel} for ${number}`}
                    value={draft[reading.asOf]}
                    onChange={set(number, reading.asOf)}
                  />
                </td>
                <td data-label="Save">
                  {savedBy[number] ? (
                    <>
                      <button type="button" onClick={() => save(number)}>
                        {saveLabel}
                      </button>{' '}
                      {notes[number] && (
                        <output className="muted" role="status">
                          {notes[number]}
                        </output>
                      )}
                    </>
                  ) : (
                    <span className="muted">Saved with the item</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </fieldset>
  )
}
