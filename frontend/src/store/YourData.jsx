// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { api } from '../shared/api'
import PasswordField from '../shared/PasswordField'
import { useSaveFile } from '../shared/useSaveFile'

/**
 * The buyer's own data, on their Account page: a copy of all of it as one
 * file, and the deletion of the account.
 */
export default function YourData() {
  const [deleting, setDeleting] = useState(false)

  return (
    <section>
      <h2>Your data</h2>
      <DownloadData />
      {deleting ? (
        <DeleteAccount onCancel={() => setDeleting(false)} />
      ) : (
        <p>
          <button onClick={() => setDeleting(true)}>Delete my account</button>
        </p>
      )}
    </section>
  )
}

/** The button that saves everything the shop holds about the buyer. */
function DownloadData() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const saveFile = useSaveFile()

  async function download() {
    setBusy(true)
    setError('')
    try {
      const { blob, filename } = await api.downloadMyData()
      saveFile(blob, filename ?? 'my-data.json')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <p>
        Download one file with everything we hold about you: your details, orders,
        payments, messages, offers and the emails we sent you.
      </p>
      <p>
        <button onClick={download} disabled={busy}>
          {busy ? 'Preparing...' : 'Download my data'}
        </button>
      </p>
      {error && <p className="error">{error}</p>}
    </>
  )
}

/**
 * What deleting the account does, and the password it takes.
 *
 * The page for a deleted account ends the session, not this form: signing out
 * here would send the buyer to the sign-in page before they read the answer.
 */
function DeleteAccount({ onCancel }) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const deleted = await api.deleteMyAccount(password)
      navigate('/account-deleted', { replace: true, state: { deleted } })
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit}>
      <h3>Delete my account</h3>
      <p>This cannot be undone. It deletes:</p>
      <ul>
        <li>your sign-in, phone number and saved addresses</li>
        <li>your messages and offers</li>
        <li>your saved payment methods, here and at PayPal</li>
      </ul>
      <p>
        We keep the record of what you bought, with your name and the address it was
        sent to, for our tax records. The <Link to="/privacy">Privacy</Link> page says
        for how long.
      </p>
      <PasswordField
        label="Your password"
        autoComplete="current-password"
        required
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button type="submit" disabled={busy}>
          {busy ? 'Deleting...' : 'Delete my account for good'}
        </button>
        <button type="button" className="link" onClick={onCancel}>
          Keep my account
        </button>
      </div>
    </form>
  )
}
