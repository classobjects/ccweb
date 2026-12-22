// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'

import { AccessLabel } from '../AccessLabel'
import { api } from '../api'
import HelpScope from '../HelpScope'
import ModalDialog from '../ModalDialog'
import { accel, useSaveShortcut } from '../shortcuts'
import { fractionToPercent, percentToFraction } from './platform-rates'
import { useReference } from '../../shared/reference-context'
import { orNull } from '../../shared/text'
import { money } from '../../shared/format'
import { useGuardedSave } from '../useGuardedSave'
import { SaveButton } from '../SaveButton'
import VendorField from '../VendorField'

/**
 * The platforms the business sells through.
 *
 * The web store is created with the database and is the one platform whose
 * kind is fixed and which cannot be retired: the shop's checkout is defined
 * by it. Every other platform -- eBay, Whatnot, an auction house -- is added
 * here and may be linked to the purchase source of the same name, so a
 * partner exists once whether items are bought or sold there.
 *
 * Default fees only estimate a sale's net when pricing; a sale records what
 * was actually charged. Rates are typed as percentages and sent as fractions
 * (13.25 -> "0.1325"), because that is how the API and the database hold them.
 */

const SAMPLE_ID = '123456789'

/**
 * Alt+letter for each field of the platform form, as every other console edit
 * window has (`docs/system-administration.md`). Gathered in one table so a
 * repeat is visible rather than scattered through the markup, and checked
 * against the rendered dialog by the test beside it.
 *
 * No letter is D, E or F: Chrome and Edge keep those for the address bar and
 * menus on Windows. Save is Ctrl+S, not a letter (`SaveButton.jsx`). Each
 * letter appears in its own label, so `AccessLabel` has something to
 * underline. Cancel has none: Escape closes the dialog, which `ModalDialog`
 * handles.
 */
const KEYS = {
  name: 'n',
  code: 'c',
  kind: 'k',
  vendor: 'p',
  account: 'u',
  template: 'l',
  commission: 'm',
  processing: 'r',
  processingFixed: 's',
  listingFee: 'g',
  termsAsOf: 'o',
  notes: 't',
  retired: 'i',
  buyNow: 'b',
  offers: 'a',
}

/** Whether a fee was given at all. A fee of zero was. */
const given = (fee) => fee !== null && fee !== undefined && fee !== ''

/**
 * A platform's default fees on one line, as the table shows them: each fee
 * that was given, joined with " + ", and empty when none was.
 */
function feeSummary(v) {
  // Presence, not truthiness. "This platform charges nothing" is a fact and
  // is not the same as "nobody has looked its fees up yet", which shows an
  // empty cell. A truthiness test conflates the two for any zero JavaScript
  // calls falsy -- today the API sends Decimal as a string, so "0.0000"
  // survives it by luck, but a JSON 0 would disappear without a trace.
  const parts = []
  if (given(v.commission_rate)) parts.push(`${fractionToPercent(v.commission_rate)}%`)
  if (given(v.processing_rate)) parts.push(`${fractionToPercent(v.processing_rate)}%`)
  if (given(v.processing_fixed)) parts.push(money(v.processing_fixed))
  if (given(v.listing_fee)) parts.push(`${money(v.listing_fee)} per listing`)
  return parts.join(' + ')
}

const BLANK = {
  code: '',
  name: '',
  kind: '',
  vendor_id: '',
  account_handle: '',
  listing_url_template: '',
  commission_pct: '',
  processing_pct: '',
  processing_fixed: '',
  listing_fee: '',
  terms_as_of: '',
  notes: '',
  is_active: true,
  supports_buy_now: false,
  supports_offers: false,
}

/**
 * A stored platform as the form holds it: every missing value an empty
 * string, and the two rates as percentages.
 */
function toForm(v) {
  return {
    code: v.code,
    name: v.name,
    kind: v.kind,
    vendor_id: v.vendor_id ?? '',
    account_handle: v.account_handle ?? '',
    listing_url_template: v.listing_url_template ?? '',
    commission_pct: fractionToPercent(v.commission_rate),
    processing_pct: fractionToPercent(v.processing_rate),
    processing_fixed: v.processing_fixed ?? '',
    listing_fee: v.listing_fee ?? '',
    terms_as_of: v.terms_as_of ?? '',
    notes: v.notes ?? '',
    is_active: v.is_active,
    supports_buy_now: v.supports_buy_now ?? false,
    supports_offers: v.supports_offers ?? false,
  }
}

