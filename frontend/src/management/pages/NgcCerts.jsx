// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../api'
import HelpScope from '../HelpScope'
import {
  changesFor,
  initialChoices,
  ngcImagesState,
  populationState,
  priceState,
  readDay,
  rechooseUndated,
  rowKey,
} from '../ngc-certs'
import { easternDay } from '../pmg-certs'
import { date } from '../../shared/format'

/** A count as the owner reads it: 6,012. */
function count(value) {
  return value === null || value === undefined ? '--' : value.toLocaleString()
}

/** "531 at grade, 6,012 higher", "531 at grade", or "none recorded". */
function population(atGrade, higher) {
  if (atGrade === null || atGrade === undefined) return 'none recorded'
  if (higher === null || higher === undefined) return `${count(atGrade)} at grade`
  return `${count(atGrade)} at grade, ${count(higher)} higher`
}

/** "$40.00", or "none recorded". */
function dollars(value) {
  if (value === null || value === undefined) return 'none recorded'
  return `$${Number(value).toLocaleString('en-US', { minimumFractionDigits: 2 })}`
}

/** " (Dec 21, 2026)" for a reading's day; empty without one. */
function on(day) {
  return day ? ` (${date(day)})` : ''
}

/** "3 certificates" or "1 certificate". */
function certs(n) {
  return `${n} ${n === 1 ? 'certificate' : 'certificates'}`
}

/** An Obverse and a Reverse link to photographs on NGC's host, in a new tab. */
function ImageLinks({ front, back }) {
  return (
    <>
      <a href={front} target="_blank" rel="noopener noreferrer">
        Obverse
      </a>{' '}
      <a href={back} target="_blank" rel="noopener noreferrer">
        Reverse
      </a>
    </>
  )
}

/**
 * A tick for one reading the page offers, with what is recorded now under
 * it; "Already recorded" when it is the page's, `none` when there is none.
 */
function Reading({ state, help, label, offered, now, chosen, onChoose, none }) {
  if (state === 'none') return <span className="muted">{none}</span>
  if (state === 'same') return <span className="muted">Already recorded</span>
  return (
    <>
      <label data-help={help} className="checkbox">
        <input
          type="checkbox"
          aria-label={label}
          checked={chosen}
          onChange={(e) => onChoose(e.target.checked)}
        />
        {/* */}
        {offered}
      </label>
      <div className="muted">
        Now: {now}
        {state === 'older' ? ' -- read after this page' : ''}
        {state === 'typed' ? ' -- typed by hand, kept unless ticked' : ''}
      </div>
    </>
  )
}

/** NGC's grade beside the one recorded, and whether they disagree. */
function GradeCell({ row }) {
  if (!row.found) return <strong>Not found at NGC</strong>
  return (
    <div className="cell-stack">
      <span>NGC: {row.grade}</span>
      <span className="muted">Recorded: {row.recorded_grade ?? 'none'}</span>
      {row.grade_agrees === false && <strong>Grades differ</strong>}
    </div>
  )
}

