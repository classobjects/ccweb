// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { api } from '../api'
import HelpScope from '../HelpScope'
import { leaveFor } from '../leave'
import { dateTime } from '../../shared/format'
import { useSalesVenues } from '../useSalesVenues'

/**
 * The Marketplaces page: the platforms ccweb lists on and reads sales from.
 *
 * Per connection (`routers/marketplaces.py`): its shop, whether it is signed
 * in, the last order check and its error, the four shop choices a listing
 * needs, Connect, Check now, the Enabled switch, and the orders the check
 * set aside under Needs attention. A platform is made on the Platforms page
 * first, then added here.
 *
 * Connect is a request from this page, so it carries the console's own
 * sign-in, and its answer is the marketplace's consent page, where the
 * browser then goes. The marketplace sends it back here with `?etsy=`
 * saying how it went; the page says so once and drops the query.
 *
 * The shop's choices arrive with string ids (`MarketplaceChoice.id`) and
 * are saved as numbers (`MarketplaceSettings`): compared as strings, sent
 * as numbers.
 */

//: What `?etsy=` on the way back from Etsy means, and how it is shown.
const ETSY_RETURN = {
  connected: ['notice', 'Etsy is connected'],
  failed: ['error', 'Connecting to Etsy failed; try again'],
  refused: ['error', 'Etsy access was refused'],
}

//: The three shop choices read from `/choices`: the setting each is saved
//: as, the list it comes from, its label and its help topic.
const CHOICES = [
  [
    'shipping_profile_id',
    'shipping_profiles',
    'Shipping profile',
    'marketplace_shipping_profile',
  ],
  ['return_policy_id', 'return_policies', 'Return policy', 'marketplace_return_policy'],
  [
    'readiness_state_id',
    'readiness_states',
    'Processing profile',
    'marketplace_processing_profile',
  ],
]

/** A stored choice as the form holds it: a string, '' when none is made. */
const asText = (value) => (value === null || value === undefined ? '' : String(value))

/** Whether the connection has a shop signed in. */
const signedIn = (connection) => !connection.signed_out && Boolean(connection.shop_id)

/**
 * One connection: what it is, its shop choices, and what can be done to it.
 *
 * `onSaved` takes the connection as the API answered it; `onReload` asks the
 * page to read every connection again; `onSay` puts `[kind, text]` above
 * the page.
 */
