// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { useAuth } from '../../shared/auth-context'

/**
 * The shop's registration form: name, email and a password. A new account
 * is a customer's, is signed in at once, and lands on the catalog; a
 * refusal is shown with the form as typed.
 */
export default function Register() {
  const { register } = useAuth()
  const [form, setForm] = useState({ email: '', password: '', full_name: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [registered, setRegistered] = useState(false)

  function update(field) {
    return (event) => setForm((f) => ({ ...f, [field]: event.target.value }))
  }

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await register(form)
      setRegistered(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (registered) {
    return (
      <section className="narrow">
        <h1>Account created</h1>
        <p>Check your email to confirm your address.</p>
        <p className="muted">
          Before your first order you will also add a phone number and a shipping
          address on your <Link to="/account">account page</Link>.
        </p>
        <p>
          <Link to="/">Continue to the catalog</Link>
        </p>
      </section>
    )
  }

  return (
    <section className="narrow">
      <h1>Create an account</h1>
      <form onSubmit={submit}>
        <label>
          Full name{/* */}
          <input value={form.full_name} onChange={update('full_name')} />
        </label>
        <label>
          Email{/* */}
          <input
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={update('email')}
          />
        </label>
        <label>
          Password{/* */}
          <input
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            value={form.password}
            onChange={update('password')}
          />
          <span className="muted small">At least 8 characters.</span>
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? 'Creating...' : 'Create account'}
        </button>
      </form>
      <p className="muted small">
        Already registered? <Link to="/login">Sign in</Link>.
      </p>
    </section>
  )
}
