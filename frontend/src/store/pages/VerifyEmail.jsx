// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { api } from '../../shared/api'

/**
 * Where the link in the confirmation mail lands: it posts the link's token
 * once and says whether the address is confirmed. Open to anyone -- the
 * token is the proof, and the mail may be opened on another device.
 */
export default function VerifyEmail() {
  const token = useSearchParams()[0].get('token')
  const [result, setResult] = useState(
    token ? null : { error: 'This link has no token.' },
  )
  // The token is posted once, however many times the effect runs: StrictMode
  // runs it twice in development.
  const posted = useRef(false)

  useEffect(() => {
    if (!token || posted.current) return
    posted.current = true
    api.verifyEmail(token).then(
      () => setResult({ error: '' }),
      (err) => setResult({ error: err.message }),
    )
  }, [token])

  return (
    <section className="narrow">
      <h1>Confirm your email</h1>
      {result === null && <p className="muted">Confirming...</p>}
      {result?.error === '' && (
        <>
          <p>Your email is confirmed.</p>
          <p>
            <Link to="/account">Go to your account</Link> or{' '}
            <Link to="/">browse the catalog</Link>.
          </p>
        </>
      )}
      {result?.error && <p className="error">{result.error}</p>}
    </section>
  )
}