/** One previewed certificate: the coin, NGC's grade, and a tick per reading. */
function PreviewRow({ row, chosen, onChoose, undatedDay }) {
  const pop = populationState(row, undatedDay)
  const price = priceState(row, undatedDay)
  const images = ngcImagesState(row)
  const day = readDay(row, undatedDay)
  const choose = (key) => (value) => onChoose({ ...chosen, [key]: value })
  return (
    <tr>
      <td data-label="Item">
        <div className="cell-stack">
          <span className="whole-id">{row.item_code}</span>{' '}
          <span className="whole-id">{row.cert}</span>
          {row.holders > 1 && (
            <strong>{row.holders} items hold this certificate</strong>
          )}
          <div className="cell-scroll">{row.description}</div>
          {row.found && (
            <div className="cell-scroll muted">NGC: {row.ngc_description}</div>
          )}
          <span className="muted">
            {row.file}
            {day ? `, read ${date(day)}` : ''}
          </span>
        </div>
      </td>
      <td data-label="Grade">
        <GradeCell row={row} />
      </td>
      <td data-label="Population">
        <div className="cell-stack">
          <Reading
            state={pop}
            help="ngc_certs_population"
            label={`Population for ${row.item_code}`}
            offered={population(row.new_pop_at_grade, row.new_pop_higher)}
            now={`${population(row.pop_at_grade, row.pop_higher)}${on(row.pop_as_of)}`}
            chosen={chosen.population}
            onChoose={choose('population')}
            none={row.found ? 'NGC gives none' : ''}
          />
        </div>
      </td>
      <td data-label="Price guide">
        <div className="cell-stack">
          <Reading
            state={price}
            help="ngc_certs_price_guide"
            label={`Price guide for ${row.item_code}`}
            offered={row.new_price_guide_text}
            now={`${dollars(row.price_guide)}${on(row.price_guide_as_of)}`}
            chosen={chosen.price}
            onChoose={choose('price')}
            none={row.found ? row.new_price_guide_text || 'NGC gives none' : ''}
          />
        </div>
      </td>
      <td data-label="Images">
        <div className="cell-stack">
          {images === 'none' && row.found && (
            <span className="muted">NGC links none</span>
          )}
          {images === 'same' && <span className="muted">Already recorded</span>}
          {(images === 'fill' || images === 'differs') && (
            <>
              <label data-help="ngc_certs_images" className="checkbox">
                <input
                  type="checkbox"
                  aria-label={`Image addresses for ${row.item_code}`}
                  checked={chosen.images}
                  onChange={(e) => choose('images')(e.target.checked)}
                />
                {/* */}
                Image addresses
              </label>
              <div>
                <ImageLinks
                  front={row.new_image_front_url}
                  back={row.new_image_back_url}
                />
              </div>
              {images === 'differs' && (
                <div className="muted">
                  Now:{' '}
                  <ImageLinks front={row.image_front_url} back={row.image_back_url} />
                </div>
              )}
            </>
          )}
        </div>
      </td>
    </tr>
  )
}

/** The day a file was saved, by its name, for the files chosen. */
function savedDays(files) {
  return Object.fromEntries(
    files.map((file) => [file.name, easternDay(file.lastModified)]),
  )
}

/** The earliest day a file holding an undated page was saved; empty if none. */
function undatedStart(rows, days) {
  const undated = rows
    .filter((row) => row.found && !row.read)
    .map((row) => days[row.file])
  return undated.filter(Boolean).sort()[0] ?? ''
}

/** A list of certificates under a line saying what they are, when there are any. */
function CertList({ items, says }) {
  if (items.length === 0) return null
  return (
    <details>
      <summary>
        {certs(items.length)} {says}
      </summary>
      <ul className="muted">
        {items.map((miss) => (
          <li key={`${miss.item_code ?? ''}:${miss.cert}`}>
            <span className="whole-id">{miss.cert}</span>
            {miss.item_code ? ` (${miss.item_code})` : ''}
          </li>
        ))}
      </ul>
    </details>
  )
}

/**
 * NGC certs: fill the collection's NGC certificates from the cert-lookup
 * pages saved in the owner's browser (docs/ngc-cert-pages.md).
 *
 * Choosing one or more saved files sends them for a preview: each NGC
 * certificate of the collection a page names -- of several records of one,
 * the one read latest -- with NGC's description and grade beside the
 * item's, its population, price guide and photographs' addresses now and
 * as the page has them. A grade that differs is flagged and never changed:
 * the owner settles it in the item editor. The certificates on one side
 * only, and the records no certificate was read from, are listed.
 *
 * Nothing is written until Apply, which sends the ticked changes, each with
 * the day its page was read. A page saved with no day takes the day given
 * under "Undated pages read on", which starts on the day the earliest file
 * holding one was saved, in Eastern time. A malformed change, or a price
 * guide or addresses changed since, writes nothing.
 *
 * Each cell's content is one `cell-stack` block, so a stacked row on a
 * phone keeps each cell within its card.
 */
