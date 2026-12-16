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
  imagesState,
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
 * A note matched by serial: the tick that records PMG's certificate on it
 * (with PMG as its grading service when it has none), and the grade PMG's
 * maps to, offered unticked to a note with no grade.
 */
function SerialChoices({ row, chosen, onChoose }) {
  return (
    <>
      <div className="muted">Matched by serial {row.serial}</div>
      <label data-help="pmg_certs_record" className="checkbox">
        <input
          type="checkbox"
          aria-label={`Record PMG cert ${row.cert} on ${row.item_code}`}
          checked={chosen.record}
          onChange={(e) => onChoose({ ...chosen, record: e.target.checked })}
        />
        {/* */}
        Record PMG cert {row.cert} on this item
        {row.grading_service ? '' : ', and grading service PMG'}
      </label>
      {row.new_grade && (
        <label data-help="pmg_certs_grade" className="checkbox">
          <input
            type="checkbox"
            aria-label={`Grade for ${row.item_code}`}
            checked={chosen.grade}
            disabled={!chosen.record}
            onChange={(e) => onChoose({ ...chosen, grade: e.target.checked })}
          />
          {/* */}
          Grade {row.new_grade_label}
          {row.new_grade_designation ? ` ${row.new_grade_designation}` : ''}
        </label>
      )}
    </>
  )
}

/** A Front and a Back link to images on PMG's host, each in a new tab. */
function ImageLinks({ front, back }) {
  return (
    <>
      <a href={front} target="_blank" rel="noopener noreferrer">
        Front
      </a>{' '}
      <a href={back} target="_blank" rel="noopener noreferrer">
        Back
      </a>
    </>
  )
}

/**
 * The certificate's image addresses from the page: ticked when it holds
 * none, unticked with its own shown when they differ, "Already recorded"
 * when they are the page's. Only stored; your browser opens the links.
 */
function ImageChoice({ row, chosen, blocked, onChoose }) {
  const state = imagesState(row)
  if (state === 'none') return null
  if (state === 'same') return <div className="muted">Images: already recorded</div>
  return (
    <>
      <label data-help="pmg_certs_images" className="checkbox">
        <input
          type="checkbox"
          aria-label={`Image addresses for ${row.item_code}`}
          checked={chosen.images}
          disabled={blocked}
          onChange={(e) => onChoose({ ...chosen, images: e.target.checked })}
        />
        {/* */}
        Image addresses
      </label>
      <div>
        <ImageLinks front={row.new_image_front_url} back={row.new_image_back_url} />
      </div>
      {state === 'differs' && (
        <div className="muted">
          Now: <ImageLinks front={row.image_front_url} back={row.image_back_url} />
        </div>
      )}
    </>
  )
}

/**
 * One previewed note: the item, PMG's cert, and a tick for each change the
 * page offers. A bank or image addresses already recorded as the page has
 * them are not offered. A note matched by serial has its other changes only
 * with its certificate.
 */
function PreviewRow({ row, chosen, onChoose }) {
  const bank = bankState(row)
  const blocked = row.matched_by === 'serial' && !chosen.record
  return (
    <tr>
      <td data-label="Item">
        <div className="cell-stack">
          <span className="whole-id">{row.item_code}</span>
          <div className="cell-scroll">{row.description}</div>
          {row.for_sale && <strong>For sale</strong>}
        </div>
      </td>
      <td data-label="Cert">
        <div className="cell-stack">
          <span className="whole-id">{row.cert}</span> {row.grade}
          {row.matched_by === 'serial' && (
            <SerialChoices row={row} chosen={chosen} onChoose={onChoose} />
          )}
          <ImageChoice
            row={row}
            chosen={chosen}
            blocked={blocked}
            onChoose={onChoose}
          />
        </div>
      </td>
      <td data-label="Population">
        <div className="cell-stack">
          {hasPopulation(row) ? (
            <label data-help="pmg_certs_population" className="checkbox">
              <input
                type="checkbox"
                aria-label={`Population for ${row.item_code}`}
                checked={chosen.population}
                disabled={blocked}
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
        </div>
      </td>
      <td data-label="Bank and town">
        <div className="cell-stack">
          {(bank === 'fill' || bank === 'differs') && (
            <label data-help="pmg_certs_bank" className="checkbox">
              <input
                type="checkbox"
                aria-label={`Bank and town for ${row.item_code}`}
                checked={chosen.bank}
                disabled={blocked}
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
        </div>
      </td>
    </tr>
  )
}

/**
 * PMG certs: fill notes from the cert pages saved in the owner's browser.
 *
 * Choosing the `pmg-INVOICE-certs.json` file (docs/pmg-submission-results.md)
 * sends it for a preview: each note of the collection a page matches, with
 * its population, its certificate's image addresses and, for a National
 * Bank Note, its bank and town -- now, and as the page has them. Nothing is written until Apply, which sends the
 * ticked changes; the server checks each again. A malformed change, or a
 * bank changed since, writes nothing; otherwise the rest are written
 * together.
 *
 * A page whose certificate no note holds is matched by the note's exact
 * serial, and offers to record the certificate on it; the pages matched by
 * neither are listed with the server's reason. A note matched by serial
 * that changed before Apply is left alone, and the result names it.
 *
 * The population is dated the day the file was saved, in Eastern time,
 * which the date box starts on and the owner can correct. A bank change on
 * a note that is for sale is refused with the server's own message, shown
 * in place with "Apply anyway", as Photos does.
 *
 * Each cell's content is one `cell-stack` block: on a phone a stacked cell
 * is a flex row of its label and its content, and the pieces of a cell
 * left side by side there would run past the card and be cut off.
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
        Fill population, each certificate&apos;s image addresses, and a National&apos;s
        bank and town, from the cert pages your browser saved for a PMG submission, and
        record a certificate (and a grade) on a note found by its serial. Nothing is
        written until you apply.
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
          Recorded the cert of {notes(result.certs)} and the grade of{' '}
          {notes(result.grades)}; wrote the population of {notes(result.populations)},
          the bank of {notes(result.banks)} and the image addresses of{' '}
          {notes(result.images)}: {result.items.join(', ') || 'nothing'}.
        </output>
      )}
      {result?.refused.length > 0 && (
        <ul className="error">
          {result.refused.map((miss) => (
            <li key={`${miss.item_code}:${miss.cert}`}>
              {miss.item_code}, cert {miss.cert}, left alone: {miss.reason}
            </li>
          ))}
        </ul>
      )}
      {preview && (
        <>
          <output className="status-line">
            {fileName}: {notes(preview.pages)} in the file; {notes(preview.rows.length)}{' '}
            of the collection match.
          </output>
          {preview.unmatched.length > 0 && (
            <>
              <p className="muted">
                {notes(preview.unmatched.length)} matched nothing, by cert or by serial:
              </p>
              <ul className="muted">
                {preview.unmatched.map((miss) => (
                  <li key={miss.cert}>
                    <span className="whole-id">{miss.cert}</span>: {miss.reason}
                  </li>
                ))}
              </ul>
            </>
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
