// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { api } from '../../api'
import CertReadings from './CertReadings'
import { PRICE_GUIDE } from './readingKinds'

const COLUMNS = [{ key: 'price_guide', heading: 'Price guide', inputMode: 'decimal' }]

/**
 * Each certificate's price guide: the grading service's own value for the
 * piece, as its cert page shows it, and when it was read (`CertReadings` says
 * how a row is saved). Apart from the population, which is read at another
 * time. It prices nothing: the target price stays the owner's.
 */
export default function CertPriceGuide({
  itemId,
  certifications,
  certNumbers,
  pendingRef,
}) {
  return (
    <CertReadings
      reading={PRICE_GUIDE}
      legend="Price guide"
      help="cert_price_guide"
      columns={COLUMNS}
      asOfLabel="Price guide as of"
      saveLabel="Save price guide"
      certifications={certifications}
      certNumbers={certNumbers}
      pendingRef={pendingRef}
      onSave={(number, body) => api.setCertPriceGuide(itemId, number, body)}
    />
  )
}