export default function NgcCerts() {
  const [preview, setPreview] = useState(null)
  const [choices, setChoices] = useState({})
  const [undatedDay, setUndatedDay] = useState('')
  const [names, setNames] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)

  function choose(fileList) {
    const files = [...(fileList ?? [])]
    if (files.length === 0) return
    setPreview(null)
    setResult(null)
    setError('')
    setNames(files.map((file) => file.name).join(', '))
    setBusy(true)
    api
      .previewNgcCerts(files)
      .then((answer) => {
        const start = undatedStart(answer.rows, savedDays(files))
        setUndatedDay(start)
        setPreview(answer)
        setChoices(initialChoices(answer.rows, start))
      })
      .catch((err) => setError(err.message))
      .finally(() => setBusy(false))
  }

  const changes = preview ? changesFor(preview.rows, choices, undatedDay) : []
  const undated = preview ? preview.rows.some((row) => row.found && !row.read) : false

  function apply() {
    if (busy || changes.length === 0) return
    setBusy(true)
    setError('')
    api
      .applyNgcCerts({ changes })
      .then((written) => {
        setPreview(null)
        setResult(written)
      })
      .catch((err) => setError(err.message))
      .finally(() => setBusy(false))
  }

  return (
    <HelpScope>
      <h1>NGC certs</h1>
      <p className="muted">
        Fill each NGC certificate&apos;s population, price guide and photograph
        addresses from the cert pages your browser saved, and see where NGC&apos;s grade
        differs from the one recorded. Nothing is written until you apply, and no grade
        is changed.
      </p>
      <div className="filter-grid">
        <label data-help="ngc_certs_files">
          Saved cert pages{/* */}
          <input
            type="file"
            multiple
            accept=".json,application/json"
            onChange={(e) => {
              choose(e.target.files)
              // Emptied, so choosing the same files again reads them again.
              e.target.value = ''
            }}
          />
        </label>
        {undated && (
          <label data-help="ngc_certs_undated">
            Undated pages read on{/* */}
            <input
              type="date"
              value={undatedDay}
              required
              onChange={(e) => {
                const day = e.target.value
                setUndatedDay(day)
                setChoices((prev) => rechooseUndated(preview.rows, prev, day))
              }}
            />
          </label>
        )}
      </div>
      {busy && !preview && <p className="muted">Reading the files...</p>}
      {error && <p className="error">{error}</p>}
      {result && (
        <output className="status-line">
          Wrote the population of {certs(result.populations)}, the price guide of{' '}
          {certs(result.price_guides)} and the image addresses of {certs(result.images)}
          : {result.items.join(', ') || 'nothing new'}.
        </output>
      )}
      {preview && (
        <>
          <output className="status-line">
            {names}: {preview.records} records, {certs(preview.pages)} read;{' '}
            {certs(preview.rows.length)} of the collection match.
          </output>
          <CertList
            items={preview.not_in_collection}
            says="in the files are not in the collection"
          />
          <CertList
            items={preview.not_in_files}
            says="of the collection are not in the files"
          />
          {preview.skipped.length > 0 && (
            <details>
              <summary>{preview.skipped.length} records held no certificate</summary>
              <ul className="muted">
                {preview.skipped.map((miss) => (
                  <li key={`${miss.file}:${miss.record}`}>
                    {miss.file}, record {miss.record}: {miss.reason}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {preview.rows.length > 0 && (
            // On a phone each row stacks into a card, a line per labeled cell.
            <table className="table stacks" aria-label="Certificates the pages match">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Grade</th>
                  <th>Population</th>
                  <th>Price guide</th>
                  <th>Images</th>
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row) => (
                  <PreviewRow
                    key={rowKey(row)}
                    row={row}
                    chosen={choices[rowKey(row)]}
                    undatedDay={undatedDay}
                    onChoose={(next) =>
                      setChoices((prev) => ({ ...prev, [rowKey(row)]: next }))
                    }
                  />
                ))}
              </tbody>
            </table>
          )}
          <button
            type="button"
            disabled={busy || changes.length === 0 || (undated && !undatedDay)}
            onClick={apply}
          >
            {busy ? 'Applying...' : `Apply ${certs(changes.length)}`}
          </button>
        </>
      )}
    </HelpScope>
  )
}
