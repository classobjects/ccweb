// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../api'
import { useMounted } from '../../useMounted'
import { todayLocal } from '../../../shared/format'

/** A count as the form holds it: '' for none. */
const shown = (value) => (value === null || value === undefined ? '' : String(value))

/** A row's draft as the API takes it: blanks as null, counts as numbers. */
function bodyOf(draft) {
  const count = (text) => (text.trim() === '' ? null : Number(text.trim()))
  return {
    pop_at_grade: count(draft.pop_at_grade),
    pop_higher: count(draft.pop_higher),
    pop_as_of: draft.pop_as_of === '' ? null : draft.pop_as_of,
  }
}

/** Whether a count box holds something other than a whole number of 0 or more. */
const badCount = (text) => text.trim() !== '' && !/^\d+$/.test(text.trim())

/**
 * Each saved certificate's population, as read off the grading service's cert
 * page: how many it has graded at this grade, how many higher, and when. Each
 * row saves at once, on its own, apart from the editor's Save -- the counts
 * are the certificate's, not a field of the item, and saving them leaves the
 * item as it was. A certificate typed above but not yet saved has no row.
 */
export default function CertPopulation({ itemId, certifications }) {
  const [drafts, setDrafts] = useState(() =>
    Object.fromEntries(
      certifications.map((cert) => [
        cert.cert_number,
        {
          pop_at_grade: shown(cert.pop_at_grade),
          pop_higher: shown(cert.pop_higher),
          pop_as_of: cert.pop_as_of ?? '',
        },
      ]),
    ),
  )
  const [notes, setNotes] = useState({})
  const mounted = useMounted()

  if (certifications.length === 0) return null

  const draftOf = (number) =>
    drafts[number] ?? { pop_at_grade: '', pop_higher: '', pop_as_of: '' }

  // A count typed into a row with no date dates it today: a count without
  // its date cannot be trusted later.
  const set = (number, key) => (e) => {
    const value = e.target.value
    setDrafts((current) => {
      const draft = { ...(current[number] ?? draftOf(number)), [key]: value }
      if (key !== 'pop_as_of' && value.trim() !== '' && draft.pop_as_of === '') {
        draft.pop_as_of = todayLocal()
      }
      return { ...current, [number]: draft }
    })
  }

  async function save(number) {
    const draft = draftOf(number)
    if (badCount(draft.pop_at_grade) || badCount(draft.pop_higher)) {
      setNotes({ ...notes, [number]: 'Counts are whole numbers, 0 or more.' })
      return
    }
    setNotes({ ...notes, [number]: 'Saving...' })
    try {
      await api.setCertPopulation(itemId, number, bodyOf(draft))
      if (mounted.current) setNotes((current) => ({ ...current, [number]: 'Saved' }))
    } catch (err) {
      if (mounted.current)
        setNotes((current) => ({ ...current, [number]: err.message }))
    }
  }

  return (
    <fieldset className="cert-population" data-help="cert_population">
      <legend>Population</legend>
      <table className="stacks">
        <thead>
          <tr>
            <th>Certificate</th>
            <th>At grade</th>
            <th>Higher</th>
            <th>As of</th>
            <th>Save</th>
          </tr>
        </thead>
        <tbody>
          {certifications.map(({ cert_number: number }) => {
            const draft = draftOf(number)
            return (
              <tr key={number}>
                <td className="mono" data-label="Certificate">
                  {number}
                </td>
                <td data-label="At grade">
                  <input
                    inputMode="numeric"
                    size={7}
                    aria-label={`At grade for ${number}`}
                    value={draft.pop_at_grade}
                    onChange={set(number, 'pop_at_grade')}
                  />
                </td>
                <td data-label="Higher">
                  <input
                    inputMode="numeric"
                    size={7}
                    aria-label={`Higher for ${number}`}
                    value={draft.pop_higher}
                    onChange={set(number, 'pop_higher')}
                  />
                </td>
                <td data-label="As of">
                  <input
                    type="date"
                    aria-label={`As of for ${number}`}
                    value={draft.pop_as_of}
                    onChange={set(number, 'pop_as_of')}
                  />
                </td>
                <td data-label="Save">
                  <button type="button" onClick={() => save(number)}>
                    Save population
                  </button>{' '}
                  {notes[number] && (
                    <output className="muted" role="status">
                      {notes[number]}
                    </output>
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
