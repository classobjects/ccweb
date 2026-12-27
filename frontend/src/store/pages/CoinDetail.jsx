// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { api } from '../../shared/api'
import { useAuth } from '../../shared/auth-context'
import { useReference } from '../../shared/reference-context'
import { useRequest } from '../../shared/useRequest'
import { useCart } from '../cart-context'
import MakeOffer from '../MakeOffer'
import SalePrice from '../SalePrice'
import SalesText from '../SalesText'
import SoldFrame from '../Sold'
import { isSold } from '../sold-state'
import { coverImage, describeMember, isLot, summarize } from './lot-entry'

// Classifier values arrive as codes -- 'bullion', 'MS64', 'US' -- because
// codes are the stable contract across installations. The type is shown by
// its label from the `item_kind` vocabulary, the denomination and metal by the
// labels the API sends with them; the rest are shown as sent.
const FIELDS = [
  ['Item code', 'item_code'],
  ['Type', 'item_kind'],
  ['Country', 'country'],
  ['Year', 'year_start'],
  ['Denomination', 'denomination_label'],
  // MS65, not the stored 65 and business strike.
  ['Grade', 'grade_display'],
  ['Graded by', 'grading_service'],
  ['Metal', 'metal_label'],
  ['Fineness', 'fineness'],
  ['Weight (ozt)', 'gross_weight_ozt'],
]

/**
 * Copies the page's address, so a buyer can come back to the item. Says
 * "Copied" when it worked; where the browser refuses the clipboard, the
 * address is shown selected instead, to copy by hand.
 */
function CopyUrl() {
  const [state, setState] = useState('')
  const url = window.location.href
  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setState('copied')
    } catch {
      setState('shown')
    }
  }
  return (
    <span className="copy-url">
      <button type="button" className="link" onClick={copy}>
        Copy URL
      </button>
      {state === 'copied' && (
        <span className="muted small" role="status">
          Copied
        </span>
      )}
      {state === 'shown' && (
        <input
          aria-label="This item's address"
          readOnly
          value={url}
          onFocus={(e) => e.target.select()}
          autoFocus
        />
      )}
    </span>
  )
}

/**
 * One catalog entry: a coin, or a LOT of coins sold as one thing.
 *
 * A lot carries none of the fields above -- no code, no kind, no grade, no
 * year -- because no single value of any of them describes a group. Its
 * photographs are those chosen for it, or else one of its coins'. Its `members` say what it is and which coins, and
 * they keep saying it after the lot has sold, which is the case this page has
 * to get right for an administrator: the detail endpoint serves an ended
 * listing in full to one, and answers anyone else with a 410 whose message
 * this page shows.
 */
