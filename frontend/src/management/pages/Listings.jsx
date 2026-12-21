// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { AccessLabel } from '../AccessLabel'
import { api } from '../api'
import ConfirmDialog from '../ConfirmDialog'
import EndOfferConfirm from './EndOfferConfirm'
import HelpScope from '../HelpScope'
import ModalDialog from '../ModalDialog'
import RecordSaleDialog from './RecordSaleDialog'
import Pager from '../Pager'
import { accel, useSaveShortcut } from '../shortcuts'
import { isMoney } from '../../shared/cents'
import {
  FORMATS,
  STATUSES,
  UNKNOWN,
  discountNote,
  isLot,
  labelFor,
  otherPrices,
  priceLabel,
  subjectOf,
} from './listing-labels'
import SubjectCell from './SubjectCell'
import { marginPercent } from './platform-rates'
import { date } from '../../shared/format'
import { useGuardedSave } from '../useGuardedSave'
import { useSalesVenues } from '../useSalesVenues'
import { isWebAddress } from '../web-address'
import { orNull } from '../../shared/text'
import { SaveButton } from '../SaveButton'

/**
 * The Listings page: every offer the business has out, and the things that
 * may be done to one: edit it, end it, end its whole set, or record its sale.
 *
 * A listing ccweb sends to a marketplace (`sync_state` set) shows how the
 * send went, with Retry while it is pending or failed, and no Record sale:
 * ccweb records those sales itself. A row names the item's other active
 * listings -- its listing set (`app/listing_sets.py`) -- and End everywhere
 * ends them all.
 *
 * This page never sets a listing's status. `app/offering_writes.py` is the
 * only writer of status and of the claim that keeps an item offered in one
 * place at a time, so ending an offer goes through its own endpoint -- which
 * also resumes the store listing that was paused for it -- rather than
 * through a field on the edit form.
 *
 * Money is shown exactly as it arrives: a decimal string. It is never parsed
 * into a JavaScript number for display or comparison, because a float cannot
 * hold cents exactly. The one calculation here, margin, is done in whole
 * cents by `marginPercent` in `./platform-rates.js`.
 */

/**
 * Alt+letter for each field of the edit window, as every other console edit
 * window has (`docs/system-administration.md`). Gathered in one table so a
 * repeat is visible rather than scattered through the markup, and checked
 * against the rendered dialog by the test beside it.
 *
 * No letter is D, E or F: Chrome and Edge keep those for the address bar and
 * menus on Windows. Save is Ctrl+S, not a letter (`SaveButton.jsx`), as in
 * every other console edit window.
 */
const KEYS = {
  price: 'r',
  other: 'o',
  discount: 'c',
  saleStarts: 'a',
  saleEnds: 'l',
  title: 't',
  description: 'i',
  externalId: 'n',
  acceptsOffers: 'p',
}

//: How a listing's marketplace has taken it, as the Sync column says it.
const SYNC_STATES = [
  ['ok', 'OK'],
  ['pending', 'Pending'],
  ['failed', 'Failed'],
]

//: Why an ended listing ended, beside its status.
const END_REASONS = { sold: 'sold', withdrawn: 'withdrawn' }

//: Listings asked for at a time. The server pages the list (`limit`,
//: `offset`) and says how many there are in all.
const PAGE_SIZE = 100

/**
 * The edit window for one offer: its price and its wording.
 *
 * Not its platform, its format or its status. Those decide where an item is
 * claimed, and moving an offer from one platform to another is ending it and
 * offering it again -- two writes the claim table is built around, and not
 * something a field assignment can express.
 *
 * A fixed-price listing in the web store (`ownStore`) also takes a discount:
 * a sale price and its first and last days (`app.listing_prices`). It may
 * also accept buyers' offers, when it offers one item rather than a lot.
 */
