// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../../api'
import EndOfferConfirm from '../EndOfferConfirm'
import {
  FORMATS,
  ON_OFFER,
  STATUSES,
  UNKNOWN,
  discountNote,
  isLot,
  labelFor,
  otherPrices,
} from '../listing-labels'
import SubjectCell from '../SubjectCell'
import OfferDialog from './OfferDialog'
import { date } from '../../../shared/format'
import { useRequest } from '../../../shared/useRequest'
import { useSalesVenues } from '../../useSalesVenues'
import { isWebAddress } from '../../web-address'

/**
 * A listing's open buyers' offers, as a link to them on the Offers page;
 * an active listing that accepts offers with none open says so; any other
 * says nothing.
 */
function OpenOffers({ listing, count }) {
  if (count > 0) {
    return (
      <Link to={`/buyer-offers?listing_id=${listing.id}`}>
        {count} open {count === 1 ? 'offer' : 'offers'}
      </Link>
    )
  }
  if (listing.accepts_offers && listing.status === 'active') {
    return <div className="muted">Accepts offers; none open</div>
  }
  return null
}

/**
 * Where this item is offered, where it has been, and the two things that may
 * be done about it.
 *
 * Beside the sale history and for the same reason: a sale is what happened,
 * an offer is what is being asked. Both are read from the server rather than
 * kept in the editor's draft -- this panel never sets a listing's status.
 * `app/offering_writes.py` is the only writer of status and of the claim that
 * keeps an item offered in one place at a time, so ending an offer goes
 * through its own endpoint, which also resumes the store listing that was
 * paused for it.
 *
 * Money is shown exactly as it arrives -- a decimal string with the currency
 * the API sent -- and never parsed into a number.
 *
 * `onChanged` is called after an offer is made or ended: both change what the
 * server says about the item -- `sale_state`, which decides whether the editor
 * asks for a change to be acknowledged -- and the editor above would otherwise
 * carry on with what it read before.
 */
