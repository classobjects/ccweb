// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useState } from 'react'

import { AccessLabel } from '../../AccessLabel'
import { api } from '../../api'
import HelpScope from '../../HelpScope'
import ModalDialog from '../../ModalDialog'
import { accel, useSaveShortcut } from '../../shortcuts'
import { isMoney } from '../../../shared/cents'
import { orNull } from '../../../shared/text'
import { FORMATS, UNKNOWN, priceLabel } from '../listing-labels'
import {
  estimatedFees,
  hasDefaultFees,
  netAfterFees,
  netMarginPercent,
  priceForMarginOnAll,
  suggestedPrice,
} from '../platform-rates'
import { useMounted } from '../../useMounted'
import { useSalesVenues } from '../../useSalesVenues'

/**
 * Offering items for sale: one platform, one format, a price per item.
 *
 * **Or one assembled lot**, which is one thing however many coins are in it.
 * `OfferIn` takes exactly one subject -- a list of `items` or a `lot_id` --
 * and a lot body carries one price, title, description and listing number at
 * the top level rather than a row per coin. This dialog is the same dialog
 * for both because the decision being made is the same one: which platform,
 * which format, what price. It shows one row for the lot, priced as a whole,
 * because that is what is being sold; the coins inside it are the Lots page's
 * business, not this dialog's.
 *
 * `quantity` is never sent for a lot: `ck_listing_lot_quantity_one` caps a lot
 * listing at one unit, and `OfferIn` answers 422 rather than quietly ignoring
 * a second one.
 *
 * One set of platforms for the whole batch, as the API takes it
 * (`OfferIn.venue_ids`): any one platform, or the web store and the
 * platforms ccweb manages (`connected`) together, each item offered on every
 * one at one price (`app.listing_sets`). While a connected platform exists
 * and the subject is items, the platforms are check boxes; a hand-managed
 * platform is still offered on alone, so ticking one clears the rest, and
 * ticking the store or a connected one clears it. A lot goes to one
 * platform, so it keeps the single choice. The whole batch is written or
 * none of it is.
 *
 * Each item's price shows the suggested price, its target / the divisor
 * the server sends (`market_price_divisor`), and the fees and what is kept
 * on each chosen platform. An item already for sale in a set shows the
 * set's price read-only instead (`set_prices` on the titles answer): one
 * price everywhere, changed on the Listings page. A marketplace that refused a listing after the
 * batch was written is named before the dialog closes.
 *
 * Money is handled exactly as it arrives and exactly as it is typed: a
 * decimal string, never parsed into a JavaScript number, because a float
 * cannot hold cents. Amounts are shown without a currency code -- an
 * inventory row carries none, and `shared/format.js`'s `money()` would label
 * them USD whether or not that is true. Every calculation here goes through
 * `../platform-rates.js`.
 *
 * A refusal keeps the dialog open with every refused item named. The API
 * refuses a batch as a whole, so nothing was written and the prices already
 * typed are still the right ones to retry with.
 */

//: Alt+letter for the controls that are not per item. A per-item field
//: cannot carry one: an access key must be unique in the document and these
//: rows repeat. No letter is D, E or F -- Chrome and Edge keep those for the
//: address bar and menus on Windows -- and the test beside this file reads
//: them off the rendered dialog rather than from this table.
const KEYS = {
  venue: 'p',
  format: 'o',
  saleStarts: 'a',
  saleEnds: 'l',
  offer: 's',
  acceptsOffers: 'c',
}

/**
 * What is being offered, as one row each, whichever shape it arrived in.
 *
 * An inventory row and a lot carry their wording under different names --
 * `source_title` against `title`, `total_cost` against `cost_basis` -- and
 * a lot is one row however many coins it holds. Reducing both to this shape
 * here is what lets the form, the pricing and the refusal below be written
 * once. `key` is what the draft table is keyed by, and is prefixed for a lot
 * so a lot id can never collide with an item id.
 */
