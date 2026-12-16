// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../api'
import { useMounted } from '../../useMounted'
import { todayLocal } from '../../../shared/format'
import { BAD_COUNT, badCount, bodyOf, shown } from './populationCounts'

/**
 * A saved certificate's Front and Back image links, each in a new tab; none
 * for a certificate without its addresses. The addresses are the grading
 * service's own (recorded by the PMG certs import); the browser opens them.
 */
function CertImages({ cert }) {
  if (!cert?.image_front_url && !cert?.image_back_url) return null
  return (
    <div data-help="cert_images">
      {cert.image_front_url && (
        <a href={cert.image_front_url} target="_blank" rel="noopener noreferrer">
          Front
        </a>
      )}{' '}
      {cert.image_back_url && (
        <a href={cert.image_back_url} target="_blank" rel="noopener noreferrer">
          Back
        </a>
      )}
    </div>
  )
}

/**
 * Each certificate's population, as read off the grading service's cert
 * page: how many it has graded at this grade, how many higher, and when.
 *
 * One row for each certificate number in the form (`certNumbers`), saved or
 * not. A saved certificate's row saves at once, on its own, apart from the
 * editor's Save -- the counts are the certificate's, not a field of the item.
 * A certificate typed but not yet saved has no record to hold its counts
 * until the item's Save makes one, so its row is kept in `pendingRef` and
 * the editor records it right after (`populationsToSave`).
 *
 * With a grading service chosen and no certificate number, it says what is
 * needed first. A certificate with image addresses links them under its
 * number (`CertImages`).
 */
export default function CertPopulation({
  itemId,
  certifications,
  certNumbers,
  gradingService = '',
  pendingRef,
}) {
  const savedBy = Object.fromEntries(certifications.map((c) => [c.cert_number, c]))
  const numbers = [...new Set(certNumbers ?? certifications.map((c) => c.cert_number))]
  const [drafts, setDrafts] = useState({})
  const [notes, setNotes] = useState({})
  const mounted = useMounted()

  if (numbers.length === 0) {
    if (!gradingService) return null
    return (
      <fieldset className="cert-population" data-help="cert_population">
        <legend>Population</legend>
        <p className="muted">Enter the certificate number to record its population.</p>
      </fieldset>
    )
  }

  const draftOf = (number) => {
    if (drafts[number]) return drafts[number]
    const cert = savedBy[number]
    return {
      pop_at_grade: shown(cert?.pop_at_grade),
      pop_higher: shown(cert?.pop_higher),
      pop_as_of: cert?.pop_as_of ?? '',
    }
  }

  // A count typed into a row with no date dates it today: a count without
  // its date cannot be trusted later. A row not yet saved is kept for the
  // editor's Save as it is typed.
  const set = (number, key) => (e) => {
    const value = e.target.value
    const draft = { ...draftOf(number), [key]: value }
    if (key !== 'pop_as_of' && value.trim() !== '' && draft.pop_as_of === '') {
      draft.pop_as_of = todayLocal()
    }
    setDrafts((current) => ({ ...current, [number]: draft }))
    if (!savedBy[number] && pendingRef) {
      pendingRef.current = { ...pendingRef.current, [number]: draft }
    }
  }

  async function save(number) {
    const draft = draftOf(number)
    if (badCount(draft.pop_at_grade) || badCount(draft.pop_higher)) {
      setNotes({ ...notes, [number]: BAD_COUNT })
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
          {numbers.map((number) => {
            const draft = draftOf(number)
            return (
              <tr key={number}>
                <td className="mono" data-label="Certificate">
                  {number}
                  <CertImages cert={savedBy[number]} />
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
                  {savedBy[number] ? (
                    <>
                      <button type="button" onClick={() => save(number)}>
                        Save population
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