export default function OffersPanel({ item, onChanged }) {
  // Read again after a write: ending one offer can resume another, and both
  // rows are on this panel. Ended ones included: where this item has been
  // offered before, and for how much, is half of what this panel is for.
  const offers = useRequest(item.id, () =>
    api.listListings({ item_id: item.id, status: 'all' }),
  )
  const listings = offers.data ?? null

  // Buyers' open offers on this item's store listings, counted per listing
  // and linked to the Offers page. Asked for only once a listing accepts
  // them; one turned off leaves its open ones to run out, and the Offers
  // page still lists those.
  const accepting = listings?.some((l) => l.accepts_offers === true) ?? false
  const buyerOffers = useRequest(accepting ? `${item.id}` : null, () =>
    api.listBuyerOffers({ status: 'open', item_id: item.id }),
  )
  const openOffers = {}
  for (const offer of buyerOffers.data?.rows ?? []) {
    openOffers[offer.listing_id] = (openOffers[offer.listing_id] ?? 0) + 1
  }

  // Which platforms are the business's own store. `ListingOut` says which
  // platform a listing is on but not whether that platform is the shop, and
  // the difference decides whether this item may be offered at all -- so it
  // is read from the platforms themselves rather than guessed from a code.
  //
  // `null` until they are known -- see `heldElsewhere` below, which reads
  // that as "not known to be held anywhere else" rather than as "nowhere".
  // A platform list that did not arrive stays unknown, and its error is said
  // out loud: it must not quietly decide that this item can be offered
  // nowhere.
  const platforms = useSalesVenues()
  const ownStore = platforms.loaded
    ? new Set(platforms.venues.filter((v) => v.is_own_store).map((v) => v.code))
    : null

  const [endError, setEndError] = useState('')
  const error = endError || offers.error || platforms.error || buyerOffers.error
  const [ending, setEnding] = useState(null)
  const [busy, setBusy] = useState(false)
  const [offering, setOffering] = useState(false)

  async function end() {
    setBusy(true)
    setEndError('')
    try {
      await api.endListing(ending.id)
      setEnding(null)
      offers.reload()
      buyerOffers.reload()
      onChanged?.()
    } catch (err) {
      setEndError(err.message)
      setEnding(null)
    } finally {
      setBusy(false)
    }
  }

  if (listings === null) {
    return (
      <div className="offers-panel">
        <h3>Offers</h3>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading...</p>}
      </div>
    )
  }

  // An item held on ANOTHER platform is the one case the writer refuses
  // outright -- "is active on eBay, listing #14: end it first" -- and the only
  // one worth hiding the button for.
  //
  // The shop is not such a case, and this is the flow the spec designs
  // (`docs/specs/selling-design.md`): offering an item that is active in the
  // web store PAUSES that store listing with `paused_by_listing_id` set, and
  // ending the new offer brings it back. Hiding the button here would make
  // moving an item from the shop to eBay an End followed by an Offer, which
  // destroys the very store listing the pause exists to preserve. Offering a
  // shop item in the shop again is refused too, but per item and by the
  // server -- `OfferDialog` shows that refusal in place, with the prices
  // already typed still there.
  //
  // Until the platforms are known, nothing is known to hold it elsewhere: the
  // button shows, and a platform that cannot take the item refuses it by name.
  const heldElsewhere =
    ownStore !== null &&
    listings.some((l) => ON_OFFER.includes(l.status) && !ownStore.has(l.venue))

  // A coin inside an offered lot is the other case the writer refuses
  // outright -- "is in lot #3, which is offered: end or dissolve the lot
  // before offering it on its own" (`offering_writes._refuse_grouped`).
  //
  // Unlike the rule above this one does not depend on the platform, and the
  // shop is NOT an exception to it. The shop exception exists because
  // offering an item that is active in the web store pauses that store
  // listing and ending the offer brings it back. A lot listing cannot take
  // part in that: pausing it would pause every member's claim, and settling
  // the new sale would dissolve the lot and leave every other coin listed
  // with nothing offering it. So the lot is refused on every platform, the
  // shop included, and the button must not appear for any of them.
  //
  // Read off the listing rather than off the item: the panel already has the
  // rows, and `sales_lot_id` is the same field `ck_listing_item_xor_lot`
  // makes exclusive with `inventory_item_id`. It also needs no `ownStore`,
  // so it is right from the first render rather than once platforms arrive.
  //
  // **It rests on one invariant, and the invariant is worth naming.** The
  // real question is present tense -- does a claim still hold this coin --
  // and the rows are a past-tense list of every offer this coin has ever
  // been part of. `ON_OFFER.includes(l.status)` stands in for the claim
  // because a lot member's claim is released only when the whole lot
  // listing ends: `offering_writes._end` releases every membership and every
  // claim together, and `lot_writes` refuses any membership change once a
  // lot leaves `assembling`, so there is no path that frees one coin while
  // its lot listing stays live. Add such a path and this hides the Offer
  // button on a coin that is free. The fix then is to ask the coin's own
  // claim rather than its lot listing's status.
  const heldInLot = listings.some((l) => ON_OFFER.includes(l.status) && isLot(l))

  return (
    <div className="offers-panel">
      <h3>Offers</h3>
      {error && <p className="error">{error}</p>}
      {listings.length === 0 && <p className="muted">Not offered anywhere yet.</p>}
      {listings.length > 0 && (
        // On a phone each row stacks into a card, a line per labeled cell.
        <table className="stacks">
          <thead>
            <tr>
              <th>Platform</th>
              <th>Item or lot</th>
              <th>Price</th>
              <th>Format</th>
              <th>Status</th>
              <th>Listed</th>
              <th>Ended</th>
              <th>Link</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {listings.map((l) => (
              <tr key={l.id} className={l.status === 'active' ? '' : 'muted'}>
                <td data-label="Platform">
                  <div className="cell-scroll">{l.venue_name}</div>
                </td>
                {/* What this offer is *of*. A lot listing offers a group, not
                    this one coin, and without this the group's
                    price reads as the coin's -- "1000.00" against a coin
                    the owner paid 500 for. `subjectOf` names a lot by its
                    title and size, the same way the Listings page, the end
                    confirmation and the record-sale dialog all name one. */}
                <SubjectCell listing={l} />
                <td data-label="Price">
                  {/* One block: on a phone the prices stack, not squeeze. */}
                  <div className="cell-stack">
                    {l.price} {l.currency}
                    {otherPrices(l) && <div className="muted">{otherPrices(l)}</div>}
                    {discountNote(l) && <div className="muted">{discountNote(l)}</div>}
                  </div>
                </td>
                <td data-label="Format">{labelFor(FORMATS, l.format)}</td>
                <td data-label="Status">
                  <div className="cell-stack">
                    <div>{labelFor(STATUSES, l.status)}</div>
                    <OpenOffers listing={l} count={openOffers[l.id] ?? 0} />
                  </div>
                </td>
                <td data-label="Listed">{date(l.listed_at)}</td>
                <td data-label="Ended">{l.ended_at ? date(l.ended_at) : UNKNOWN}</td>
                <td data-label="Link">
                  {/* A stored address of another scheme -- `javascript:` --
                      would run in the console when clicked. */}
                  {isWebAddress(l.external_url) && (
                    <div className="cell-scroll">
                      <a href={l.external_url} target="_blank" rel="noreferrer">
                        {l.external_id ?? 'Listing'}
                      </a>
                    </div>
                  )}
                </td>
                <td>
                  {/* Only the active one. An ended offer is history, and a
                      paused row is a store listing set aside for an offer
                      elsewhere -- ending that one from here would destroy the
                      listing the running offer is meant to come back to. */}
                  {l.status === 'active' && (
                    <button className="link" onClick={() => setEnding(l)}>
                      End
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!heldElsewhere && !heldInLot && (
        <button onClick={() => setOffering(true)}>Offer for sale...</button>
      )}
      {ending !== null && (
        <EndOfferConfirm
          listing={ending}
          busy={busy}
          onConfirm={end}
          onCancel={() => setEnding(null)}
        />
      )}
      {offering && (
        <OfferDialog
          items={[item]}
          onOffered={() => {
            setOffering(false)
            offers.reload()
            onChanged?.()
          }}
          onClose={() => setOffering(false)}
        />
      )}
    </div>
  )
}