export default function CoinDetail() {
  const { id } = useParams()
  const { data: coin, error, busy } = useRequest(id, () => api.getCatalogItem(id))
  const kinds = useReference('item_kind')
  const { add, lines } = useCart()
  const { user } = useAuth()
  const navigate = useNavigate()

  // Following a link to another entry changes `id` without remounting, so
  // the previous entry is still in `coin` until the new one arrives.
  if (busy) return <p className="muted">Loading...</p>
  if (error) return <p className="error">{error}</p>

  const kindLabel = (code) => kinds?.find((entry) => entry.code === code)?.label ?? code
  const shown = (key) =>
    key === 'item_kind' ? kindLabel(coin[key]) : String(coin[key])

  // A lot with no picture of its own shows one of its coins'. `coverImage`
  // decides which and says so in the alt text.
  const cover = coverImage(coin)

  // An administrator is served a listing that has been ended or paused,
  // and the page says so. Whatever stock it still carries is not on
  // offer -- checkout refuses it -- so it is neither counted nor addable.
  // One with no stock left reads "Sold out", which is the more exact news.
  const sold = isSold(coin)
  const withdrawn = !sold && coin.is_active === false && coin.quantity_available > 0
  // An offer is for one unit of a listing on sale now.
  const offerable = !sold && coin.is_active !== false && coin.quantity_available > 0

  // Buy now is this one entry, straight to checkout: put in the cart
  // unless it is there already, so a second press does not buy two.
  function buyNow() {
    if (!lines.some((line) => line.coin.id === coin.id)) add(coin, 1)
    navigate('/cart')
  }

  return (
    <section className="detail">
      <p>
        <Link to="/">&larr; Back to catalog</Link>
      </p>
      <h1>{coin.title}</h1>
      {/* Sold: a band across the picture, or across an empty frame where
          there is none, so the page says it at a glance. */}
      {cover ? (
        <SoldFrame sold={sold} className="detail-frame">
          <img className="detail-image" src={cover.url} alt={cover.alt} />
        </SoldFrame>
      ) : (
        sold && (
          <SoldFrame sold className="detail-frame">
            <div className="detail-image detail-image-empty" />
          </SoldFrame>
        )
      )}
      {/* A lot's other photographs; the first is the picture above. */}
      {(coin.lot_photo_urls ?? []).length > 1 && (
        <ul className="lot-photos">
          {coin.lot_photo_urls.slice(1).map((url, index) => (
            <li key={url}>
              <a href={url}>
                <img src={url} alt={`${coin.title}, photograph ${index + 2}`} />
              </a>
            </li>
          ))}
        </ul>
      )}
      <SalePrice coin={coin} large />
      {withdrawn ? (
        <p className="muted">No longer for sale.</p>
      ) : (
        <p className="muted">
          {sold ? 'Sold out' : `${coin.quantity_available} available`}
        </p>
      )}
      {/* How many things this is, before the price is read as one coin's. */}
      {isLot(coin) && <p className="muted">{summarize(coin)}</p>}

      {/* The wording, unless it is the heading again: a lot's, or a listing's
          own description of an item. Then the item's or lot's sales
          description. */}
      {coin.description && coin.description.trim() !== coin.title.trim() && (
        <p>{coin.description}</p>
      )}
      <SalesText html={coin.sales_description} />

      <table className="specs">
        <tbody>
          {FIELDS.map(([label, key]) =>
            coin[key] ? (
              <tr key={key}>
                <th>{label}</th>
                <td>{shown(key)}</td>
              </tr>
            ) : null,
          )}
        </tbody>
      </table>

      {/* Every field above is null for a lot, so that table is empty and the
          coins themselves are the only description there is. Past tense on
          purpose once a lot has ended: these are the coins the group HELD,
          which is exactly what the owner's view of a sold lot must still be
          able to say. */}
      {isLot(coin) && (
        <section className="lot-members">
          <h2>What is in this lot</h2>
          <ul className="lot-member-list">
            {coin.members.map((member) => (
              <li key={member.inventory_item_id}>
                {member.thumbnail_url && (
                  <img src={member.thumbnail_url} alt={member.title} loading="lazy" />
                )}
                <div>
                  <strong>{member.title}</strong>
                  <p className="muted small">{describeMember(member)}</p>
                  <SalesText html={member.sales_description} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Questions are about something for sale: a sold entry has no thread
        to open, so it offers none. */}
      {(!user || user.role === 'customer') && !sold && (
        <div className="detail-actions">
          {/* A signed-out visitor returns to the question after signing in. */}
          <Link
            to={user ? `/messages?listing=${coin.id}` : '/login'}
            state={user ? undefined : { from: `/messages?listing=${coin.id}` }}
          >
            Ask a question
          </Link>
          {coin.accepts_offers && offerable && <MakeOffer coin={coin} />}
        </div>
      )}

      {/* What there is to buy is bought; a sold entry offers nothing. */}
      <div className="detail-buy">
        {!withdrawn && !sold && (
          <>
            <button onClick={buyNow}>Buy now</button>
            <button className="secondary" onClick={() => add(coin, 1)}>
              Add to cart
            </button>
          </>
        )}
        <CopyUrl />
      </div>
    </section>
  )
}
