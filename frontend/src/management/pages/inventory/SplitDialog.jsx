// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../api'
import HelpScope from '../../HelpScope'
import ModalDialog from '../../ModalDialog'
import { fromCents, isMoney, toCents } from '../../../shared/cents'
import { fitsKind, isCurrencyKind, sideFor } from '../../../shared/kinds'
import { ReferenceSelect } from '../../../shared/reference'
import { useReference } from '../../../shared/reference-context'
import ForSaleNotice from '../ForSaleNotice'
import { useMounted } from '../../useMounted'

/**
 * Breaking a lot into its pieces (`POST /api/inventory/{id}/split`,
 * `app/splitting.py`): a lot of nine proof sets becomes nine items, each with
 * its own year and description and a share of what the lot cost.
 *
 * **Equal** gives every piece the same share -- nine proof sets, a tube of
 * identical rounds. **By value** divides in proportion to a value typed per
 * piece -- face, melt or a catalog price -- for a set whose half dollar must
 * not carry the cent's cost. The shares shown are this dialog's estimate; the
 * server's allocation, which hands out the odd cents, is the real one and is
 * reported once the split is made.
 *
 * Every piece keeps the lot's seller's title, purchase, listing and
 * classifiers; the lot itself is kept, marked split, so the receipt's item
 * code still leads somewhere. It can be undone until a piece is offered
 * (`UndoSplitDialog`).
 *
 * A piece may be given its own design series -- each quarter of a set of
 * five designs is its own -- and the series' name is then added to the end
 * of its description, so pieces that would otherwise read alike tell
 * themselves apart: "2019-S Proof Set. Lowell". Picking another series
 * replaces the name added; what else was typed is kept.
 */

const MAX_PIECES = 200
const WHOLE = /^\d+$/
const VALUE = /^(\d+(\.\d*)?|\.\d+)$/

let nextKey = 0

/**
 * The year a piece's box starts at: the lot's, when the lot is one year.
 * A lot dated as a range starts blank, since a year sent for a piece is that
 * piece's one year and blank keeps the lot's range.
 */
function startingYear(item) {
  const { year_start: start, year_end: end } = item
  if (start == null) return ''
  if (end != null && Number(end) !== Number(start)) return ''
  return String(start)
}

/**
 * One piece's row before anything is typed: the lot's description and year,
 * one item, no value. `key` is the row's own, so removing a row above it
 * does not move what was typed into another.
 */
const blankRow = (item) => {
  nextKey += 1
  return {
    key: nextKey,
    description: item.description ?? '',
    year: startingYear(item),
    series: '',
    count: '1',
    value: '',
  }
}

/**
 * `description` with the series name `was` taken off its end and `now`
 * put there, as a sentence of its own: "US Proof Set" and "Lowell" give
 * "US Proof Set. Lowell". Only a name this dialog added is taken off --
 * one at the very end, after ". " or alone -- so a description typed over
 * keeps every word typed.
 */
function withSeries(description, was, now) {
  let base = description.trim()
  if (was) {
    if (base === was) base = ''
    else if (base.endsWith(`. ${was}`)) base = base.slice(0, -(was.length + 2))
  }
  if (!now) return base
  let stem = base
  while (stem.endsWith('.')) stem = stem.slice(0, -1)
  return stem ? `${stem}. ${now}` : now
}

/** Rows to start from: one per piece the lot says it holds, at least two. */
function startingRows(item) {
  const count = Math.min(Math.max(Number(item.piece_count) || 0, 2), MAX_PIECES)
  return Array.from({ length: count }, () => blankRow(item))
}

/**
 * Each row's estimated share of the item cost, in cents, or null where it
 * cannot be worked out yet. Floors each share, as the server's allocation
 * does before handing out the remainder.
 */
function shares(rows, mode, itemCost) {
  if (!isMoney(itemCost ?? '')) return rows.map(() => null)
  const weights = rows.map((row) => {
    if (!WHOLE.test(row.count) || Number(row.count) < 1) return null
    if (mode === 'equal') return Number(row.count)
    return VALUE.test(row.value.trim()) ? Number(row.value) * Number(row.count) : null
  })
  const sum = weights.reduce((total, w) => total + (w ?? 0), 0)
  if (weights.includes(null) || sum <= 0) return rows.map(() => null)
  const cents = toCents(itemCost)
  return weights.map((w) => Math.floor((cents * w) / sum))
}