function ListingForm({
  listing,
  supportsBuyNow,
  ownStore,
  onSaved,
  onLateSaved,
  onClose,
}) {
  const auction = listing.format === 'auction'
  // The price this format carries beside its own: an auction's Buy It Now,
  // where its platform offers one, or a fixed-price listing's minimum offer.
  const other = auction
    ? supportsBuyNow || listing.buy_now_price
      ? ['buy_now_price', 'Buy It Now']
      : null
    : ['minimum_offer', 'Minimum offer']
  // A sale is the store's own: other platforms run theirs. A discount already
  // on the row is shown wherever it is, so it can be seen and cleared.
  const discounted = (!auction && ownStore) || Boolean(listing.discount_price)
  // Buyers' offers come through the store, for one item at a fixed price
  // (`routers.offers.refuse_accepting_offers`). A listing already accepting
  // them shows the box wherever it is, so it can be turned off.
  const offerable =
    (!auction && ownStore && !isLot(listing)) || listing.accepts_offers === true
  const [form, setForm] = useState({
    price: listing.price,
    buy_now_price: listing.buy_now_price ?? '',
    minimum_offer: listing.minimum_offer ?? '',
    discount_price: listing.discount_price ?? '',
    discount_starts: listing.discount_starts ?? '',
    discount_ends: listing.discount_ends ?? '',
    title: listing.title,
    description: listing.description,
    external_id: listing.external_id ?? '',
    accepts_offers: listing.accepts_offers === true,
  })
  const { error, setError, saving, send } = useGuardedSave(onSaved, onLateSaved)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  // `save` is a function declaration below, hoisted for the whole component
  // scope. Disabled while a save is in flight, so holding Ctrl+S cannot fire
  // a second request behind the first.
  useSaveShortcut(save, !saving)

  async function save() {
    const price = String(form.price).trim()
    if (!isMoney(price)) {
      // Said here rather than left to the API, whose refusal for a blank
      // price is a schema complaint about a Decimal -- true, and no help to
      // someone who cleared the field.
      setError(`${priceLabel(listing.format)} must be an amount like 189.00.`)
      return
    }
    const extra = {}
    if (other) {
      const [key, name] = other
      const typed = String(form[key]).trim()
      if (typed !== '' && !isMoney(typed)) {
        setError(`${name} must be an amount like 189.00, or empty.`)
        return
      }
      // Sent only when changed; emptied, it is cleared and the listing then
      // has no such price.
      if (typed !== (listing[key] ?? '')) extra[key] = typed === '' ? null : typed
    }
    if (discounted) {
      const discount = String(form.discount_price).trim()
      const starts = form.discount_starts
      const ends = form.discount_ends
      if (discount !== '' && !isMoney(discount)) {
        setError('Discount price must be an amount like 189.00, or empty.')
        return
      }
      if (discount === '' && (starts !== '' || ends !== '')) {
        setError('A sale date needs a discount price: give one, or clear the dates.')
        return
      }
      // Calendar days as `YYYY-MM-DD` compare as text.
      if (starts !== '' && ends !== '' && starts > ends) {
        setError('The sale cannot start after it ends.')
        return
      }
      // Each sent only when changed; emptied, it is cleared. The server
      // judges the three together, as they would stand after the edit.
      const typed = {
        discount_price: discount,
        discount_starts: starts,
        discount_ends: ends,
      }
      for (const [key, value] of Object.entries(typed)) {
        if (value !== (listing[key] ?? '')) extra[key] = value === '' ? null : value
      }
    }
    // Sent only when changed, like the prices above.
    if (offerable && form.accepts_offers !== (listing.accepts_offers === true)) {
      extra.accepts_offers = form.accepts_offers
    }
    await send(() =>
      api.updateListing(listing.id, {
        price,
        ...extra,
        title: form.title.trim(),
        // Sent as typed, including empty. `description` is NOT NULL on the
        // row and the API refuses an explicit null for it; an empty string is
        // how the wording is cleared.
        description: form.description,
        external_id: orNull(form.external_id),
        // The version the form loaded, as a number: `ListingUpdate.version`
        // is an `int` and Pydantic v2 does not coerce "3".
        version: listing.version,
      }),
    )
  }

  // `subjectOf`, not `item_code`: a lot listing has none.
  const label = `Edit ${subjectOf(listing)} on ${listing.venue_name}`

  return (
    <ModalDialog label={label} onClose={onClose}>
      <h2>{label}</h2>
      {error && <p className="error">{error}</p>}
      <HelpScope>
        <div className="filter-grid">
          <label data-help="listing_price">
            <AccessLabel text={priceLabel(listing.format)} accessKey={KEYS.price} />
            {/* Text, not number: money crosses the API as a decimal string and
              a number input hands back a float. */}
            <input
              inputMode="decimal"
              value={form.price}
              onChange={set('price')}
              {...accel(KEYS.price)}
            />
          </label>
          {other && (
            <label data-help={other[0]}>
              <AccessLabel text={other[1]} accessKey={KEYS.other} />
              <input
                inputMode="decimal"
                value={form[other[0]]}
                onChange={set(other[0])}
                {...accel(KEYS.other)}
              />
            </label>
          )}
          {discounted && (
            <>
              <label data-help="discount_price">
                <AccessLabel text="Discount price" accessKey={KEYS.discount} />
                <input
                  inputMode="decimal"
                  value={form.discount_price}
                  onChange={set('discount_price')}
                  {...accel(KEYS.discount)}
                />
              </label>
              <label data-help="discount_starts">
                <AccessLabel text="Sale starts" accessKey={KEYS.saleStarts} />
                <input
                  type="date"
                  value={form.discount_starts}
                  onChange={set('discount_starts')}
                  {...accel(KEYS.saleStarts)}
                />
              </label>
              <label data-help="discount_ends">
                <AccessLabel text="Sale ends" accessKey={KEYS.saleEnds} />
                <input
                  type="date"
                  value={form.discount_ends}
                  onChange={set('discount_ends')}
                  {...accel(KEYS.saleEnds)}
                />
              </label>
            </>
          )}
          {offerable && (
            <label className="checkbox" data-help="accepts_offers">
              <input
                type="checkbox"
                checked={form.accepts_offers}
                onChange={(e) => setForm({ ...form, accepts_offers: e.target.checked })}
                {...accel(KEYS.acceptsOffers)}
              />
              <AccessLabel text="Accepts offers" accessKey={KEYS.acceptsOffers} />
            </label>
          )}
          <label data-help="listing_title">
            <AccessLabel text="Title" accessKey={KEYS.title} />
            <input value={form.title} onChange={set('title')} {...accel(KEYS.title)} />
          </label>
          <label data-help="listing_description">
            <AccessLabel text="Description" accessKey={KEYS.description} />
            <textarea
              rows={3}
              value={form.description}
              onChange={set('description')}
              {...accel(KEYS.description)}
            />
          </label>
          <label data-help="listing_number">
            <AccessLabel text="Listing number" accessKey={KEYS.externalId} />
            <input
              value={form.external_id}
              onChange={set('external_id')}
              placeholder="the platform's own number"
              {...accel(KEYS.externalId)}
            />
          </label>
        </div>
      </HelpScope>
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
 * The Listings page: what is offered, filtered, with Edit, End and Record sale
 * per row.
 */
export default function Listings() {
  const [listings, setListings] = useState(null)
  // The platforms are only wanted for the filter dropdown and the store
  // check, so failing to read them withholds nothing else.
  const { venues, error: venuesError } = useSalesVenues()
  // The latest listings load failed. Cleared by the next one that succeeds.
  const [listingsError, setListingsError] = useState('')
  // A load failed, which does NOT mean there is nothing to show: the
  // platforms can fail while the listings arrive. An action's refusal is
  // `refusal` below instead, which leaves the table where it is.
  const error = listingsError || venuesError
  const [refusal, setRefusal] = useState('')
  // A one-line confirmation of what was just recorded, cleared by the next
  // action so it cannot outlive the row it described.
  const [notice, setNotice] = useState('')
  const [filters, setFilters] = useState({ venue: '', format: '', status: '' })
  // Where the page on screen starts, and how many match in all (the
  // server's count; null until the first answer).
  const [offset, setOffset] = useState(0)
  const [total, setTotal] = useState(null)
  const [open, setOpen] = useState(null)
  // The listing End was pressed on, waiting for the question to be answered,
  // and then the one whose request is in flight.
  const [confirming, setConfirming] = useState(null)
  const [ending, setEnding] = useState(null)
  // The listing Record sale was pressed on, while that dialog is open.
  const [selling, setSelling] = useState(null)
  // The listing End everywhere was pressed on, waiting for its answer, and
  // whether that request is in flight.
  const [endingAll, setEndingAll] = useState(null)
  const [endingAllBusy, setEndingAllBusy] = useState(false)
  // The listing whose Retry is in flight.
  const [retrying, setRetrying] = useState(null)
  // Bumped to ask for the list again after a write that can change rows this
  // page did not touch.
  const [reloads, setReloads] = useState(0)

  // Held here rather than in a `useRequest`, which would own the list: a
  // save puts its row back in place without asking again.
  useEffect(() => {
    let canceled = false
    api
      .listListingsPage({
        venue: filters.venue,
        format: filters.format,
        status: filters.status,
        limit: PAGE_SIZE,
        offset,
      })
      .then(({ rows, total: count }) => {
        if (canceled) return
        setListings(rows)
        setTotal(count)
        setListingsError('')
      })
      .catch((err) => !canceled && setListingsError(err.message))
    return () => {
      canceled = true
    }
  }, [filters, offset, reloads])

  // A new filter is a new list, read from its first page.
  const filter = (k) => (e) => {
    setFilters({ ...filters, [k]: e.target.value })
    setOffset(0)
  }

  // A PATCH changes that row and nothing else -- it cannot touch a status
  // or a claim -- so the row is replaced in place rather than refetched.
  function replaceRow(listing) {
    setListings((current) => current.map((l) => (l.id === listing.id ? listing : l)))
  }

  function saved(listing) {
    replaceRow(listing)
    setOpen(null)
    setNotice('')
  }

  async function end(listing) {
    setEnding(listing.id)
    setRefusal('')
    setNotice('')
    try {
      await api.endListing(listing.id)
      setConfirming(null)
      // Reload rather than patch the one row: ending an offer resumes any
      // store listing paused for it, so a row this page never touched has a
      // new status, and the ended row itself may now fall outside the filter.
      setReloads((n) => n + 1)
    } catch (err) {
      setRefusal(err.message)
      // The question is answered either way: the refusal belongs on the page
      // behind it, where the table it is about still is.
      setConfirming(null)
    } finally {
      setEnding(null)
    }
  }

  // Ends the whole set; reloaded, as `end` is, because every row of the set
  // changed. A marketplace that did not take its ending is said, by row.
  async function endEverywhere(listing) {
    setEndingAllBusy(true)
    setRefusal('')
    setNotice('')
    try {
      const answer = await api.endListingEverywhere(listing.id)
      const failed = (answer.sync ?? []).filter((row) => !row.ok)
      if (failed.length > 0) {
        setRefusal(
          'Ended everywhere, but not yet on the marketplace: ' +
            failed
              .map((row) => `listing #${row.listing_id}: ${row.error ?? 'not sent'}`)
              .join('; '),
        )
      }
      setReloads((n) => n + 1)
    } catch (err) {
      setRefusal(err.message)
    } finally {
      setEndingAll(null)
      setEndingAllBusy(false)
    }
  }

  // Retry is one order check of the listing's connection: it sends every
  // pending and failed listing there, this one among them, and reads new
  // sales. Its answer is said as it came; a check already running is a 409.
  async function retry(listing, connectionId) {
    setRetrying(listing.id)
    setRefusal('')
    setNotice('')
    try {
      const done = await api.checkMarketplace(connectionId)
      setNotice(
        `Checked ${listing.venue_name}: ${done.retried} listing(s) sent again, ` +
          `${done.recorded} sale(s) recorded, ${done.attention} order(s) need attention.` +
          (done.error ? ` Stopped short: ${done.error}` : ''),
      )
      setReloads((n) => n + 1)
    } catch (err) {
      setRefusal(err.message)
    } finally {
      setRetrying(null)
    }
  }

  // `RecordSaleDialog` calls this once the API has already accepted the
  // sale; there is nothing left here to refuse. Reload rather than patch the
  // one row, for the same reason `end` does: recording a sale also ends the
  // listing (`record_sale`), which can resume a store listing this page
  // never touched.
  //
  // `sale.item_codes` is right for a LOT sale too, and is not a null: it
  // comes from the order's item shares, and `order_writes._sync_shares`
  // writes one share per **offered item** -- one for an item listing, one per
  // member for a lot -- so a lot sale names every coin that went out, ordered
  // by code. The lot's own title is not in `SaleRecordedOut` at all; the
  // coins are what the notice can say, and are what a packing slip needs.
  function recorded(sale) {
    setSelling(null)
    setNotice(
      `Recorded ${sale.item_codes.join(', ')} sold to ${sale.buyer} for ` +
        `${sale.net_amount} net.`,
    )
    setReloads((n) => n + 1)
  }

  // Only when there is nothing to show. With rows on screen a failed load
  // is said above them instead: returning it in place of the page would
  // unmount the table, the filters and any open confirmation, and the
  // operator would lose their place at the moment they need it.
  if (error && listings === null) return <p className="error">{error}</p>
  if (listings === null) return <p className="muted">Loading...</p>

  const byId = new Map(listings.map((l) => [l.id, l]))

  /** Whether a row's platform is the web store itself.
   *
   * `is_own_store` from the platform list, not the code `store`. A platform
   * this page could not match reads as false -- see the Record sale guard
   * below for why that direction.
   */
  function isStore(listing) {
    return venues.find((v) => v.code === listing.venue)?.is_own_store === true
  }

  /** Why a row is paused, naming the platform when that listing is on screen. */
  function pausedFor(listing) {
    const id = listing.paused_by_listing_id
    if (id === null || id === undefined) return 'paused'
    const cause = byId.get(id)
    // Without the platform when the listing that paused this one is not in
    // the current result: saying less is right, inventing a platform is not.
    return cause
      ? `paused for listing #${id} on ${cause.venue_name}`
      : `paused for listing #${id}`
  }

  return (
    <section>
      <h1>Listings</h1>
      <p className="muted">
        What is offered for sale. An item is offered in the web store and on the
        marketplaces ccweb manages together, at one price, or on one other platform
        alone; a store listing set aside for an offer elsewhere resumes if that offer
        ends unsold.
      </p>
      {error && <p className="error">{error}</p>}
      {refusal && <p className="error">{refusal}</p>}
      {notice && <p className="notice">{notice}</p>}
      <HelpScope>
        <div className="filter-grid">
          <label data-help="listing_platform_filter">
            Platform{/* */}
            <select value={filters.venue} onChange={filter('venue')}>
              <option value="">All platforms</option>
              {venues.map((v) => (
                <option key={v.code} value={v.code}>
                  {v.name}
                </option>
              ))}
            </select>
          </label>
          <label data-help="listing_format_filter">
            Format{/* */}
            <select value={filters.format} onChange={filter('format')}>
              <option value="">Any format</option>
              {FORMATS.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label data-help="listing_status_filter">
            Status
            {/* Blank is the API's own default: active and paused, which is what
              "on offer" means. `all` is the only way to see ended offers. */}
            <select value={filters.status} onChange={filter('status')}>
              <option value="">On offer</option>
              {STATUSES.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
              <option value="all">All, including ended</option>
            </select>
          </label>
        </div>
      </HelpScope>
      <div className="row">
        {/* The server sends listings oldest first (by id), so the pages are
            Previous and Next, not Newer and Older. */}
        <Pager
          offset={offset}
          shown={listings.length}
          total={total}
          pageSize={PAGE_SIZE}
          onOffset={setOffset}
          earlier="Previous"
          later="Next"
        />
      </div>
      {/* On a phone each row stacks into a card, a line per labeled cell.
          In a help scope for the Sync column and the buttons it adds. */}
      <HelpScope>
        <table className="stacks">
          <thead>
            <tr>
              <th>Platform</th>
              <th>Item or lot</th>
              <th>Title</th>
              <th>Format</th>
              <th>Price</th>
              <th>Cost</th>
              <th>Margin</th>
              <th>Status</th>
              <th>Sync</th>
              <th>Listed</th>
              <th>Link</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {listings.map((l) => {
              const margin = marginPercent(l.price, l.cost_basis)
              const others = l.set_venue_names ?? []
              // The connection Retry checks: the platform's, when it has one.
              const connectionId =
                venues.find((v) => v.code === l.venue)?.connection_id ?? null
              const sentByCcweb = l.sync_state != null
              return (
                <tr key={l.id} className={l.status === 'active' ? '' : 'muted'}>
                  <td data-label="Platform">
                    <div className="cell-scroll">{l.venue_name}</div>
                    {/* The rest of its listing set: the item's other active
                      listings, which sell and end with this one. */}
                    {others.length > 0 && (
                      <div className="cell-scroll muted" data-help="listing_set">
                        also on {others.join(', ')}
                      </div>
                    )}
                  </td>
                  {/* The item's code, or the lot by name and size: a lot
                    listing has no code of its own. */}
                  <SubjectCell listing={l} />
                  <td data-label="Title">
                    <div className="cell-scroll">{l.title}</div>
                  </td>
                  <td data-label="Format">{labelFor(FORMATS, l.format)}</td>
                  <td data-label="Price">
                    {/* One block, so a phone's stacked row puts the prices one
                      under another instead of squeezing them side by side. */}
                    <div className="cell-stack">
                      {l.price} {l.currency}
                      {otherPrices(l) && <div className="muted">{otherPrices(l)}</div>}
                      {discountNote(l) && (
                        <div className="muted">{discountNote(l)}</div>
                      )}
                    </div>
                  </td>
                  <td data-label="Cost">{l.cost_basis ?? UNKNOWN}</td>
                  <td data-label="Margin">{margin === '' ? UNKNOWN : `${margin}%`}</td>
                  <td data-label="Status">
                    {labelFor(STATUSES, l.status)}
                    {l.status === 'paused' && (
                      <span className="muted"> {pausedFor(l)}</span>
                    )}
                    {l.status === 'ended' && END_REASONS[l.end_reason] && (
                      <span className="muted"> {END_REASONS[l.end_reason]}</span>
                    )}
                  </td>
                  {/* Blank for a listing ccweb does not send. The reason a send
                    failed scrolls inside its cell, and is the state's title. */}
                  <td data-label="Sync" data-help="listing_sync">
                    {sentByCcweb && (
                      <div className="cell-stack">
                        <span title={l.sync_error ?? undefined}>
                          {labelFor(SYNC_STATES, l.sync_state)}
                        </span>
                        {l.sync_error && (
                          <div className="cell-scroll muted">{l.sync_error}</div>
                        )}
                      </div>
                    )}
                  </td>
                  <td data-label="Listed">{date(l.listed_at)}</td>
                  <td data-label="Link">
                    {/* Only a web address: the URL is typed by hand, and a
                      `javascript:` one would run in the console when
                      clicked. */}
                    {isWebAddress(l.external_url) && (
                      <div className="cell-scroll">
                        <a href={l.external_url} target="_blank" rel="noreferrer">
                          {l.external_id ?? 'Listing'}
                        </a>
                      </div>
                    )}
                  </td>
                  <td>
                    <div className="row-actions">
                      {/* No Edit on a paused row: it is a store listing set aside
                      for an offer elsewhere, and editing its price while it is
                      out of the shop edits something nobody can see. No Edit
                      or End on an ended one either -- it is history. */}
                      {l.status === 'active' && (
                        <button
                          className="link"
                          onClick={() => {
                            setNotice('')
                            setOpen(l)
                          }}
                        >
                          Edit
                        </button>
                      )}
                      {/* An auction's lot is ended and sold only through its
                      auction -- the API refuses End and Record sale on it --
                      so the row points there instead of offering either. */}
                      {l.auction_id != null && l.status !== 'ended' && (
                        <Link to="/auctions">Auction #{l.auction_id}</Link>
                      )}
                      {/* Ending is permanent: the question comes first, and it
                      names the listing and its platform. */}
                      {l.status !== 'ended' && l.auction_id == null && (
                        <button
                          className="link"
                          disabled={ending !== null}
                          onClick={() => {
                            setNotice('')
                            setConfirming(l)
                          }}
                        >
                          End
                        </button>
                      )}
                      {/* The whole set at once: shown only where there is more
                      than this listing to end. */}
                      {l.status === 'active' &&
                        l.auction_id == null &&
                        others.length > 0 && (
                          <button
                            className="link"
                            data-help="listing_end_everywhere"
                            disabled={endingAllBusy}
                            onClick={() => {
                              setNotice('')
                              setEndingAll(l)
                            }}
                          >
                            End everywhere
                          </button>
                        )}
                      {/* Sends what is waiting, by one check of its marketplace. */}
                      {(l.sync_state === 'pending' || l.sync_state === 'failed') &&
                        connectionId !== null && (
                          <button
                            className="link"
                            data-help="listing_retry"
                            disabled={retrying !== null}
                            onClick={() => retry(l, connectionId)}
                          >
                            {retrying === l.id ? 'Retrying...' : 'Retry'}
                          </button>
                        )}
                      {/* Only an active row: `record_sale` itself refuses a
                      paused or ended listing with "not on offer", and a
                      paused row is a store listing set aside for an offer
                      elsewhere, not something that just sold there.

                      And never on a store row. Recording a sale of a store
                      listing is a second way to sell a shop item -- past the
                      cart, past checkout, minting an "Undisclosed buyer
                      (Web store)" when the buyer is left blank. The API refuses
                      it too (`sales_writes._refuse_store_sale`), and an
                      in-person sale of a shop item is an order on the
                      customer's behalf, from the Sales page. An unmatched
                      platform (the venue list failed to load, and the table
                      still shows) reads as "not the store", the same way
                      `isAuctionHouse` below reads an unmatched one as "not
                      an auction house": guessing the other way would hide
                      the button on every
                      row that legitimately has one.

                      Nor on a listing ccweb sent to a marketplace: the order
                      check records those sales itself. */}
                      {l.status === 'active' &&
                        !isStore(l) &&
                        !sentByCcweb &&
                        l.auction_id == null && (
                          <button
                            className="link"
                            onClick={() => {
                              setNotice('')
                              setSelling(l)
                            }}
                          >
                            Record sale…
                          </button>
                        )}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </HelpScope>
      {listings.length === 0 && (
        <p className="muted">Nothing is offered under those filters.</p>
      )}
      {open !== null && (
        <ListingForm
          listing={open}
          supportsBuyNow={
            venues.find((v) => v.code === open.venue)?.supports_buy_now ?? false
          }
          ownStore={isStore(open)}
          onSaved={saved}
          // A save that lands after Cancel still happened: the row takes the
          // saved version, or its next edit is refused as stale.
          onLateSaved={replaceRow}
          onClose={() => setOpen(null)}
        />
      )}
      {confirming !== null && (
        <EndOfferConfirm
          listing={confirming}
          busy={ending !== null}
          onConfirm={() => end(confirming)}
          onCancel={() => setConfirming(null)}
        />
      )}
      {endingAll !== null && (
        <ConfirmDialog
          question={`End ${subjectOf(endingAll)} everywhere?`}
          confirmLabel="End everywhere"
          busyLabel="Ending..."
          cancelLabel="Keep it offered"
          busy={endingAllBusy}
          onConfirm={() => endEverywhere(endingAll)}
          onCancel={() => setEndingAll(null)}
        >
          <p>
            {subjectOf(endingAll)} is withdrawn from {endingAll.venue_name} and from{' '}
            {(endingAll.set_venue_names ?? []).join(', ')} -- not recorded as sold. A
            marketplace listing is made inactive there. Nothing brings these listings
            back; offering the item again makes new ones.
          </p>
        </ConfirmDialog>
      )}
      {selling !== null && (
        <RecordSaleDialog
          listing={selling}
          // `venues` may not have loaded, or may have failed to (this page
          // shows the listings anyway -- see the load above): an unmatched
          // platform reads as "not an auction house" rather than guessing.
          isAuctionHouse={
            venues.find((v) => v.code === selling.venue)?.kind === 'auction_house'
          }
          onRecorded={recorded}
          // Recorded after Cancel: the sale stands and ended the listing, so
          // the page is read again, as `recorded` does, without the notice.
          onLateRecorded={() => setReloads((n) => n + 1)}
          onClose={() => setSelling(null)}
        />
      )}
    </section>
  )
}