function subjectsFor(items, lot) {
  if (lot) {
    return [
      {
        key: `lot-${lot.id}`,
        label: lot.title,
        title: lot.title,
        description: lot.description ?? '',
        cost: lot.cost_basis,
        // What the owner means to ask, from the Lots page.
        price: lot.asking_price ?? '',
        // A lot has no value of its own; its members' are on the Lots page.
        value: null,
      },
    ]
  }
  return items.map((item) => ({
    key: String(item.id),
    itemId: item.id,
    label: item.item_code,
    title: item.source_title ?? '',
    description: item.description ?? '',
    cost: item.total_cost,
    // The target price the item editor records -- the other number a price
    // is set against. A search row and the item detail both carry it.
    value: item.numismatic_value ?? null,
  }))
}

/**
 * Whether a platform may stand beside others in one offer: the web store,
 * or a platform ccweb manages (`SalesVenueOut.connected`). Any other is
 * hand-managed and offered on alone.
 */
const joins = (venue) => venue.is_own_store || venue.connected === true

/** A title's length as the server counts it: characters, once trimmed. */
const titleLength = (title) => [...title.trim()].length

/**
 * What the form holds for one subject before anything is typed.
 *
 * `startedAs` is the title the row opened with, kept so a suggested title
 * that arrives later replaces only a title nobody has edited. It is never
 * sent: the request body is built field by field below.
 */
const draftFor = (subject) => ({
  price: subject.price ?? '',
  other: '',
  discount: '',
  title: subject.title,
  startedAs: subject.title,
  description: subject.description,
  external_id: '',
})

/**
 * The dialog that offers `items`, or the one `lot`, on a chosen platform.
 *
 * `skipped` is how many selected items could not be shown here, said so
 * they are not taken as offered. A row with no valid price stops the offer
 * before it is sent. `onOffered` gets the listings the batch made; a
 * refusal keeps the dialog open with what was typed, and `onClose` leaves
 * with nothing offered.
 */