function Connection({ connection, onSaved, onReload, onSay }) {
  const shop = signedIn(connection)
  const [choices, setChoices] = useState(null)
  const [choicesError, setChoicesError] = useState('')
  const [form, setForm] = useState(() => ({
    ...Object.fromEntries(
      CHOICES.map(([key]) => [key, asText(connection.settings[key])]),
    ),
    taxonomy_id: asText(connection.settings.taxonomy_id),
  }))
  const [query, setQuery] = useState('')
  const [categories, setCategories] = useState(null)
  const [busy, setBusy] = useState('')
  // Why turning it off was refused: listings still for sale there.
  const [stillForSale, setStillForSale] = useState('')

  // The shop's own profiles and policies, read from the marketplace while a
  // shop is signed in.
  useEffect(() => {
    if (!shop) return undefined
    let canceled = false
    api
      .marketplaceChoices(connection.id)
      .then((answer) => !canceled && setChoices(answer))
      .catch((err) => !canceled && setChoicesError(err.message))
    return () => {
      canceled = true
    }
  }, [connection.id, shop])

  /** Run one request for this connection, saying a refusal above the page. */
  async function act(name, request, done) {
    setBusy(name)
    try {
      done(await request())
    } catch (err) {
      onSay(['error', err.message])
    } finally {
      setBusy('')
    }
  }

  const connect = () =>
    act(
      'connect',
      () => api.connectMarketplace(connection.id),
      ({ authorize_url: url }) => leaveFor(url),
    )

  const check = () =>
    act(
      'check',
      () => api.checkMarketplace(connection.id),
      (done) => {
        onSay([
          done.error ? 'error' : 'notice',
          `Checked ${connection.venue_name}: ${done.recorded} sale(s) recorded, ` +
            `${done.attention} order(s) need attention, ${done.retried} listing(s) sent again.` +
            (done.error ? ` Stopped short: ${done.error}` : ''),
        ])
        onReload()
      },
    )

  // Off is refused while ccweb's listings are still for sale there (a 409
  // carrying `still_for_sale`): the page says so and offers Turn off anyway,
  // which sends `confirm_active`.
  async function enable(on, confirmActive = false) {
    setStillForSale('')
    setBusy('enable')
    try {
      onSaved(
        await api.updateMarketplace(connection.id, {
          is_enabled: on,
          ...(confirmActive ? { confirm_active: true } : {}),
          version: connection.version,
        }),
      )
    } catch (err) {
      if (!on && err.status === 409 && err.body?.still_for_sale) {
        setStillForSale(err.message)
      } else {
        onSay(['error', err.message])
      }
    } finally {
      setBusy('')
    }
  }

  // Each choice as a number, or null to clear it.
  const saveChoices = () =>
    act(
      'save',
      () =>
        api.updateMarketplace(connection.id, {
          settings: Object.fromEntries(
            Object.entries(form).map(([key, value]) => [
              key,
              value === '' ? null : Number(value),
            ]),
          ),
          version: connection.version,
        }),
      (saved) => {
        onSay(['notice', `Saved the choices for ${connection.venue_name}`])
        onSaved(saved)
      },
    )

  const search = () =>
    act(
      'search',
      () => api.marketplaceCategories(connection.id, query.trim()),
      (found) => setCategories(found),
    )

  const dismiss = (order) =>
    act(
      'dismiss',
      () => api.dismissMarketplaceOrder(order.id),
      () => onReload(),
    )

  // The chosen category stays a choice when a search does not list it.
  const categoryOptions = [...(categories ?? [])]
  if (
    form.taxonomy_id !== '' &&
    !categoryOptions.some((found) => String(found.id) === form.taxonomy_id)
  ) {
    categoryOptions.unshift({
      id: form.taxonomy_id,
      path: `Category ${form.taxonomy_id}`,
    })
  }

  return (
    <section className="marketplace" aria-label={connection.venue_name}>
      <h2>{connection.venue_name}</h2>
      <p>
        {shop ? `Shop ${connection.shop_name ?? connection.shop_id}` : 'No shop'} --{' '}
        {shop ? 'Signed in' : 'Signed out'} --{' '}
        {connection.last_checked_at
          ? `last checked ${dateTime(connection.last_checked_at)}`
          : 'never checked'}
      </p>
      {connection.last_error && (
        <p className="error">Last error: {connection.last_error}</p>
      )}
      <div className="row">
        <button
          data-help="marketplace_connect"
          disabled={busy !== ''}
          onClick={connect}
        >
          {shop ? 'Connect again' : 'Connect'}
        </button>
        <button
          data-help="marketplace_check"
          disabled={busy !== '' || !shop}
          onClick={check}
        >
          {busy === 'check' ? 'Checking...' : 'Check now'}
        </button>
        <label className="checkbox" data-help="marketplace_enabled">
          <input
            type="checkbox"
            checked={connection.is_enabled}
            disabled={busy !== ''}
            onChange={(e) => enable(e.target.checked)}
          />
          Enabled
        </label>
      </div>
      {stillForSale && (
        <div className="row">
          <p className="error">{stillForSale}.</p>
          <button
            data-help="marketplace_off_anyway"
            disabled={busy !== ''}
            onClick={() => enable(false, true)}
          >
            Turn off anyway
          </button>
        </div>
      )}
      {shop && choicesError && <p className="error">{choicesError}</p>}
      {shop && (
        <div className="filter-grid">
          {CHOICES.map(([key, list, label, help]) => (
            <label key={key} data-help={help}>
              {label}
              <select
                value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              >
                <option value="">Not chosen</option>
                {/* The stored id, kept when the shop's list has not come. */}
                {form[key] !== '' &&
                  !(choices?.[list] ?? []).some((each) => each.id === form[key]) && (
                    <option value={form[key]}>{`${label} ${form[key]}`}</option>
                  )}
                {(choices?.[list] ?? []).map((each) => (
                  <option key={each.id} value={each.id}>
                    {each.label}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <label data-help="marketplace_category_search">
            Find a category
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') search()
              }}
            />
          </label>
          <label data-help="marketplace_category">
            Category
            <select
              value={form.taxonomy_id}
              onChange={(e) => setForm({ ...form, taxonomy_id: e.target.value })}
            >
              <option value="">Not chosen</option>
              {categoryOptions.map((found) => (
                <option key={found.id} value={String(found.id)}>
                  {found.path}
                </option>
              ))}
            </select>
          </label>
          {categoryOptions.length === 0 && (
            <span className="muted">Search to list categories</span>
          )}
        </div>
      )}
      {shop && (
        <div className="row">
          <button
            data-help="marketplace_category_search"
            disabled={busy !== ''}
            onClick={search}
          >
            {busy === 'search' ? 'Searching...' : 'Search categories'}
          </button>
          {categories !== null && (
            <span className="muted">{categories.length} found</span>
          )}
          <button
            data-help="marketplace_save_choices"
            disabled={busy !== ''}
            onClick={saveChoices}
          >
            {busy === 'save' ? 'Saving...' : 'Save choices'}
          </button>
        </div>
      )}
      <h3>Needs attention</h3>
      {connection.attention.length === 0 ? (
        <p className="muted">Nothing needs attention.</p>
      ) : (
        <table className="stacks">
          <thead>
            <tr>
              <th>Order</th>
              <th>Status</th>
              <th>Listing</th>
              <th>Note</th>
              <th>Found</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {connection.attention.map((order) => (
              <tr key={order.id}>
                <td className="mono" data-label="Order">
                  <div className="cell-scroll">{order.external_order_id}</div>
                </td>
                <td data-label="Status">{order.external_status}</td>
                <td data-label="Listing">
                  {order.listing_id != null ? `#${order.listing_id}` : ''}
                </td>
                <td data-label="Note">
                  <div className="cell-scroll">{order.note ?? ''}</div>
                </td>
                <td data-label="Found">{dateTime(order.created_at)}</td>
                <td>
                  <button
                    className="link"
                    data-help="marketplace_dismiss"
                    disabled={busy !== ''}
                    onClick={() => dismiss(order)}
                  >
                    Dismiss
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

/** The Marketplaces page. */
export default function Marketplaces() {
  const [params, setParams] = useSearchParams()
  // How the return from Etsy went, read once from the address.
  const [said, setSaid] = useState(() => ETSY_RETURN[params.get('etsy')] ?? null)
  const [connections, setConnections] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [reloads, setReloads] = useState(0)
  const [adding, setAdding] = useState('')
  const { venues } = useSalesVenues()

  // The query is said above and dropped, so a reload does not say it again.
  const returned = params.has('etsy')
  useEffect(() => {
    if (returned) setParams({}, { replace: true })
  }, [returned, setParams])

  useEffect(() => {
    let canceled = false
    api
      .listMarketplaces()
      .then((rows) => {
        if (canceled) return
        setConnections(rows)
        setLoadError('')
      })
      .catch((err) => !canceled && setLoadError(err.message))
    return () => {
      canceled = true
    }
  }, [reloads])

  const reload = () => setReloads((n) => n + 1)
  const saved = (connection) =>
    setConnections((rows) =>
      rows.map((row) => (row.id === connection.id ? connection : row)),
    )

  // An Etsy platform that is not the store, not retired, and not connected yet.
  const isEtsy = (v) => [v.code, v.name].some((s) => s?.trim().toLowerCase() === 'etsy')
  const hasEtsy = venues.some((v) => isEtsy(v) && !v.is_own_store && v.is_active)
  const addable = venues.filter(
    (v) =>
      isEtsy(v) &&
      !v.is_own_store &&
      v.is_active &&
      !(connections ?? []).some((row) => row.sales_venue_id === v.id),
  )

  async function add() {
    if (adding === '') {
      setSaid(['error', 'Choose a platform to add.'])
      return
    }
    try {
      await api.createMarketplace(Number(adding))
      setAdding('')
      setSaid(null)
      reload()
    } catch (err) {
      setSaid(['error', err.message])
    }
  }

  if (loadError && connections === null) return <p className="error">{loadError}</p>
  if (connections === null) return <p className="muted">Loading...</p>

  return (
    <section>
      <h1>Marketplaces</h1>
      <p className="muted">
        The platforms ccweb lists on and reads sales from. Make the platform on the
        Platforms page first, add it here, connect it, make its four choices, then turn
        it on.
      </p>
      {loadError && <p className="error">{loadError}</p>}
      {said && <p className={said[0]}>{said[1]}</p>}
      <HelpScope>
        {hasEtsy ? (
          <div className="row">
            <label data-help="marketplace_add_platform">
              Platform
              <select value={adding} onChange={(e) => setAdding(e.target.value)}>
                <option value="">Choose a platform</option>
                {addable.map((v) => (
                  <option key={v.code} value={String(v.id)}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            <button data-help="marketplace_add" onClick={add}>
              Add as an Etsy shop
            </button>
          </div>
        ) : (
          <p className="muted">
            Make a platform named Etsy on the Platforms page first.
          </p>
        )}
        {connections.length === 0 && (
          <p className="muted">No platform is connected to a marketplace yet.</p>
        )}
        {connections.map((connection) => (
          <Connection
            key={connection.id}
            connection={connection}
            onSaved={saved}
            onReload={reload}
            onSay={setSaid}
          />
        ))}
      </HelpScope>
    </section>
  )
}
