// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { api } from '../api'
import HelpScope from '../HelpScope'
import { leaveFor } from '../leave'
import { dateTime } from '../../shared/format'
import { ReferenceCombobox } from '../../shared/reference-combobox'
import { useReference } from '../../shared/reference-context'
import { useSalesVenues } from '../useSalesVenues'

/**
 * The Marketplaces page: the platforms ccweb lists on and reads sales from.
 *
 * Per connection (`routers/marketplaces.py`): its shop, whether it is signed
 * in, the last order check and its error, the shop choices a listing needs,
 * Connect, Check now, the Enabled switch, and the orders the check
 * set aside under Needs attention. A platform is made on the Platforms page
 * first, then added here.
 *
 * Connect is a request from this page, so it carries the console's own
 * sign-in, and its answer is the marketplace's consent page, where the
 * browser then goes. The marketplace sends it back here with `?etsy=` or
 * `?ebay=` saying how it went; the page says so once and drops the query.
 *
 * The category is chosen per Type (item kind): one searchable box each,
 * whose entries are the marketplace's categories matching the words typed,
 * read from the server as the owner types (`/categories?q=`).
 *
 * The shop's choices arrive with string ids (`MarketplaceChoice.id`) and
 * are saved as numbers (`MarketplaceSettings`): compared as strings, sent
 * as numbers. The page never shows an id: a choice whose name is not known
 * says why instead (`unnamed`).
 */

//: What differs between the marketplaces (`marketplaces/providers.py`), by
//: provider code. `choices` are read from `/choices`: the setting each is
//: saved as, the list it comes from, its label and its help topic.
const PROVIDERS = {
  etsy: {
    name: 'Etsy',
    choices: [
      [
        'shipping_profile_id',
        'shipping_profiles',
        'Shipping profile',
        'marketplace_shipping_profile',
      ],
      [
        'return_policy_id',
        'return_policies',
        'Return policy',
        'marketplace_return_policy',
      ],
      [
        'readiness_state_id',
        'readiness_states',
        'Processing profile',
        'marketplace_processing_profile',
      ],
    ],
    postalCode: false,
  },
  ebay: {
    name: 'eBay',
    choices: [
      [
        'fulfillment_policy_id',
        'shipping_profiles',
        'Shipping policy',
        'marketplace_shipping_policy',
      ],
      [
        'return_policy_id',
        'return_policies',
        'Return policy',
        'marketplace_return_policy',
      ],
      [
        'payment_policy_id',
        'payment_policies',
        'Payment policy',
        'marketplace_payment_policy',
      ],
    ],
    postalCode: true,
  },
}

/** The marketplace a platform belongs to, by its code or name; undefined for none. */
const providerOf = (venue) =>
  Object.keys(PROVIDERS).find((code) =>
    [venue.code, venue.name].some((s) => s?.trim().toLowerCase() === code),
  )

/** How the return from a marketplace's sign-in went, as `[kind, text]`, or null. */
function returnedFrom(params) {
  const code = Object.keys(PROVIDERS).find((each) => params.has(each))
  if (!code) return null
  const { name } = PROVIDERS[code]
  return (
    {
      connected: ['notice', `${name} is connected`],
      failed: ['error', `Connecting to ${name} failed; try again`],
      refused: ['error', `${name} access was refused`],
    }[params.get(code)] ?? null
  )
}

//: Characters typed before a category search is sent, and the pause after
//: the last key before it is.
const SEARCH_FROM = 2
const SEARCH_PAUSE_MS = 300

/** A stored choice as the form holds it: a string, '' when none is made. */
const asText = (value) => (value === null || value === undefined ? '' : String(value))

//: The Types whose category can be chosen by group (`marketplaces/categories.py`):
//: each one's vocabulary, what the menu calls it, and what one is called.
const FINER = {
  coin: ['series', 'A coin series', 'series'],
  currency: ['note_type', 'A note type', 'note type'],
  bullion: ['metal', 'A bullion metal', 'metal'],
}

/** Category paths by id, from the API's `[{id, path}]`. */
const pathsById = (categories) =>
  Object.fromEntries(categories.map((each) => [String(each.id), each.path]))

/** Whether the connection has a shop signed in. */
const signedIn = (connection) => !connection.signed_out && Boolean(connection.shop_id)

