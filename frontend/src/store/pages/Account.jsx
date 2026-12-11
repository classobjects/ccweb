// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { api } from '../../shared/api'
import { useRequest } from '../../shared/useRequest'
import PaymentMethods from '../PaymentMethods'

//: What each thing a purchase still needs is called to the buyer. The codes
//: are the server's (`missing_for_purchase`); they are never shown.
const MISSING = {
  email_verified: 'Confirm your email address with the link we mailed you.',
  phone: 'Add a phone number.',
  shipping_address: 'Add a US shipping address.',
}

//: The 50 states and DC: the store ships to the US only.
const STATES = [
  ['AL', 'Alabama'],
  ['AK', 'Alaska'],
  ['AZ', 'Arizona'],
  ['AR', 'Arkansas'],
  ['CA', 'California'],
  ['CO', 'Colorado'],
  ['CT', 'Connecticut'],
  ['DE', 'Delaware'],
  ['DC', 'District of Columbia'],
  ['FL', 'Florida'],
  ['GA', 'Georgia'],
  ['HI', 'Hawaii'],
  ['ID', 'Idaho'],
  ['IL', 'Illinois'],
  ['IN', 'Indiana'],
  ['IA', 'Iowa'],
  ['KS', 'Kansas'],
  ['KY', 'Kentucky'],
  ['LA', 'Louisiana'],
  ['ME', 'Maine'],
  ['MD', 'Maryland'],
  ['MA', 'Massachusetts'],
  ['MI', 'Michigan'],
  ['MN', 'Minnesota'],
  ['MS', 'Mississippi'],
  ['MO', 'Missouri'],
  ['MT', 'Montana'],
  ['NE', 'Nebraska'],
  ['NV', 'Nevada'],
  ['NH', 'New Hampshire'],
  ['NJ', 'New Jersey'],
  ['NM', 'New Mexico'],
  ['NY', 'New York'],
  ['NC', 'North Carolina'],
  ['ND', 'North Dakota'],
  ['OH', 'Ohio'],
  ['OK', 'Oklahoma'],
  ['OR', 'Oregon'],
  ['PA', 'Pennsylvania'],
  ['RI', 'Rhode Island'],
  ['SC', 'South Carolina'],
  ['SD', 'South Dakota'],
  ['TN', 'Tennessee'],
  ['TX', 'Texas'],
  ['UT', 'Utah'],
  ['VT', 'Vermont'],
  ['VA', 'Virginia'],
  ['WA', 'Washington'],
  ['WV', 'West Virginia'],
  ['WI', 'Wisconsin'],
  ['WY', 'Wyoming'],
]

const NO_ADDRESS = { line1: '', line2: '', city: '', state: '', postal_code: '' }

/**
 * The sentence to show for a refused request.
 *
 * A non-US address comes back as a 422 whose validation message is the
 * store's own sentence, which reads best without the field name the API
 * client puts in front of the others; any other refusal is shown as the
 * store shows every one.
 */
function refusal(err) {
  const detail = err.body?.detail
  if (Array.isArray(detail)) {
    const sentence = detail.find((d) => d.type === 'non_us')
    if (sentence) return sentence.msg
  }
  return err.message
}

/**
 * The buyer's account: name and phone, the US shipping address, and what a
 * purchase still needs of them, which the cart turns into a gate.
 *
 * What is shown after a save is what the server answered, which is the
 * account as checkout will see it.
 */
export default function Account() {
  const { data, error, busy } = useRequest('account', () => api.getAccount())
  // Saved payment methods are shown only while the shop takes payments.
  const shop = useRequest('shop', () => api.getShop())
  // The latest answer from a save, which supersedes the one loaded.
  const [saved, setSaved] = useState(null)
  const account = saved ?? data

  if (busy) return <p className="muted">Loading...</p>
  if (error) return <p className="error">{error}</p>
  if (!account) return null

  return (
    <section className="narrow">
      <h1>Your account</h1>
      <p className="muted">{account.email}</p>

      {account.missing.length > 0 && (
        <div>
          <p>To place an order you still need to:</p>
          <ul>
            {account.missing.map((code) => (
              <li key={code}>{MISSING[code] ?? code}</li>
            ))}
          </ul>
        </div>
      )}

      {!account.email_verified && <ResendConfirmation />}
      <ContactForm account={account} onSaved={setSaved} />
      <AddressForm account={account} onSaved={setSaved} />
      {shop.data?.paypal_client_id && (
        <PaymentMethods clientId={shop.data.paypal_client_id} />
      )}
    </section>
  )
}

