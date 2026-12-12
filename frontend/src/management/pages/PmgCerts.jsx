// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../api'
import HelpScope from '../HelpScope'
import {
  bankState,
  changesFor,
  easternDay,
  hasPopulation,
  initialChoices,
  rowKey,
} from '../pmg-certs'
import { date } from '../../shared/format'

/** A count as the owner reads it: 6,012. */
function count(value) {
  return value === null || value === undefined ? '--' : value.toLocaleString()
}

/** "531 at grade, 6,012 higher", or "none recorded". */
function population(atGrade, higher) {
  if (atGrade === null && higher === null) return 'none recorded'
  return `${count(atGrade)} at grade, ${count(higher)} higher`
}

/** "The First NB, Testville, Kentucky", from what is recorded. */
function place(name, town) {
  return [name, town].filter(Boolean).join(', ') || 'none recorded'
}

/** "3 notes" or "1 note". */
function notes(n) {
  return `${n} ${n === 1 ? 'note' : 'notes'}`
}

/**
 * One previewed note: the item, PMG's cert, and a tick for each change the
 * page offers. A bank already recorded as the page has it is not offered.
 */
function PreviewRow({ row, chosen, onChoose }) {
  const bank = bankState(row)
  return (
    <tr>
      <td data-label="Item">
        <span className="whole-id">{row.item_code}</span>
        <div className="cell-scroll">{row.description}</div>
        {row.for_sale && <strong>For sale</strong>}
      </td>
      <td data-label="Cert">
        <span className="whole-id">{row.cert}</span> {row.grade}
      </td>
      <td data-label="Population">
        {hasPopulation(row) ? (
          <label data-help="pmg_certs_population" className="checkbox">
            <input
              type="checkbox"
              aria-label={`Population for ${row.item_code}`}
              checked={chosen.population}
              onChange={(e) => onChoose({ ...chosen, population: e.target.checked })}
            />
            {/* */}
            {population(row.new_pop_at_grade, row.new_pop_higher)}
          </label>
        ) : (
          <span className="muted">PMG gives none</span>
        )}
        <div className="muted">
          Now: {population(row.pop_at_grade, row.pop_higher)}
          {row.pop_as_of ? ` (${date(row.pop_as_of)})` : ''}
        </div>
      </td>
      <td data-label="Bank and town">
        {(bank === 'fill' || bank === 'differs') && (
          <label data-help="pmg_certs_bank" className="checkbox">
            <input
              type="checkbox"
              aria-label={`Bank and town for ${row.item_code}`}
              checked={chosen.bank}
              onChange={(e) => onChoose({ ...chosen, bank: e.target.checked })}
            />
            {/* */}
            {place(row.new_bank_name, row.new_bank_town)}
          </label>
        )}
        {bank === 'differs' && (
          <div className="muted">Now: {place(row.bank_name, row.bank_town)}</div>
        )}
        {bank === 'same' && <span className="muted">Already recorded</span>}
      </td>
    </tr>
  )
}

/**
 * PMG certs: fill notes from the cert pages saved in the owner's browser.
 *
 * Choosing the `pmg-INVOICE-certs.json` file (docs/pmg-submission-results.md)
 * sends it for a preview: each note of the collection a page matches, with
 * its population and, for a National Bank Note, its bank and town -- now,
 * and as the page has them. Nothing is written until Apply, which sends the
 * ticked changes; the server checks each again and writes them all or none.
 *
 * The population is dated the day the file was saved, in Eastern time,
 * which the date box starts on and the owner can correct. A bank change on
 * a note that is for sale is refused with the server's own message, shown
 * in place with "Apply anyway", as Photos does.
 */