export default function OfferDialog({
  items = [],
  lot = null,
  skipped = 0,
  onOffered,
  onClose,
}) {
  const { venues, error: venuesError } = useSalesVenues()
  // The chosen platforms, by code, in the order they were ticked.
  const [picked, setPicked] = useState([])
  // `MARKET_PRICE_DIVISOR`, from the titles answer; '' until it arrives.
  const [divisor, setDivisor] = useState('')
  // Per item id, the set it is already for sale in: `{price, venue_names}`.
  // One price everywhere: such an item is offered at that price, shown
  // read-only, and changed only on the Listings page.
  const [setPrices, setSetPrices] = useState({})
  // A written batch some marketplace did not take: `{listings, failed}`,
  // shown until Done, which hands the listings on as a clean batch would.
  const [sent, setSent] = useState(null)
  const [format, setFormat] = useState(FORMATS[0][0])
  const [rows, setRows] = useState(() =>
    Object.fromEntries(
      subjectsFor(items, lot).map((subject) => [subject.key, draftFor(subject)]),
    ),
  )
  // Per item id, the shorter title built from its facts (`short_titles`).
  const [shortTitles, setShortTitles] = useState({})
  // The margin "Fill blank prices" works to, and what the last fill did.
  const [margin, setMargin] = useState('20')
  // A sale's first and last days, as `YYYY-MM-DD` or empty, for every row
  // given a discount price. One run of days for the batch, as one platform
  // and one format are: a different run for one listing is its Edit.
  const [saleStarts, setSaleStarts] = useState('')
  const [saleEnds, setSaleEnds] = useState('')
  // Whether the store takes buyers' offers on what this batch offers: one
  // choice for the batch, as the platform and format are.
  const [acceptsOffers, setAcceptsOffers] = useState(false)
  const [filled, setFilled] = useState('')
  const [offerError, setOfferError] = useState('')
  const error = offerError || venuesError
  const [refused, setRefused] = useState([])
  const [offering, setOffering] = useState(false)

  // Guards offer()'s continuation once the request settles: Cancel (and
  // Escape, which ModalDialog routes to onClose) can unmount this dialog
  // while the batch is still in flight.
  const mounted = useMounted()

  // The public title each item starts from, composed from what the record
  // says it is (`app/offer_titles.py`) -- not `source_title`, the seller's
  // wording from the purchase, which is often "1" or "$1 Bill" and would
  // otherwise go onto eBay as typed. Only a title nobody has touched yet is
  // replaced: the answer can land after the operator started typing. A lot
  // keeps its own title, which the owner wrote when assembling it.
  const [titlesFailed, setTitlesFailed] = useState(false)
  const itemIds = lot ? '' : items.map((item) => item.id).join(',')
  useEffect(() => {
    if (itemIds === '') return undefined
    let canceled = false
    api
      .getOfferTitles(itemIds.split(',').map(Number))
      .then((answer) => {
        if (canceled) return
        const { titles, market_price_divisor: divisorSent, set_prices: sets } = answer
        setShortTitles(answer.short_titles ?? {})
        setDivisor(divisorSent ?? '')
        setSetPrices(sets ?? {})
        setRows((current) => {
          const next = { ...current }
          Object.entries(titles).forEach(([id, title]) => {
            const draft = next[id]
            if (draft && draft.title === draft.startedAs) {
              next[id] = { ...draft, title }
            }
          })
          return next
        })
      })
      .catch(() => !canceled && setTitlesFailed(true))
    return () => {
      canceled = true
    }
  }, [itemIds])

  // `offer` is a function declaration below, hoisted for the whole component
  // scope. Disabled while a batch is in flight, so holding Ctrl+S cannot send
  // a second one behind the first -- which, for offers, would be a second set
  // of listings rather than a harmless repeat.
  useSaveShortcut(offer, !offering)

  // Check boxes while items could go to several platforms: some platform is
  // connected.
  const several = venues.some((v) => v.connected === true)
  const chosenVenues = picked
    .map((code) => venues.find((v) => v.code === code))
    .filter(Boolean)
  // The platform whose rules the batch's own fields follow: the store when it
  // is one of those chosen -- Buy It Now, a minimum offer, a discount and
  // Accepts offers are the store's alone beside a marketplace
  // (`routers.offers._takes_store_only`) -- else the one chosen.
  const chosen = chosenVenues.find((v) => v.is_own_store) ?? chosenVenues[0] ?? null
  // The chosen marketplace that takes the shortest title, if any has a limit
  // (`SalesVenueOut.title_max`): a title that fits it fits them all.
  const strictest = chosenVenues
    .filter((v) => v.title_max)
    .reduce((a, b) => (a && a.title_max <= b.title_max ? a : b), null)
  const tooLong = (title) =>
    strictest !== null && titleLength(title) > strictest.title_max
  // A listing number is one platform's own, so it is asked only for one.
  const onOne = chosenVenues.length <= 1
  // Ticking a hand-managed platform clears the rest; ticking the store or a
  // connected platform clears a hand-managed one.
  function tick(venue, checked) {
    setPicked((current) => {
      if (!checked) return current.filter((code) => code !== venue.code)
      if (!joins(venue)) return [venue.code]
      const kept = current.filter((code) => {
        const other = venues.find((v) => v.code === code)
        return other !== undefined && joins(other)
      })
      return [...kept, venue.code]
    })
  }
  // The price this format carries beside its own (`app.listing_prices`): an
  // auction's Buy It Now, where the platform offers one, or a fixed-price
  // listing's minimum offer. Its key and the column's heading.
  const other =
    format === 'auction'
      ? chosen?.supports_buy_now
        ? ['buy_now_price', 'Buy It Now']
        : null
      : ['minimum_offer', 'Minimum offer']
  // A sale is the store's own, at a fixed price: other platforms run theirs
  // (`app.listing_prices`).
  const sale = chosen?.is_own_store === true && format === 'fixed_price'
  // Buyers' offers come through the store, for one item at a time: never on
  // a lot (`routers.offers.refuse_accepting_offers`).
  const offerable = sale && !lot
  const subjects = subjectsFor(items, lot)
  // The draft for one subject. An item this dialog was handed after it opened
  // has none yet, and reading through `undefined` would take the whole editor
  // down; a blank draft instead has no price, so that item is named in the
  // refusal below rather than offered at some invented figure.
  const rowFor = (subject) => rows[subject.key] ?? draftFor(subject)
  // The set an item is already for sale in, or null: its price is the one
  // every listing of it carries (spec, *One price*), so it is not asked.
  const forSale = (subject) => {
    if (!lot) return setPrices[subject.key] ?? null
    if ((lot.offered_on ?? []).length === 0) return null
    return { price: lot.offered_price, venue_names: lot.offered_on }
  }
  // What a subject is offered at: its set's price, else the price typed.
  const priceOf = (subject) => forSale(subject)?.price ?? rowFor(subject).price
  const set = (subject, key) => (e) =>
    setRows((current) => ({
      ...current,
      // Read out of `current`, not out of the render's `rows`: two keystrokes
      // batched into one update would otherwise both start from the older
      // draft and the first of them would be lost.
      [subject.key]: {
        ...(current[subject.key] ?? draftFor(subject)),
        [key]: e.target.value,
      },
    }))

  const setTitle = (subject, title) =>
    set(subject, 'title')({ target: { value: title } })

  // Each blank price set to the lowest that leaves the margin asked for
  // after this platform's fees. A price already typed is never touched,
  // and an item with no cost recorded is left blank: there is nothing
  // to work a margin from, and it is counted so the gap is seen.
  function fillPrices() {
    // The margin asked for is after a platform's fees: with none chosen
    // there are no fees to work to, and a price filled for none would fall
    // short once one is. Said on the press rather than by a dead button.
    if (!chosen) {
      setFilled('Choose a platform first: the margin is worked out after its fees.')
      return
    }
    // A margin no price can reach -- blank, not a number, 100 or more, or
    // more than a platform's rates leave room for -- fills nothing. On
    // several platforms at one price, the price must leave it on each.
    if (priceForMarginOnAll('1.00', margin, chosenVenues) === '') {
      const whose =
        chosenVenues.length === 1
          ? `${chosen.name}'s fees leave`
          : "every chosen platform's fees leave"
      setFilled(`The margin must be a number from 0 up to 100 that ${whose} room for.`)
      return
    }
    const filled = {}
    let uncosted = 0
    for (const subject of subjects) {
      const draft = rowFor(subject)
      if (draft.price.trim() !== '' || forSale(subject)) continue
      const price = priceForMarginOnAll(subject.cost, margin, chosenVenues)
      if (price === '') uncosted += 1
      else filled[subject.key] = { ...draft, price }
    }
    setRows((current) => ({ ...current, ...filled }))
    const count = Object.keys(filled).length
    setFilled(
      `${count} price(s) filled.` +
        (uncosted > 0 ? ` ${uncosted} left blank: no cost to work a margin from.` : ''),
    )
  }

  async function offer() {
    if (chosenVenues.length === 0) {
      setOfferError('Choose a platform to offer these on.')
      return
    }
    // Said here rather than left to the API, whose refusal for a blank price
    // is a schema complaint about a Decimal -- true, and no help to someone
    // who has not filled a row in yet.
    const unpriced = subjects.filter((subject) => !isMoney(priceOf(subject)))
    if (unpriced.length > 0) {
      setOfferError(
        `${priceLabel(format)} must be an amount like 189.00: ${unpriced
          .map((subject) => subject.label)
          .join(', ')}`,
      )
      return
    }
    // The server refuses it too; said here before anything is sent.
    const overlong = subjects.filter((subject) => tooLong(rowFor(subject).title))
    if (overlong.length > 0) {
      setOfferError(
        `Shorten the title: ${strictest.name} allows ${strictest.title_max} characters: ${overlong
          .map((subject) => subject.label)
          .join(', ')}`,
      )
      return
    }
    // The other price may be left empty, but what is typed must be money.
    const misPriced = other
      ? subjects.filter((subject) => {
          const typed = rowFor(subject).other.trim()
          return typed !== '' && !isMoney(typed)
        })
      : []
    if (misPriced.length > 0) {
      setOfferError(
        `${other[1]} must be an amount like 189.00, or empty: ${misPriced
          .map((subject) => subject.label)
          .join(', ')}`,
      )
      return
    }
    // Sent only where this format carries it and something was typed: left
    // out, the listing has no such price.
    const otherOf = (draft) =>
      other && draft.other.trim() !== '' ? { [other[0]]: draft.other.trim() } : {}
    // A discount, likewise, may be left empty; what is typed must be money.
    const misDiscounted = sale
      ? subjects.filter((subject) => {
          const typed = rowFor(subject).discount.trim()
          return typed !== '' && !isMoney(typed)
        })
      : []
    if (misDiscounted.length > 0) {
      setOfferError(
        `Discount price must be an amount like 189.00, or empty: ${misDiscounted
          .map((subject) => subject.label)
          .join(', ')}`,
      )
      return
    }
    const discounted = sale
      ? subjects.filter((subject) => rowFor(subject).discount.trim() !== '')
      : []
    if (sale && discounted.length === 0 && (saleStarts !== '' || saleEnds !== '')) {
      setOfferError('A sale date needs a discount price on at least one row.')
      return
    }
    // Calendar days as `YYYY-MM-DD` compare as text.
    if (sale && saleStarts !== '' && saleEnds !== '' && saleStarts > saleEnds) {
      setOfferError('The sale cannot start after it ends.')
      return
    }
    // A row's discount and the batch's days, sent only with a discount typed.
    const discountOf = (draft) =>
      sale && draft.discount.trim() !== ''
        ? {
            discount_price: draft.discount.trim(),
            ...(saleStarts !== '' ? { discount_starts: saleStarts } : {}),
            ...(saleEnds !== '' ? { discount_ends: saleEnds } : {}),
          }
        : {}
    // The web store sells at a fixed price through checkout: an auction there
    // could neither be bought in the shop nor recorded as sold, and the
    // server refuses it.
    if (chosen?.is_own_store && format !== 'fixed_price') {
      setOfferError(
        'The web store sells at a fixed price through checkout: choose Fixed price, or another platform for an auction.',
      )
      return
    }
    // A lot in the web store at a fixed price is shown to buyers by this
    // title alone, and the server refuses it blank. Said here, where the
    // title is typed, rather than left to that refusal.
    if (
      lot &&
      chosen?.is_own_store &&
      format === 'fixed_price' &&
      rowFor(subjects[0]).title.trim() === ''
    ) {
      setOfferError('Give the lot a title: it is the only name a buyer sees.')
      return
    }
    // Numbers, like `OfferIn.venue_ids`: Pydantic v2 does not coerce "7".
    const venue_ids = chosenVenues.map((v) => v.id)
    setOffering(true)
    setOfferError('')
    setRefused([])
    try {
      // Exactly one subject, the way `OfferIn._one_subject` requires it. A
      // lot body carries no `items` key at all rather than an empty list:
      // the schema forbids the pair, and an empty list happens to slip past
      // that check today only because it is falsy.
      const batch = await api.createOffers(
        lot
          ? {
              venue_ids,
              format,
              // A number, like `OfferIn.lot_id`: Pydantic v2 does not
              // coerce "7" and answers 422.
              lot_id: lot.id,
              price: String(priceOf(subjects[0])).trim(),
              ...otherOf(rowFor(subjects[0])),
              ...discountOf(rowFor(subjects[0])),
              title: rowFor(subjects[0]).title.trim(),
              description: rowFor(subjects[0]).description,
              external_id: onOne ? orNull(rowFor(subjects[0]).external_id) : null,
            }
          : {
              venue_ids,
              format,
              // Sent only when ticked: left out, the listings take no offers.
              ...(offerable && acceptsOffers ? { accepts_offers: true } : {}),
              items: subjects.map((subject) => {
                const draft = rowFor(subject)
                return {
                  // A number, like `OfferItemIn.item_id`: Pydantic v2 does
                  // not coerce "7" and answers 422.
                  item_id: subject.itemId,
                  price: String(priceOf(subject)).trim(),
                  ...otherOf(draft),
                  ...discountOf(draft),
                  title: draft.title.trim(),
                  // Sent as typed, including empty: `description` is NOT
                  // NULL on the row, and an empty string is how the wording
                  // is left blank.
                  description: draft.description,
                  // One platform's own number: none when offered on several.
                  external_id: onOne ? orNull(draft.external_id) : null,
                }
              }),
            },
      )
      if (!mounted.current) return
      // A marketplace that did not take its listing is named before the
      // dialog closes: the batch stands, and the owner should know which.
      const failed = (batch.sync ?? []).filter((row) => !row.ok)
      if (failed.length > 0) {
        setSent({ listings: batch.listings, failed })
        return
      }
      onOffered(batch.listings)
    } catch (err) {
      if (!mounted.current) return
      setOfferError(err.message)
      // The per-item reasons, when the refusal has any. The race case is a
      // 409 with an empty list and a message that stands on its own, so this
      // must not insist on finding items to name.
      setRefused(err.body?.refused ?? [])
    } finally {
      if (mounted.current) setOffering(false)
    }
  }

  // A lot is named rather than counted: "Offer 1 item(s) for sale" would be
  // true of a three-coin lot and would read as a single coin.
  const label = lot
    ? `Offer the lot ${lot.title} for sale`
    : `Offer ${items.length} item(s) for sale`
  const action = lot ? 'Offer the lot for sale' : `Offer ${items.length} for sale`
  const buttonText = offering ? 'Offering...' : action

  // What the dialog holds, set inside its help scope below.
  const body = (
    <>
      <h2>{label}</h2>
      {error && <p className="error">{error}</p>}
      {refused.length > 0 && (
        <ul className="error">
          {refused.map((item) => (
            <li key={item.item_code}>
              {item.item_code}: {item.reason}
            </li>
          ))}
        </ul>
      )}
      {titlesFailed && (
        <p className="muted">
          Suggested titles could not be loaded, so each title is the wording from the
          purchase. Check it before offering.
        </p>
      )}
      {skipped > 0 && (
        <p className="muted">
          {skipped} other selected item(s) are not on this page, so they are not offered
          here.
        </p>
      )}
      <div className="filter-grid">
        {several ? (
          <fieldset className="offer-platforms" data-help="offer_platforms">
            <legend>Platforms</legend>
            {venues.map((v) => (
              <label key={v.code} className="checkbox">
                <input
                  type="checkbox"
                  checked={picked.includes(v.code)}
                  onChange={(e) => tick(v, e.target.checked)}
                />
                {v.name}
                {!joins(v) && <span className="muted"> (alone)</span>}
              </label>
            ))}
          </fieldset>
        ) : (
          <label data-help="offer_platform">
            <AccessLabel text="Platform" accessKey={KEYS.venue} />
            <select
              value={picked[0] ?? ''}
              onChange={(e) => setPicked(e.target.value === '' ? [] : [e.target.value])}
              {...accel(KEYS.venue)}
            >
              <option value="">Choose a platform</option>
              {venues.map((v) => (
                <option key={v.code} value={v.code}>
                  {v.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label data-help="offer_format">
          <AccessLabel text="Format" accessKey={KEYS.format} />
          <select
            value={format}
            onChange={(e) => setFormat(e.target.value)}
            {...accel(KEYS.format)}
          >
            {FORMATS.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
        {sale && (
          <>
            <label data-help="discount_starts">
              <AccessLabel text="Sale starts" accessKey={KEYS.saleStarts} />
              <input
                type="date"
                value={saleStarts}
                onChange={(e) => setSaleStarts(e.target.value)}
                {...accel(KEYS.saleStarts)}
              />
            </label>
            <label data-help="discount_ends">
              <AccessLabel text="Sale ends" accessKey={KEYS.saleEnds} />
              <input
                type="date"
                value={saleEnds}
                onChange={(e) => setSaleEnds(e.target.value)}
                {...accel(KEYS.saleEnds)}
              />
            </label>
          </>
        )}
        {offerable && (
          <label className="checkbox" data-help="accepts_offers">
            <input
              type="checkbox"
              checked={acceptsOffers}
              onChange={(e) => setAcceptsOffers(e.target.checked)}
              {...accel(KEYS.acceptsOffers)}
            />
            <AccessLabel text="Accepts offers" accessKey={KEYS.acceptsOffers} />
          </label>
        )}
      </div>
      <div className="row">
        <label data-help="offer_margin">
          Margin after fees, %{/* */}
          <input
            inputMode="decimal"
            size={5}
            value={margin}
            onChange={(e) => setMargin(e.target.value)}
          />
        </label>
        <button type="button" onClick={fillPrices}>
          Fill blank prices
        </button>
        {filled && <output className="notice">{filled}</output>}
      </div>
      {/* On a phone each row stacks into a card, a line per labeled cell. */}
      <table className="stacks offer-rows">
        <thead>
          <tr>
            <th>{lot ? 'Lot' : 'Item'}</th>
            <th>{priceLabel(format)}</th>
            {other && <th>{other[1]}</th>}
            {sale && <th>Discount price</th>}
            <th>Title</th>
            <th>Description</th>
            {onOne && <th>Listing number</th>}
            <th>Cost</th>
            <th>Target</th>
            <th>Fees</th>
            <th>Net</th>
            <th>Margin</th>
          </tr>
        </thead>
        <tbody>
          {subjects.map((subject) => {
            const draft = rowFor(subject)
            const inSet = forSale(subject)
            const price = priceOf(subject)
            const overlong = tooLong(draft.title)
            const shorter = lot ? '' : (shortTitles[subject.key] ?? '')
            const suggested = inSet ? '' : suggestedPrice(subject.value, divisor)
            // One figure for one platform; a line per platform, named, for
            // several -- each keeps a different share of the one price.
            const each = (figure, shown = (value) => value) => {
              if (chosenVenues.length <= 1) {
                const value = figure(chosen)
                return value === '' ? UNKNOWN : shown(value)
              }
              return (
                <div className="cell-stack">
                  {chosenVenues.map((v) => {
                    const value = figure(v)
                    return (
                      <div key={v.code}>
                        {v.name}: {value === '' ? UNKNOWN : shown(value)}
                      </div>
                    )
                  })}
                </div>
              )
            }
            return (
              <tr key={subject.key}>
                {/* An item's code read whole; a lot's title scrolls. */}
                {lot ? (
                  <td className="mono" data-label="Lot">
                    <div className="cell-scroll">{subject.label}</div>
                  </td>
                ) : (
                  <td className="mono item-code" data-label="Item">
                    {subject.label}
                  </td>
                )}
                <td data-help="offer_price" data-label={priceLabel(format)}>
                  {/* Already for sale: its set's price, shown and not asked --
                      one price everywhere, changed on the Listings page.
                      Otherwise text, not number: money crosses the API as a
                      decimal string and a number input hands back a float. */}
                  {inSet ? (
                    <div className="cell-stack">
                      <strong>{inSet.price}</strong>
                      <div className="muted">
                        Already for sale at {inSet.price} on{' '}
                        {inSet.venue_names.join(', ')}; the new platform uses the same
                        price. Change the price on the Listings page.
                      </div>
                    </div>
                  ) : (
                    <input
                      inputMode="decimal"
                      aria-label={`${priceLabel(format)} for ${subject.label}`}
                      value={price}
                      onChange={set(subject, 'price')}
                    />
                  )}
                  {/* The target / the divisor: one price that leaves about
                      the target once a marketplace's fees are taken. */}
                  {suggested !== '' && (
                    <div className="muted">
                      Suggested {suggested} ({subject.value} / {divisor})
                    </div>
                  )}
                </td>
                {other && (
                  <td data-help={other[0]} data-label={other[1]}>
                    <input
                      inputMode="decimal"
                      aria-label={`${other[1]} for ${subject.label}`}
                      value={draft.other}
                      onChange={set(subject, 'other')}
                    />
                  </td>
                )}
                {sale && (
                  <td data-help="discount_price" data-label="Discount price">
                    <input
                      inputMode="decimal"
                      aria-label={`Discount price for ${subject.label}`}
                      value={draft.discount}
                      onChange={set(subject, 'discount')}
                    />
                  </td>
                )}
                <td data-help="offer_title" data-label="Title">
                  <div className="cell-stack">
                    <textarea
                      rows={2}
                      aria-label={`Title for ${subject.label}`}
                      value={draft.title}
                      aria-invalid={overlong}
                      aria-describedby={
                        strictest ? `title-size-${subject.key}` : undefined
                      }
                      // One line of text, however many it is shown on.
                      onChange={(e) =>
                        setTitle(subject, e.target.value.replace(/[\r\n]+/g, ' '))
                      }
                    />
                    {strictest && (
                      <div
                        id={`title-size-${subject.key}`}
                        className={overlong ? 'error' : 'muted'}
                      >
                        {overlong
                          ? `Too long: ${titleLength(draft.title)} characters. ${strictest.name} allows ${strictest.title_max}.`
                          : `${titleLength(draft.title)} of ${strictest.title_max} characters (${strictest.name})`}
                      </div>
                    )}
                    {overlong && shorter !== '' && !tooLong(shorter) && (
                      <button
                        type="button"
                        className="link"
                        onClick={() => setTitle(subject, shorter)}
                      >
                        Use: {shorter}
                      </button>
                    )}
                  </div>
                </td>
                <td data-help="offer_description" data-label="Description">
                  <textarea
                    rows={2}
                    aria-label={`Description for ${subject.label}`}
                    value={draft.description}
                    onChange={set(subject, 'description')}
                  />
                </td>
                {onOne && (
                  <td data-help="offer_listing_number" data-label="Listing number">
                    <input
                      aria-label={`Listing number for ${subject.label}`}
                      value={draft.external_id}
                      onChange={set(subject, 'external_id')}
                      placeholder="the platform's own number"
                    />
                  </td>
                )}
                <td data-label="Cost">{subject.cost ?? UNKNOWN}</td>
                <td data-label="Target">{subject.value ?? UNKNOWN}</td>
                {/* Blank rather than zero when nobody has recorded what this
                    platform charges: "free" and "not looked up" are
                    different facts. */}
                <td data-label="Fees">{each((v) => estimatedFees(price, v))}</td>
                <td data-label="Net">{each((v) => netAfterFees(price, v))}</td>
                <td data-label="Margin">
                  {each(
                    (v) => netMarginPercent(price, subject.cost, v),
                    (value) => `${value}%`,
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {chosenVenues.some(hasDefaultFees) && (
        <p className="muted">
          Fees are this platform&apos;s recorded defaults, not a quote from the
          platform.
        </p>
      )}
      {several && (
        <p className="muted">
          The web store and the platforms ccweb manages are offered on together, at one
          price. A platform marked alone is offered on by itself: ticking it clears the
          others.
        </p>
      )}
      <div className="row">
        <button disabled={offering} onClick={offer} {...accel(KEYS.offer)}>
          <AccessLabel text={buttonText} accessKey={KEYS.offer} />
        </button>
        <button className="link" onClick={onClose}>
          Cancel
        </button>
      </div>
    </>
  )

  // The batch was written, and some marketplace did not take its listing:
  // said here, by platform, before the dialog closes.
  if (sent !== null) {
    const venueOf = (id) =>
      sent.listings.find((listing) => listing.id === id)?.venue_name ?? 'its platform'
    return (
      <ModalDialog label={label} onClose={() => onOffered(sent.listings)} wide>
        <h2>{label}</h2>
        <p className="notice">
          Offered. These listings did not reach their marketplace; a refused one has
          ended, and any other is tried again by the next order check or Retry on the
          Listings page.
          {lot &&
            ' A lot refused everywhere it was offered is back under Assembling, to put right and offer again.'}
        </p>
        <ul className="error">
          {sent.failed.map((row) => (
            <li key={row.listing_id}>
              Listing #{row.listing_id} on {venueOf(row.listing_id)}:{' '}
              {row.error ?? 'not sent'}
            </li>
          ))}
        </ul>
        <div className="row">
          <button onClick={() => onOffered(sent.listings)}>Done</button>
        </div>
      </ModalDialog>
    )
  }

  return (
    <ModalDialog label={label} onClose={onClose} wide>
      <HelpScope>{body}</HelpScope>
    </ModalDialog>
  )
}
