// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api'
import { useRequest } from '../../../shared/useRequest'
import { useReference } from '../../../shared/reference-context'

//: The currency set forms the application ships, as `set_form` codes and
//: their labels: shown only until the server's list arrives, which carries
//: any form added or renamed since.
const FORMS = [
  ['matched_serial_set', 'Matched Serial Set'],
  ['consecutive_run', 'Sequential Currency'],
  ['currency_set', 'Currency Set'],
]

/** The currency set forms as [code, label], from the server's list when loaded. */
function currencyForms(setForms) {
  const loaded = (setForms ?? [])
    .filter((entry) => entry.extra?.for_kind === 'currency')
    .map((entry) => [entry.code, entry.label])
  return loaded.length > 0 ? loaded : FORMS
}

/** Item codes as a person types them: split on commas and spaces. */
function codesOf(text) {
  return text
    .split(/[\s,]+/)
    .map((code) => code.trim())
    .filter(Boolean)
}

/** Dollars and cents, as the editor writes money. */
function money(value) {
  return Number(value).toFixed(2)
}

/** Where a note was printed: its Federal Reserve district, or its facility. */
function where(member) {
  return [member.fed_district, member.printing_facility].filter(Boolean).join(' / ')
}

/**
 * `cents` divided into `count` whole-cent shares, the first ones a cent larger,
 * as the server's own even share does.
 */
function evenShares(cents, count) {
  const base = Math.floor(cents / count)
  return Array.from(
    { length: count },
    (_, i) => base + (i < cents - base * count ? 1 : 0),
  )
}

/**
 * Share a price across the notes of one purchase: each starts at an even share
 * and can be changed for the note's quality, as long as they still add up to
 * what the notes cost together (`POST /api/item-sets/{id}/prices`).
 */
