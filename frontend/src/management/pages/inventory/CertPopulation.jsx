// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { api } from '../../api'
import CertReadings from './CertReadings'
import { POPULATION } from './readingKinds'

const COLUMNS = [
  { key: 'pop_at_grade', heading: 'At grade', inputMode: 'numeric' },
  { key: 'pop_higher', heading: 'Higher', inputMode: 'numeric' },
]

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
 * page: how many it has graded at this grade, how many higher, and when
 * (`CertReadings` says how a row is saved).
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
  if (gradingService && (certNumbers ?? certifications).length === 0) {
    return (
      <fieldset data-help="cert_population">
        <legend>Population</legend>
        <p className="muted">Enter the certificate number to record its population.</p>
      </fieldset>
    )
  }
  return (
    <CertReadings
      reading={POPULATION}
      legend="Population"
      help="cert_population"
      columns={COLUMNS}
      asOfLabel="As of"
      saveLabel="Save population"
      certifications={certifications}
      certNumbers={certNumbers}
      pendingRef={pendingRef}
      onSave={(number, body) => api.setCertPopulation(itemId, number, body)}
      renderUnder={(cert) => <CertImages cert={cert} />}
    />
  )
}