/** The button that mails the confirmation link again. */
function ResendConfirmation() {
  const [state, setState] = useState({ busy: false, sent: false, error: '' })

  async function resend() {
    setState({ busy: true, sent: false, error: '' })
    try {
      await api.resendVerification()
      setState({ busy: false, sent: true, error: '' })
    } catch (err) {
      setState({ busy: false, sent: false, error: err.message })
    }
  }

  return (
    <p>
      <button onClick={resend} disabled={state.busy}>
        Resend confirmation
      </button>{' '}
      {state.sent && <output>Sent</output>}
      {state.error && <span className="error">{state.error}</span>}
    </p>
  )
}

/** Name and phone: one form, one save. */
function ContactForm({ account, onSaved }) {
  const [form, setForm] = useState({
    full_name: account.full_name ?? '',
    phone: account.phone ?? '',
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)

  function update(field) {
    return (event) => {
      setDone(false)
      setForm((f) => ({ ...f, [field]: event.target.value }))
    }
  }

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setDone(false)
    try {
      onSaved(
        await api.updateAccount({
          full_name: form.full_name,
          phone: form.phone.trim() || null,
        }),
      )
      setDone(true)
    } catch (err) {
      setError(refusal(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit}>
      <h2>Contact</h2>
      <label>
        Full name{/* */}
        <input value={form.full_name} onChange={update('full_name')} />
      </label>
      <label>
        Phone{/* */}
        <input
          type="tel"
          autoComplete="tel"
          value={form.phone}
          onChange={update('phone')}
        />
      </label>
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={busy}>
        {busy ? 'Saving...' : 'Save contact details'}
      </button>
      {done && <output> Saved</output>}
    </form>
  )
}

/** The US shipping address; saving it keeps the previous one on record. */
function AddressForm({ account, onSaved }) {
  const current = account.shipping_address
  const [form, setForm] = useState(
    current ? { ...NO_ADDRESS, ...current, line2: current.line2 ?? '' } : NO_ADDRESS,
  )
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)

  function update(field) {
    return (event) => {
      setDone(false)
      setForm((f) => ({ ...f, [field]: event.target.value }))
    }
  }

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setDone(false)
    try {
      onSaved(
        await api.setShippingAddress({
          line1: form.line1,
          line2: form.line2.trim() || null,
          city: form.city,
          state: form.state,
          postal_code: form.postal_code,
          country: 'US',
        }),
      )
      setDone(true)
    } catch (err) {
      setError(refusal(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit}>
      <h2>Shipping address</h2>
      <label>
        Address{/* */}
        <input
          autoComplete="address-line1"
          required
          value={form.line1}
          onChange={update('line1')}
        />
      </label>
      <label>
        Apartment, suite{/* */}
        <input
          autoComplete="address-line2"
          value={form.line2}
          onChange={update('line2')}
        />
      </label>
      <label>
        City{/* */}
        <input
          autoComplete="address-level2"
          required
          value={form.city}
          onChange={update('city')}
        />
      </label>
      <label>
        State{/* */}
        <select
          autoComplete="address-level1"
          required
          value={form.state}
          onChange={update('state')}
        >
          <option value="">Choose a state</option>
          {STATES.map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label>
        ZIP code{/* */}
        <input
          autoComplete="postal-code"
          required
          value={form.postal_code}
          onChange={update('postal_code')}
        />
      </label>
      <p className="muted small">The store ships to US addresses only.</p>
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={busy}>
        {busy ? 'Saving...' : 'Save address'}
      </button>
      {done && <output> Saved</output>}
    </form>
  )
}