function SharePrice({ setId, members, onDone, onCancel }) {
  const totalCents = Math.round(
    members.reduce((sum, m) => sum + Number(m.item_cost) * 100, 0),
  )
  const [costs, setCosts] = useState(() =>
    evenShares(totalCents, members.length).map((cents) => (cents / 100).toFixed(2)),
  )
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const givenCents = Math.round(
    costs.reduce((sum, c) => sum + (Number(c) || 0) * 100, 0),
  )
  const balanced = givenCents === totalCents

  function save() {
    setSaving(true)
    setError('')
    api
      .shareItemSetPrice(setId, {
        item_ids: members.map((m) => m.id),
        prices: members.map((m, i) => ({ item_id: m.id, item_cost: money(costs[i]) })),
      })
      .then(onDone)
      .catch((err) => setError(err.message))
      .finally(() => setSaving(false))
  }

  return (
    <div className="item-set-share">
      <p className="muted">
        These notes cost {money(totalCents / 100)} together. Change a note&apos;s share
        for its quality; shipping follows in proportion.
      </p>
      <table>
        <tbody>
          {members.map((m, i) => (
            <tr key={m.id}>
              <td className="mono">{m.item_code}</td>
              <td className="mono">{m.serial_number ?? ''}</td>
              <td>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  aria-label={`Cost of ${m.item_code}`}
                  value={costs[i]}
                  onChange={(e) =>
                    setCosts((list) =>
                      list.map((c, j) => (j === i ? e.target.value : c)),
                    )
                  }
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!balanced && (
        <p className="error">
          The shares add up to {money(givenCents / 100)}; they must add up to{' '}
          {money(totalCents / 100)}.
        </p>
      )}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button type="button" disabled={!balanced || saving} onClick={save}>
          Save shares
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}

/**
 * A note's currency set: the matched serial set or sequential run it is kept
 * in, and every note in it (docs/specs/currency-set-design.md).
 *
 * A set only groups, so each note keeps its own price, label and facts. Here a
 * note is put in a set -- a new one, or the set of another note named by its
 * item code -- or taken out; more notes are added by item code; and a price is
 * shared across the notes of one purchase. Every change is saved at once
 * through the set API, not with the editor's Save; `onChanged` tells the
 * editor, since sharing a price changes this note's own cost.
 */
export default function ItemSetPanel({ item, onChanged }) {
  const found = useRequest(`item-set:${item.id}`, () => api.getItemSetOf(item.id))
  const forms = currencyForms(useReference('set_form'))
  const [form, setForm] = useState(FORMS[0][0])
  const [codes, setCodes] = useState('')
  const [joinCode, setJoinCode] = useState('')
  const [sharing, setSharing] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const itemSet = found.data

  function act(promise, { priced = false } = {}) {
    setBusy(true)
    setError('')
    return promise
      .then(() => {
        setCodes('')
        setJoinCode('')
        setSharing(null)
        found.reload()
        if (priced) onChanged?.()
      })
      .catch((err) => setError(err.message))
      .finally(() => setBusy(false))
  }

  // A price is shared within one purchase, so the notes are grouped by it.
  const byPurchase = new Map()
  for (const member of itemSet?.members ?? []) {
    const key = member.purchase_order_id ?? 'none'
    byPurchase.set(key, [...(byPurchase.get(key) ?? []), member])
  }

  return (
    <div className="field item-set-panel" data-help="item_set">
      <span>Set</span>
      <div>
        {found.busy && !itemSet && <p className="muted">Loading...</p>}
        {found.error && <p className="error">{found.error}</p>}
        {!found.busy && !found.error && !itemSet && (
          <>
            <p className="muted">Not in a set.</p>
            <div className="row">
              <label>
                Start a{' '}
                <select value={form} onChange={(e) => setForm(e.target.value)}>
                  {forms.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                with notes{' '}
                <input
                  placeholder="item codes"
                  value={codes}
                  onChange={(e) => setCodes(e.target.value)}
                />
              </label>
              <button
                type="button"
                disabled={busy || codesOf(codes).length === 0}
                onClick={() =>
                  act(
                    api.createItemSet({
                      set_form: form,
                      item_ids: [item.id],
                      item_codes: codesOf(codes),
                    }),
                  )
                }
              >
                Start set
              </button>
            </div>
            <div className="row">
              <label>
                or join the set of{' '}
                <input
                  placeholder="item code"
                  value={joinCode}
                  onChange={(e) => setJoinCode(e.target.value)}
                />
              </label>
              <button
                type="button"
                disabled={busy || !joinCode.trim()}
                onClick={() => act(api.joinItemSet(item.id, joinCode.trim()))}
              >
                Join
              </button>
            </div>
          </>
        )}
        {itemSet && (
          <>
            <p>
              {itemSet.set_form_label}
              {itemSet.name ? ` -- ${itemSet.name}` : ''}, {itemSet.members.length}{' '}
              notes
            </p>
            <ul className="item-set-members">
              {itemSet.members.map((m) => (
                <li key={m.id}>
                  {m.id === item.id ? (
                    <span className="mono">{m.item_code}</span>
                  ) : (
                    <Link
                      className="mono"
                      to={`/inventory/currency?item=${m.item_code}`}
                    >
                      {m.item_code}
                    </Link>
                  )}{' '}
                  <span className="mono">{m.serial_number ?? 'no serial'}</span>
                  {where(m) ? ` (${where(m)})` : ''} -- {money(m.item_cost)}
                  {m.order_number ? `, order ${m.order_number}` : ''}
                </li>
              ))}
            </ul>
            {sharing ? (
              <SharePrice
                setId={itemSet.id}
                members={sharing}
                onCancel={() => setSharing(null)}
                onDone={() => act(Promise.resolve(), { priced: true })}
              />
            ) : (
              <div className="row">
                {[...byPurchase.entries()]
                  .filter(([key, list]) => key !== 'none' && list.length > 1)
                  .map(([key, list]) => (
                    <button key={key} type="button" onClick={() => setSharing(list)}>
                      Share price
                      {byPurchase.size > 1 && list[0].order_number
                        ? ` (order ${list[0].order_number})`
                        : ''}
                      ...
                    </button>
                  ))}
                <label>
                  Add notes{' '}
                  <input
                    placeholder="item codes"
                    value={codes}
                    onChange={(e) => setCodes(e.target.value)}
                  />
                </label>
                <button
                  type="button"
                  disabled={busy || codesOf(codes).length === 0}
                  onClick={() =>
                    act(api.addItemSetMembers(itemSet.id, [], codesOf(codes)))
                  }
                >
                  Add
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => act(api.removeItemSetMember(itemSet.id, item.id))}
                >
                  Leave set
                </button>
              </div>
            )}
          </>
        )}
        {error && <p className="error">{error}</p>}
      </div>
    </div>
  )
}