/**
 * The form as the API takes it: blanks as null, the rates back as
 * fractions, the linked purchase source as a number. The code is not
 * included; only a new platform sends one.
 */
function toPayload(form) {
  return {
    name: form.name.trim(),
    kind: form.kind,
    vendor_id: form.vendor_id === '' ? null : Number(form.vendor_id),
    account_handle: orNull(form.account_handle),
    listing_url_template: orNull(form.listing_url_template),
    commission_rate: percentToFraction(form.commission_pct),
    processing_rate: percentToFraction(form.processing_pct),
    processing_fixed: orNull(form.processing_fixed),
    listing_fee: orNull(form.listing_fee),
    terms_as_of: orNull(form.terms_as_of),
    notes: orNull(form.notes),
    is_active: form.is_active,
    supports_buy_now: form.supports_buy_now,
    supports_offers: form.supports_offers,
  }
}

/**
 * The add/edit form for one platform, opened as a modal dialog.
 *
 * `venue` is `null` while adding a new platform and the record being edited
 * otherwise. The web store's kind and active status cannot be changed here,
 * so those fields are hidden for it and dropped from what gets sent.
 * `onLateSaved` gets a save that lands after the dialog was closed
 * (`useGuardedSave`).
 */
function PlatformForm({
  venue,
  venues,
  vendors,
  onVendorAdded,
  onSaved,
  onLateSaved,
  onClose,
}) {
  const adding = venue === null
  const [form, setForm] = useState(adding ? BLANK : toForm(venue))
  const { error, saving, send } = useGuardedSave(onSaved, onLateSaved)
  const kinds = useReference('sales_venue_kind') ?? []
  const isStore = !adding && venue.is_own_store
  // Each change is made to the form as it stands when it lands: a purchase
  // source added inline answers later, and must not put back what was typed
  // meanwhile.
  const set = (k) => (e) => {
    const value = e.target.type === 'checkbox' ? !e.target.checked : e.target.value
    setForm((current) => ({ ...current, [k]: value }))
  }

  // A purchase source may be linked to one platform: offer the free ones
  // and this platform's own.
  const taken = new Set(
    venues.filter((v) => v.vendor_id && v.code !== venue?.code).map((v) => v.vendor_id),
  )
  const sources = vendors.filter((v) => !taken.has(v.id))

  // `save` is a function declaration below, hoisted for the whole component
  // scope, so naming it here is safe. Disabled while a save is in flight, so
  // holding Ctrl+S cannot fire a second request behind the first.
  useSaveShortcut(save, !saving)

  async function save() {
    await send(() => {
      const payload = toPayload(form)
      if (adding) {
        // SalesVenueCreate has no is_active field and forbids extras; a new
        // platform is active by default.
        delete payload.is_active
        return api.createSalesVenue({ ...payload, code: form.code.trim() })
      }
      if (isStore) {
        delete payload.kind
        delete payload.is_active
        // The web store sells at a fixed price only, so never by auction.
        delete payload.supports_buy_now
        delete payload.supports_offers
      }
      return api.updateSalesVenue(venue.code, { ...payload, version: venue.version })
    })
  }

  const label = adding ? 'Add platform' : `Edit ${venue.name}`
  const sample = form.listing_url_template.includes('{external_id}')
    ? form.listing_url_template.replace('{external_id}', SAMPLE_ID)
    : ''

  return (
    <ModalDialog label={label} onClose={onClose}>
      <h2>{label}</h2>
      {error && <p className="error">{error}</p>}
      <HelpScope>
        <div className="filter-grid">
          <label data-help="platform_name">
            <AccessLabel text="Name" accessKey={KEYS.name} />
            <input value={form.name} onChange={set('name')} {...accel(KEYS.name)} />
          </label>
          {adding && (
            <label data-help="platform_code">
              <AccessLabel text="Code" accessKey={KEYS.code} />
              <input
                value={form.code}
                onChange={set('code')}
                placeholder="lower-case, e.g. ebay"
                {...accel(KEYS.code)}
              />
            </label>
          )}
          {!isStore && (
            <label data-help="platform_kind">
              <AccessLabel text="Kind" accessKey={KEYS.kind} />
              <select value={form.kind} onChange={set('kind')} {...accel(KEYS.kind)}>
                <option value="">(choose)</option>
                {kinds
                  .filter((k) => k.code !== 'own_store')
                  .map((k) => (
                    <option key={k.code} value={k.code}>
                      {k.label}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <label data-help="platform_vendor">
            <AccessLabel text="Purchase source" accessKey={KEYS.vendor} />
            <VendorField
              vendors={sources}
              value={form.vendor_id}
              onChange={(id) =>
                setForm((current) => ({ ...current, vendor_id: id ?? '' }))
              }
              onVendorAdded={onVendorAdded}
              blankLabel="(none)"
              label="Purchase source"
              {...accel(KEYS.vendor)}
            />
          </label>
          <label data-help="platform_account">
            <AccessLabel text="Account" accessKey={KEYS.account} />
            <input
              value={form.account_handle}
              onChange={set('account_handle')}
              {...accel(KEYS.account)}
            />
          </label>
          <label data-help="platform_listing_link">
            <AccessLabel text="Listing link" accessKey={KEYS.template} />
            <input
              value={form.listing_url_template}
              onChange={set('listing_url_template')}
              placeholder="https://.../{external_id}"
              {...accel(KEYS.template)}
            />
          </label>
          <label data-help="platform_commission">
            <AccessLabel text="Commission %" accessKey={KEYS.commission} />
            <input
              inputMode="decimal"
              value={form.commission_pct}
              onChange={set('commission_pct')}
              {...accel(KEYS.commission)}
            />
          </label>
          <label data-help="platform_processing">
            <AccessLabel text="Processing %" accessKey={KEYS.processing} />
            <input
              inputMode="decimal"
              value={form.processing_pct}
              onChange={set('processing_pct')}
              {...accel(KEYS.processing)}
            />
          </label>
          <label data-help="platform_processing_fixed">
            <AccessLabel
              text="Processing $ per sale"
              accessKey={KEYS.processingFixed}
            />
            <input
              inputMode="decimal"
              value={form.processing_fixed}
              onChange={set('processing_fixed')}
              {...accel(KEYS.processingFixed)}
            />
          </label>
          <label data-help="platform_listing_fee">
            <AccessLabel text="Fee $ per listing" accessKey={KEYS.listingFee} />
            <input
              inputMode="decimal"
              value={form.listing_fee}
              onChange={set('listing_fee')}
              {...accel(KEYS.listingFee)}
            />
          </label>
          <label data-help="platform_fees_as_of">
            <AccessLabel text="Fees as of" accessKey={KEYS.termsAsOf} />
            <input
              type="date"
              value={form.terms_as_of}
              onChange={set('terms_as_of')}
              {...accel(KEYS.termsAsOf)}
            />
          </label>
          <label data-help="platform_notes">
            <AccessLabel text="Notes" accessKey={KEYS.notes} />
            <input value={form.notes} onChange={set('notes')} {...accel(KEYS.notes)} />
          </label>
          {/* Not for the web store, which sells at a fixed price only. */}
          {!isStore && (
            <label className="checkbox" data-help="platform_supports_buy_now">
              <input
                type="checkbox"
                checked={form.supports_buy_now}
                onChange={(e) => {
                  const checked = e.target.checked
                  setForm((current) => ({ ...current, supports_buy_now: checked }))
                }}
                {...accel(KEYS.buyNow)}
              />
              <AccessLabel text="Supports Buy It Now" accessKey={KEYS.buyNow} />
            </label>
          )}
          {!isStore && (
            <label className="checkbox" data-help="platform_supports_offers">
              <input
                type="checkbox"
                checked={form.supports_offers}
                onChange={(e) => {
                  const checked = e.target.checked
                  setForm((current) => ({ ...current, supports_offers: checked }))
                }}
                {...accel(KEYS.offers)}
              />
              <AccessLabel text="Supports Make an offer" accessKey={KEYS.offers} />
            </label>
          )}
          {!isStore && !adding && (
            <label className="checkbox" data-help="platform_retired">
              <input
                type="checkbox"
                checked={!form.is_active}
                onChange={set('is_active')}
                {...accel(KEYS.retired)}
              />
              <AccessLabel text="Retired" accessKey={KEYS.retired} />
            </label>
          )}
        </div>
      </HelpScope>
      {sample && (
        <p className="muted">
          Example link: <span>{sample}</span>
        </p>
      )}
      <div className="row">
        <SaveButton saving={saving} disabled={saving} onClick={save} />
        <button className="link" onClick={onClose}>
          Cancel
        </button>
      </div>
    </ModalDialog>
  )
}

/**
 * The Platforms page: lists every sales venue and opens the add/edit form.
 */
export default function Platforms() {
  const [venues, setVenues] = useState(null)
  const [vendors, setVendors] = useState([])
  const [error, setError] = useState('')
  // null: nothing open; 'new': adding; otherwise the platform being edited.
  const [open, setOpen] = useState(null)
  const kinds = useReference('sales_venue_kind', { includeRetired: true }) ?? []
  const kindLabel = (code) => kinds.find((k) => k.code === code)?.label ?? code

  useEffect(() => {
    let canceled = false
    Promise.all([api.listSalesVenues(), api.listVendors()])
      .then(([v, s]) => {
        if (canceled) return
        setVenues(v)
        setVendors(s)
      })
      .catch((err) => !canceled && setError(err.message))
    return () => {
      canceled = true
    }
  }, [])

  /** Put one platform the API just returned in the list, where it sorts. */
  function place(venue) {
    setVenues((current) => {
      const others = current.filter((v) => v.code !== venue.code)
      return [...others, venue].sort(
        (a, b) =>
          Number(b.is_own_store) - Number(a.is_own_store) ||
          a.name.localeCompare(b.name),
      )
    })
  }

  function saved(venue) {
    place(venue)
    setOpen(null)
  }

  // Unlike `Listings` and `AdminPeople`, this page really can only fail
  // before it has anything to show: both its loads are one `Promise.all`, so
  // either failing leaves `venues` null, and the editor dialog keeps its own
  // refusal in its own state rather than setting this one.
  if (error) return <p className="error">{error}</p>
  if (venues === null) return <p className="muted">Loading...</p>

  return (
    <section>
      <h1>Platforms</h1>
      <p className="muted">
        Where items are sold. Fees here are defaults for estimates.
      </p>
      <button onClick={() => setOpen('new')}>Add platform</button>
      {/* On a phone each row stacks into a card, a line per labeled cell. */}
      <table className="stacks platforms">
        <thead>
          <tr>
            <th>Name</th>
            <th>Kind</th>
            <th>Purchase source</th>
            <th>Account</th>
            <th>Default fees and takes</th>
            <th>Fees as of</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {venues.map((v) => (
            <tr key={v.code} className={v.is_active ? '' : 'muted'}>
              <td data-label="Name">
                <div className="cell-scroll">
                  {v.name}
                  {!v.is_active && ' (retired)'}
                </div>
              </td>
              <td data-label="Kind">{kindLabel(v.kind)}</td>
              <td data-label="Purchase source">
                <div className="cell-scroll">{v.vendor_name ?? ''}</div>
              </td>
              <td data-label="Account">
                <div className="cell-scroll">{v.account_handle ?? ''}</div>
              </td>
              {/* Two lines: the fees, and under them what the platform takes. */}
              <td data-label="Default fees and takes">
                <div className="cell-stack">
                  <div>{feeSummary(v)}</div>
                  <div className="muted">
                    {[v.supports_buy_now && 'Buy It Now', v.supports_offers && 'Offers']
                      .filter(Boolean)
                      .join(', ')}
                  </div>
                </div>
              </td>
              <td data-label="Fees as of">{v.terms_as_of ?? ''}</td>
              <td>
                <button className="link" onClick={() => setOpen(v)}>
                  Edit
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {open !== null && (
        <PlatformForm
          venue={open === 'new' ? null : open}
          venues={venues}
          vendors={vendors}
          onVendorAdded={(created) =>
            setVendors((v) =>
              [...v, created].sort((a, b) => a.name.localeCompare(b.name)),
            )
          }
          onSaved={saved}
          // A save that lands after Cancel still happened: the row takes the
          // saved version, or its next edit is refused as stale.
          onLateSaved={place}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}
