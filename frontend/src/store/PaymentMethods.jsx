// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'

import { api } from '../shared/api'
import { useRequest } from '../shared/useRequest'
import { loadPayPal, removePayPal } from './paypal'

//: What each kind of saved method is called beside its hint.
const KINDS = { paypal: 'PayPal', venmo: 'Venmo', card: 'Card' }

/** A saved method as the buyer reads it: a card's hint already says "Visa". */
function label(method) {
  return method.kind === 'card'
    ? method.display_hint
    : `${KINDS[method.kind]} ${method.display_hint}`
}

/**
 * PayPal's button and card fields in vault mode: they save a payment method
 * without a purchase. The buyer's id token is fetched fresh each time the
 * panel opens and lives only in the SDK script's attribute.
 *
 * Venmo is not offered: PayPal documents saving it only for its newer SDK.
 */
function AddMethod({ clientId, onSaved }) {
  const [error, setError] = useState('')
  const [cardReady, setCardReady] = useState(false)
  const [cardOffered, setCardOffered] = useState(false)
  const [saving, setSaving] = useState(false)
  const paypalSlot = useRef(null)
  const nameSlot = useRef(null)
  const numberSlot = useRef(null)
  const expirySlot = useRef(null)
  const cvvSlot = useRef(null)
  const cardFields = useRef(null)
  const latest = useRef(onSaved)
  useEffect(() => {
    latest.current = onSaved
  })

  useEffect(() => {
    let canceled = false
    const drawn = []

    /** Ask for a setup token of `kind`; PayPal has the buyer approve it. */
    async function setup(kind) {
      setError('')
      try {
        return (await api.createSetupToken(kind)).setup_token_id
      } catch (err) {
        setError(err.message)
        throw err
      }
    }

    /** The buyer approved the setup token: keep the method it stands for. */
    async function approved(setupToken) {
      try {
        await api.savePaymentMethod(setupToken)
      } catch (err) {
        setError(err.message)
        if (!canceled) setSaving(false)
        return
      }
      try {
        await latest.current()
      } catch {
        // Kept, but the list could not be fetched again.
        setError('Saved; reload to see it.')
      } finally {
        if (!canceled) setSaving(false)
      }
    }

    /** PayPal reported a failure of its own. */
    function failed(err) {
      setError((shown) => shown || err?.message || 'PayPal could not save the method.')
      setSaving(false)
    }

    /** PayPal would not draw its controls. */
    function couldNotShow() {
      if (!canceled)
        setError('PayPal could not show its payment options. Reload and try again.')
    }

    async function draw() {
      const { id_token: idToken } = await api.getPayPalIdToken()
      if (canceled) return
      const paypal = await loadPayPal({ clientId, purpose: 'vault', idToken })
      if (canceled) return
      const button = paypal.Buttons({
        createVaultSetupToken: () => setup('paypal'),
        onApprove: ({ vaultSetupToken }) => approved(vaultSetupToken),
        onError: failed,
      })
      drawn.push(button)
      // A refusal to draw is shown rather than lost.
      Promise.resolve(button.render(paypalSlot.current)).catch(couldNotShow)
      const fields = paypal.CardFields({
        createVaultSetupToken: () => setup('card'),
        onApprove: ({ vaultSetupToken }) => approved(vaultSetupToken),
        onError: failed,
      })
      if (fields.isEligible && !fields.isEligible()) return
      drawn.push(fields)
      cardFields.current = fields
      setCardOffered(true)
      const rendered = await Promise.all([
        fields.NameField().render(nameSlot.current),
        fields.NumberField().render(numberSlot.current),
        fields.ExpiryField().render(expirySlot.current),
        fields.CVVField().render(cvvSlot.current),
      ]).then(
        () => true,
        () => {
          couldNotShow()
          return false
        },
      )
      if (rendered && !canceled) setCardReady(true)
    }

    draw().catch((err) => {
      if (!canceled) setError(err.message)
    })

    return () => {
      canceled = true
      cardFields.current = null
      setCardReady(false)
      setCardOffered(false)
      for (const control of drawn) control.close?.()
      for (const slot of [paypalSlot, nameSlot, numberSlot, expirySlot, cvvSlot]) {
        if (slot.current) slot.current.replaceChildren()
      }
      // The vault script carries the buyer's id token; it goes with the panel.
      removePayPal()
    }
  }, [clientId])

  function saveCard() {
    setSaving(true)
    setError('')
    cardFields.current.submit().catch((err) => {
      setError((shown) => shown || err?.message || 'PayPal could not save the card.')
      setSaving(false)
    })
  }

  return (
    <div className="pay-panel">
      <div ref={paypalSlot} />
      <fieldset className="card-fields" hidden={!cardOffered}>
        <legend>Or add a card</legend>
        <div ref={nameSlot} />
        <div ref={numberSlot} />
        <div ref={expirySlot} />
        <div ref={cvvSlot} />
        <button type="button" onClick={saveCard} disabled={!cardReady || saving}>
          {saving ? 'Saving...' : 'Save card'}
        </button>
      </fieldset>
      {error && <p className="error">{error}</p>}
    </div>
  )
}

/**
 * The buyer's saved payment methods: each with its hint, which is the default,
 * and Make default and Remove (which asks first); and a way to add one.
 */
export default function PaymentMethods({ clientId }) {
  const list = useRequest('methods', () => api.listPaymentMethods())
  // The list the last change answered, which supersedes the one loaded.
  const [changed, setChanged] = useState(null)
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)
  const methods = changed ?? list.data ?? []

  async function act(call) {
    setError('')
    try {
      await call()
    } catch (err) {
      setError(err.message)
    }
  }

  const makeDefault = (method) =>
    act(async () => setChanged(await api.setDefaultPaymentMethod(method.id)))

  const remove = (method) =>
    act(async () => {
      if (!window.confirm(`Remove ${label(method)}?`)) return
      await api.removePaymentMethod(method.id)
      setChanged(methods.filter((m) => m.id !== method.id))
    })

  /** A method was added: show the list as the server now has it. */
  async function saved() {
    setChanged(await api.listPaymentMethods())
    setAdding(false)
  }

  return (
    <div>
      <h2>Payment methods</h2>
      {list.error && <p className="error">{list.error}</p>}
      {!list.busy && !list.error && methods.length === 0 && (
        <p className="muted">No saved payment methods.</p>
      )}
      {methods.length > 0 && (
        <ul className="methods">
          {methods.map((method) => (
            <li key={method.id}>
              <span className="cell-scroll">{label(method)}</span>
              {method.is_default ? (
                <strong>Default</strong>
              ) : (
                <button className="link" onClick={() => makeDefault(method)}>
                  Make default
                </button>
              )}
              <button className="link" onClick={() => remove(method)}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="error">{error}</p>}
      {adding ? (
        <AddMethod clientId={clientId} onSaved={saved} />
      ) : (
        <button type="button" onClick={() => setAdding(true)}>
          Add a payment method
        </button>
      )}
    </div>
  )
}
