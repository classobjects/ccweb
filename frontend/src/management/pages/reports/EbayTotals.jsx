// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../api'
import { ReportTable } from './ReportView'

/**
 * Under *Possible errors*: the orders whose items do not add up to what eBay
 * charged. eBay's totals are in the purchase-history workbooks its owner
 * downloads, so they are chosen here, compared and not kept
 * (`POST /api/reports/ebay-totals`).
 */
export default function EbayTotals() {
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)

  async function compare(e) {
    e.preventDefault()
    if (files.length === 0) {
      setError('Choose one or more eBay purchase history files first.')
      return
    }
    setBusy(true)
    setError('')
    setResult(null)
    try {
      setResult(await api.compareEbayTotals(files))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="screen-only" aria-labelledby="ebay-totals-heading">
      <h3 id="ebay-totals-heading">Order totals against eBay</h3>
      <p className="muted">
        Compares each order with your eBay purchase history: the .xlsx files the eBay
        Purchase History Downloader extension saves, one or several years. The files are
        read and not kept.
      </p>
      <form className="row" onSubmit={compare} data-help="ebay_totals">
        <input
          type="file"
          accept=".xlsx"
          multiple
          aria-label="eBay purchase history files"
          onChange={(e) => setFiles([...e.target.files])}
        />
        <button type="submit" disabled={busy}>
          {busy ? 'Comparing...' : 'Compare'}
        </button>
      </form>
      {error && <p className="error">{error}</p>}
      {result && (
        <>
          {result.rows.length > 0 && <ReportTable result={result} />}
          <ul className="report-notes">
            {result.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