export default function PmgCerts() {
  const [preview, setPreview] = useState(null)
  const [choices, setChoices] = useState({})
  const [asOf, setAsOf] = useState('')
  const [fileName, setFileName] = useState('')
  const [error, setError] = useState('')
  const [refusal, setRefusal] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)

  function choose(file) {
    if (!file) return
    setPreview(null)
    setResult(null)
    setError('')
    setRefusal('')
    setAsOf(easternDay(file.lastModified))
    setFileName(file.name)
    setBusy(true)
    api
      .previewPmgCerts(file)
      .then((answer) => {
        setPreview(answer)
        setChoices(initialChoices(answer.rows))
      })
      .catch((err) => setError(err.message))
      .finally(() => setBusy(false))
  }

  const changes = preview ? changesFor(preview.rows, choices) : []

  function apply(acknowledgeForSale) {
    if (busy || changes.length === 0) return
    setBusy(true)
    setError('')
    api
      .applyPmgCerts({
        pop_as_of: asOf,
        changes,
        acknowledge_for_sale: acknowledgeForSale,
      })
      .then((written) => {
        setRefusal('')
        setPreview(null)
        setResult(written)
      })
      .catch((err) => {
        if (err.status === 409 && err.message.startsWith('For sale')) {
          setRefusal(err.message)
          return
        }
        setRefusal('')
        setError(err.message)
      })
      .finally(() => setBusy(false))
  }

  return (
    <HelpScope>
      <h1>PMG certs</h1>
      <p className="muted">
        Fill population, and a National&apos;s bank and town, from the cert pages your
        browser saved for a PMG submission. Nothing is written until you apply.
      </p>
      <div className="filter-grid">
        <label data-help="pmg_certs_file">
          Saved cert pages{/* */}
          <input
            type="file"
            accept=".json,application/json"
            onChange={(e) => {
              choose(e.target.files?.[0])
              // Emptied, so choosing the same file again -- after an Apply,
              // say -- reads it again rather than changing nothing.
              e.target.value = ''
            }}
          />
        </label>
        {preview && (
          <label data-help="pmg_certs_as_of">
            Population as of{/* */}
            <input
              type="date"
              value={asOf}
              required
              onChange={(e) => setAsOf(e.target.value)}
            />
          </label>
        )}
      </div>
      {busy && !preview && <p className="muted">Reading the file...</p>}
      {error && <p className="error">{error}</p>}
      {result && (
        <output className="status-line">
          Wrote the population of {notes(result.populations)} and the bank of{' '}
          {notes(result.banks)}: {result.items.join(', ') || 'nothing'}.
        </output>
      )}
      {preview && (
        <>
          <output className="status-line">
            {fileName}: {notes(preview.pages)} in the file; {notes(preview.rows.length)}{' '}
            of the collection match.
          </output>
          {preview.unmatched.length > 0 && (
            <p className="muted">
              No PMG-graded item holds: {preview.unmatched.join(', ')}.
            </p>
          )}
          {preview.rows.length > 0 && (
            // On a phone each row stacks into a card, a line per labeled cell.
            <table className="table stacks" aria-label="Notes the pages match">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Cert</th>
                  <th>Population</th>
                  <th>Bank and town</th>
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row) => (
                  <PreviewRow
                    key={rowKey(row)}
                    row={row}
                    chosen={choices[rowKey(row)]}
                    onChoose={(next) =>
                      setChoices((prev) => ({ ...prev, [rowKey(row)]: next }))
                    }
                  />
                ))}
              </tbody>
            </table>
          )}
          {refusal ? (
            <div className="for-sale" role="alert">
              {refusal}
              <div className="row">
                <button type="button" onClick={() => apply(true)}>
                  {busy ? 'Applying...' : 'Apply anyway'}
                </button>
                <button type="button" className="link" onClick={() => setRefusal('')}>
                  Leave it
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              disabled={busy || changes.length === 0 || !asOf}
              onClick={() => apply(false)}
            >
              {busy ? 'Applying...' : `Apply ${notes(changes.length)}`}
            </button>
          )}
        </>
      )}
    </HelpScope>
  )
}