/**
 * One connection: what it is, its shop choices, and what can be done to it.
 *
 * `onSaved` takes the connection as the API answered it; `onReload` asks the
 * page to read every connection again. What came of a button is said beside
 * it: the page is long, and a message at its top is off the screen.
 */
function Connection({ connection, onSaved, onReload }) {
  const shop = signedIn(connection)
  const provider = PROVIDERS[connection.provider]
  const [choices, setChoices] = useState(null)
  const [choicesError, setChoicesError] = useState('')
  const [form, setForm] = useState(() =>
    Object.fromEntries(
      provider.choices.map(([key]) => [key, asText(connection.settings[key])]),
    ),
  )
  const [postalCode, setPostalCode] = useState(connection.settings.postal_code ?? '')
  // The category chosen for each Type, by item kind code, as text.
  const [chosenCategories, setChosenCategories] = useState(() =>
    Object.fromEntries(
      Object.entries(connection.settings.categories ?? {}).map(([code, id]) => [
        code,
        asText(id),
      ]),
    ),
  )
  // The categories the last search found, and every path seen, by id.
  const [found, setFound] = useState([])
  const [paths, setPaths] = useState({})
  const searchTimer = useRef(null)
  const kinds = useReference('item_kind') ?? []
  // With the retired ones, so a group chosen before is still named.
  const groups = {
    coin: useReference('series', { includeRetired: true }) ?? [],
    currency: useReference('note_type', { includeRetired: true }) ?? [],
    bullion: useReference('metal', { includeRetired: true }) ?? [],
  }
  // The Type a finer category is being added for, '' for none.
  const [adding, setAdding] = useState('')
  const [busy, setBusy] = useState('')
  // What the last button pressed came to, as `[place, kind, text]`: the place
  // is 'top', 'save' or 'attention', whichever of them holds the button.
  const [said, setSaid] = useState(null)
  // Why turning it off was refused: listings still for sale there.
  const [stillForSale, setStillForSale] = useState('')

  // The shop's own profiles and policies, read from the marketplace while a
  // shop is signed in.
  useEffect(() => {
    if (!shop) return undefined
    let canceled = false
    api
      .marketplaceChoices(connection.id)
      .then((answer) => {
        if (canceled) return
        setChoices(answer)
        setPaths((known) => ({ ...known, ...pathsById(answer.categories) }))
      })
      .catch((err) => !canceled && setChoicesError(err.message))
    return () => {
      canceled = true
    }
  }, [connection.id, shop])

  /** What was said at one place on the section, or nothing. */
  const sayingAt = (place) =>
    said?.[0] === place && (
      <p className={said[1]} role="status">
        {said[2]}
      </p>
    )

  /** Run one request for this connection, saying a refusal at `place`. */
  async function act(name, request, done, place = 'top') {
    setBusy(name)
    setSaid(null)
    try {
      done(await request())
    } catch (err) {
      setSaid([place, 'error', err.message])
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
        setSaid([
          'top',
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
    setSaid(null)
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
        setSaid(['top', 'error', err.message])
      }
    } finally {
      setBusy('')
    }
  }

  const asNumber = (value) =>
    value === '' || value === undefined ? null : Number(value)

  // Whether what would be sent is what the connection already holds; a
  // category sent as null is one it does not have.
  const unchanged = ({ categories, ...rest }) => {
    const stored = connection.settings
    return (
      Object.entries(rest).every(([key, value]) => value === (stored[key] ?? null)) &&
      Object.entries(categories).every(
        ([key, value]) => value === (stored.categories?.[key] ?? null),
      )
    )
  }

  // Each choice as a number, or null to clear it; a category per Type.
  const saveChoices = () => {
    const settings = {
      ...Object.fromEntries(
        Object.entries(form).map(([key, value]) => [key, asNumber(value)]),
      ),
      ...(provider.postalCode ? { postal_code: postalCode.trim() || null } : {}),
      // Every Type, every group shown, and a null for each group taken off.
      categories: Object.fromEntries(
        [
          ...new Set([
            ...kinds.map((kind) => kind.code),
            ...Object.keys(connection.settings.categories ?? {}),
            ...Object.keys(chosenCategories),
          ]),
        ].map((key) => [key, asNumber(chosenCategories[key])]),
      ),
    }
    if (unchanged(settings)) {
      setSaid(['save', 'notice', 'Nothing has changed; no save needed'])
      return undefined
    }
    return act(
      'save',
      () =>
        api.updateMarketplace(connection.id, {
          settings,
          version: connection.version,
        }),
      (saved) => {
        setSaid(['save', 'notice', `Saved the choices for ${connection.venue_name}`])
        onSaved(saved)
      },
      'save',
    )
  }

  // The marketplace's categories matching the words typed in a Type's box, asked for
  // once the typing pauses.
  const searchCategories = (text) => {
    clearTimeout(searchTimer.current)
    const words = text.trim()
    if (words.length < SEARCH_FROM) return
    searchTimer.current = setTimeout(() => {
      api
        .marketplaceCategories(connection.id, words)
        .then((answer) => {
          setFound(answer)
          setPaths((known) => ({ ...known, ...pathsById(answer) }))
        })
        .catch((err) => setSaid(['save', 'error', err.message]))
    }, SEARCH_PAUSE_MS)
  }
  useEffect(() => () => clearTimeout(searchTimer.current), [])

  const dismiss = (order) =>
    act(
      'dismiss',
      () => api.dismissMarketplaceOrder(order.id),
      () => onReload(),
      'attention',
    )

  // What stands for a stored choice whose name is not known: never its id.
  const unnamed = choices
    ? 'No longer offered: choose again'
    : choicesError
      ? 'Chosen; its name could not be read'
      : 'Loading...'

  const choose = (key, id) => {
    setSaid(null)
    setChosenCategories((current) => ({ ...current, [key]: id }))
  }

  // The groups with a category of their own, as `[key, name]`.
  const finer = Object.keys(chosenCategories)
    .filter((key) => key.includes('/'))
    .map((key) => {
      const [kind, code] = key.split('/')
      return [
        key,
        groups[kind]?.find((each) => each.code === code)?.label ?? 'Loading...',
      ]
    })

  // One category's search box, for a Type or a group in one.
  const categoryBox = (key, name) => (
    <ReferenceCombobox
      table="marketplace_category"
      rows={3}
      label={`${name} category`}
      value={chosenCategories[key] ?? ''}
      entries={categoryEntries(chosenCategories[key])}
      allowBlank
      placeholder="Type to search, e.g. coins"
      onType={searchCategories}
      onPick={(id) => choose(key, id)}
    />
  )

  // A Type's box: the categories found, and the one chosen even when the
  // last search did not list it.
  const categoryEntries = (chosen) => {
    const entries = found.map((each) => ({
      code: String(each.id),
      label: each.path,
      is_active: true,
    }))
    if (chosen && !entries.some((entry) => entry.code === chosen)) {
      entries.unshift({
        code: chosen,
        label: paths[chosen] ?? unnamed,
        is_active: true,
      })
    }
    return entries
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
      {sayingAt('top')}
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
          {provider.choices.map(([key, list, label, help]) => (
            <label key={key} data-help={help}>
              {label}
              <select
                value={form[key]}
                onChange={(e) => {
                  setSaid(null)
                  setForm({ ...form, [key]: e.target.value })
                }}
              >
                <option value="">Not chosen</option>
                {/* The stored choice, kept when the shop's list does not name it. */}
                {form[key] !== '' &&
                  !(choices?.[list] ?? []).some((each) => each.id === form[key]) && (
                    <option value={form[key]}>{unnamed}</option>
                  )}
                {(choices?.[list] ?? []).map((each) => (
                  <option key={each.id} value={each.id}>
                    {each.label}
                  </option>
                ))}
              </select>
            </label>
          ))}
          {provider.postalCode && (
            <label data-help="marketplace_postal_code">
              Ships from ZIP code
              <input
                value={postalCode}
                inputMode="numeric"
                maxLength={5}
                onChange={(e) => {
                  setSaid(null)
                  setPostalCode(e.target.value)
                }}
              />
            </label>
          )}
        </div>
      )}
      {shop && (
        <>
          <h3>Category by Type</h3>
          <div className="filter-grid category-grid">
            {kinds.map((kind) => (
              <label key={kind.code} data-help="marketplace_category">
                {kind.label}
                {categoryBox(kind.code, kind.label)}
              </label>
            ))}
            <label data-help="marketplace_lot_category">
              Sales lots
              {categoryBox('sales_lot', 'Sales lots')}
            </label>
          </div>
          <h3>Finer categories</h3>
          <p className="muted">
            A coin series, a note type or a bullion metal can have a category of its
            own. Everything else uses its Type&apos;s.
          </p>
          <div className="filter-grid category-grid">
            {finer.map(([key, name]) => (
              <div
                key={key}
                className="finer-category"
                data-help="marketplace_finer_category"
              >
                <span>{name}</span>
                {categoryBox(key, name)}
                <button
                  type="button"
                  className="link"
                  aria-label={`Remove ${name}`}
                  onClick={() =>
                    setChosenCategories(({ [key]: _gone, ...rest }) => rest)
                  }
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
          <div className="row">
            <label data-help="marketplace_finer_category">
              A category of its own for{' '}
              <select value={adding} onChange={(e) => setAdding(e.target.value)}>
                <option value="">Choose...</option>
                {Object.entries(FINER).map(([kind, [, text]]) => (
                  <option key={kind} value={kind}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            {adding !== '' && (
              <label data-help="marketplace_finer_category">
                Which {FINER[adding][2]}{' '}
                <select
                  value=""
                  onChange={(e) => {
                    choose(`${adding}/${e.target.value}`, '')
                    setAdding('')
                  }}
                >
                  <option value="">Choose...</option>
                  {groups[adding]
                    .filter(
                      ({ code, is_active }) =>
                        is_active && !(`${adding}/${code}` in chosenCategories),
                    )
                    .map(({ code, label }) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                </select>
              </label>
            )}
          </div>
        </>
      )}
      {shop && (
        <div className="row">
          <button
            data-help="marketplace_save_choices"
            disabled={busy !== ''}
            onClick={saveChoices}
          >
            {busy === 'save' ? 'Saving...' : 'Save choices'}
          </button>
          {sayingAt('save')}
        </div>
      )}
      <h3>Needs attention</h3>
      {sayingAt('attention')}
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
  // How the return from a marketplace went, read once from the address.
  const [said, setSaid] = useState(() => returnedFrom(params))
  const [connections, setConnections] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [reloads, setReloads] = useState(0)
  const [adding, setAdding] = useState('')
  const { venues, loaded: venuesLoaded, error: venuesError } = useSalesVenues()

  // The query is said above and dropped, so a reload does not say it again.
  const returned = Object.keys(PROVIDERS).some((code) => params.has(code))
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

  // Platforms ccweb can connect: named for a marketplace, not the store, not
  // retired. Those not connected yet can be added.
  const connectable = venues.filter(
    (v) => providerOf(v) && !v.is_own_store && v.is_active,
  )
  const addable = connectable.filter(
    (v) => !(connections ?? []).some((row) => row.sales_venue_id === v.id),
  )
  // The marketplaces no platform is named for yet.
  const unmade = Object.entries(PROVIDERS)
    .filter(([code]) => !connectable.some((v) => providerOf(v) === code))
    .map(([, { name }]) => name)

  async function add() {
    if (adding === '') {
      setSaid(['error', 'Choose a platform to add.'])
      return
    }
    try {
      const venue = addable.find((v) => String(v.id) === adding)
      await api.createMarketplace(venue.id, providerOf(venue))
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
        The platforms ccweb lists on and reads sales from: Etsy and eBay. Make the
        platform on the Platforms page first, add it here, connect it, make its choices,
        then turn it on. For any other platform, record its listings and sales by hand.
      </p>
      {loadError && <p className="error">{loadError}</p>}
      {venuesError && <p className="error">{venuesError}</p>}
      {said && <p className={said[0]}>{said[1]}</p>}
      <HelpScope>
        {addable.length > 0 && (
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
              Add marketplace
            </button>
          </div>
        )}
        {/* What cannot be added yet: said in words, never as an empty list. */}
        {venuesLoaded && unmade.length > 0 && (
          <p className="muted">
            To connect {unmade.join(' or ')}, first make a platform with that name on
            the Platforms page.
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
          />
        ))}
      </HelpScope>
    </section>
  )
}