/** What is wrong with the rows, or '' when they can be sent. */
function problems(rows, mode) {
  if (rows.length < 2) return 'A lot splits into at least two pieces.'
  if (rows.some((row) => !WHOLE.test(row.count) || Number(row.count) < 1)) {
    return 'Every piece holds at least one item: Pieces must be a whole number.'
  }
  if (
    rows.some((row) => row.year.trim() !== '' && !/^-?\d{1,4}$/.test(row.year.trim()))
  ) {
    return 'A year is a whole number, like 1980, or blank to keep the lot’s.'
  }
  if (mode === 'relative' && rows.some((row) => !VALUE.test(row.value.trim()))) {
    return 'Dividing by value needs a value for every piece, like 0.50.'
  }
  return ''
}

/**
 * The dialog that splits `item` into pieces, a row per piece.
 *
 * The button is held back while a row cannot be sent, and, for a lot that
 * is listed for sale, until ending that offer is acknowledged. `onSplit`
 * gets the server's result, the pieces and their real shares; a refusal
 * keeps the dialog open as typed, and `onClose` leaves the lot whole.
 */
export default function SplitDialog({ item, onSplit, onClose }) {
  const [mode, setMode] = useState('equal')
  const [rows, setRows] = useState(() => startingRows(item))
  // The Pieces box as typed. The rows follow it only once the number is
  // finished -- the box is left, or Enter pressed: on the way from 9 to 12
  // it reads 1, and rows dropped for that moment would take what was typed
  // in them.
  const [countText, setCountText] = useState(() => String(rows.length))
  const [acknowledged, setAcknowledged] = useState(false)
  const [error, setError] = useState('')
  const [splitting, setSplitting] = useState(false)

  // Guards the continuation once the request settles: Cancel or Escape can
  // unmount the dialog meanwhile.
  const mounted = useMounted()

  // Only a listing can be acknowledged; an order refuses the split outright,
  // and the server says so.
  const listed = (item.sale_state ?? []).filter((use) => use.kind === 'listing')
  // A note's year is its series year: its pieces are asked for none.
  const dated = !isCurrencyKind(item.item_kind)
  const estimate = shares(rows, mode, item.item_cost)
  const seriesValues = useReference('series', { includeRetired: true })
  /** A series' name as the description shows it: its label, or its code. */
  const seriesName = (code) =>
    code ? ((seriesValues ?? []).find((e) => e.code === code)?.label ?? code) : ''

  /** Make the rows as many as the Pieces box says, if it holds a number. */
  function resizeRows() {
    if (!WHOLE.test(countText)) return
    const count = Math.min(Number(countText), MAX_PIECES)
    setRows((current) =>
      count <= current.length
        ? current.slice(0, Math.max(count, 0))
        : [
            ...current,
            ...Array.from({ length: count - current.length }, () => blankRow(item)),
          ],
    )
  }

  const setCell = (index, key) => (e) => {
    const text = e.target.value
    setRows((current) =>
      current.map((row, at) => (at === index ? { ...row, [key]: text } : row)),
    )
  }

  /** Give row `index` the series picked, its name replacing the one added. */
  const setSeries = (index) => (e) => {
    const code = e.target.value
    setRows((current) =>
      current.map((row, at) =>
        at === index
          ? {
              ...row,
              series: code,
              description: withSeries(
                row.description,
                seriesName(row.series),
                seriesName(code),
              ),
            }
          : row,
      ),
    )
  }

  const problem = problems(rows, mode)
  const canSplit = !splitting && problem === '' && (listed.length === 0 || acknowledged)

  async function split() {
    setSplitting(true)
    setError('')
    // The seller's words stay the seller's: every piece came out of the one
    // listing, so each carries the lot's title. What a piece *is* goes in its
    // description.
    const title = item.source_title || item.description || item.item_code
    const payload = {
      mode,
      pieces: rows.map((row) => ({
        source_title: title,
        piece_count: Number(row.count),
        ...(row.description.trim() !== '' && { description: row.description.trim() }),
        ...(dated && row.year.trim() !== '' && { year_start: Number(row.year) }),
        ...(row.series !== '' && { series: row.series }),
        ...(mode === 'relative' && { relative_value: row.value.trim() }),
      })),
      ...(acknowledged && { acknowledge_for_sale: true }),
    }
    try {
      const result = await api.splitItem(item.id, payload)
      if (!mounted.current) return
      onSplit(result)
    } catch (err) {
      if (!mounted.current) return
      setError(err.message)
      setSplitting(false)
    }
  }

  const label = `Split ${item.item_code} into pieces`
  return (
    <ModalDialog label={label} onClose={onClose} wide>
      <HelpScope>
        <h2>{label}</h2>
        <p className="muted">
          Each piece becomes an item of its own, with a share of the lot&apos;s cost.
          The lot is retired: its record is kept, but it is no longer counted, found by
          a search or able to be offered for sale.
        </p>
        <p>
          <strong>Split only if {item.item_code} will not be sold whole.</strong> You
          can undo it only until a piece is offered for sale, and undoing deletes the
          pieces.
        </p>
        {error && <p className="error">{error}</p>}
        <ForSaleNotice
          uses={listed}
          checked={acknowledged}
          onChange={setAcknowledged}
          action="End the offer and split it"
        />
        <div className="filter-grid">
          <label data-help="split_pieces">
            <span>Pieces</span>
            <input
              type="number"
              min="2"
              max={MAX_PIECES}
              value={countText}
              onChange={(e) => setCountText(e.target.value)}
              onBlur={resizeRows}
              onKeyDown={(e) => {
                if (e.key === 'Enter') resizeRows()
              }}
            />
          </label>
          <label data-help="split_mode">
            <span>Divide the cost</span>
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="equal">Equally</option>
              <option value="relative">By value</option>
            </select>
          </label>
        </div>
        {/* On a phone each row stacks into a card, a line per labeled cell. */}
        <table className="table stacks split-rows">
          <thead>
            <tr>
              <th>#</th>
              <th>Description</th>
              {dated && <th>Year</th>}
              <th>Series</th>
              <th>Items</th>
              {mode === 'relative' && <th>Value of one</th>}
              <th>Cost, about</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.key}>
                <td data-label="#">{index + 1}</td>
                <td data-help="split_description" data-label="Description">
                  <input
                    aria-label={`Description of piece ${index + 1}`}
                    value={row.description}
                    onChange={setCell(index, 'description')}
                  />
                </td>
                {dated && (
                  <td data-help="split_year" data-label="Year">
                    <input
                      aria-label={`Year of piece ${index + 1}`}
                      inputMode="numeric"
                      size={6}
                      value={row.year}
                      onChange={setCell(index, 'year')}
                    />
                  </td>
                )}
                <td
                  className="split-series"
                  data-help="split_series"
                  data-label="Series"
                >
                  <ReferenceSelect
                    table="series"
                    label={`Series of piece ${index + 1}`}
                    value={row.series}
                    onChange={setSeries(index)}
                    // Offered for the lot's kind, and one added here is
                    // marked for it, as the item editor's picker does.
                    filter={(entry) => fitsKind(entry, item.item_kind)}
                    addFields={{ applies_to: sideFor(item.item_kind) }}
                  />
                </td>
                <td data-help="split_items" data-label="Items">
                  <input
                    aria-label={`Items in piece ${index + 1}`}
                    inputMode="numeric"
                    size={4}
                    value={row.count}
                    onChange={setCell(index, 'count')}
                  />
                </td>
                {mode === 'relative' && (
                  <td data-help="split_value" data-label="Value of one">
                    <input
                      aria-label={`Value of piece ${index + 1}`}
                      inputMode="decimal"
                      size={8}
                      value={row.value}
                      onChange={setCell(index, 'value')}
                    />
                  </td>
                )}
                <td data-label="Cost, about">
                  {estimate[index] === null ? '--' : fromCents(estimate[index])}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted">
          The lot cost {item.item_cost ?? '--'} plus {item.shipping_cost ?? '0.00'}{' '}
          shipping; shipping is divided the same way.
        </p>
        {problem && <p className="error">{problem}</p>}
        <div className="row">
          <button disabled={!canSplit} onClick={split}>
            {splitting ? 'Splitting...' : `Split into ${rows.length} pieces`}
          </button>
          <button className="link" onClick={onClose}>
            Cancel
          </button>
        </div>
      </HelpScope>
    </ModalDialog>
  )
}
