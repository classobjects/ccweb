// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { money, monthDay } from '../shared/format'
import { percentOff } from './sale'

/**
 * A catalog entry's price, as the catalog card and the item page show it.
 *
 * `coin.price` is what checkout charges today. While a sale runs the catalog
 * also sends `regular_price`, shown struck through before it, with the
 * percent off and, when the sale has a last day, "Sale ends Dec 31". Before
 * a sale starts and after it ends neither is sent, so only the price shows.
 *
 * The pieces wrap rather than widen the card at 360px.
 */
export default function SalePrice({ coin, large = false }) {
  const className = large ? 'price large' : 'price'
  const off = coin.regular_price ? percentOff(coin.regular_price, coin.price) : null
  if (off === null) {
    return <p className={className}>{money(coin.price, coin.currency)}</p>
  }
  return (
    <>
      <p className={`${className} on-sale`}>
        <s>
          <span className="visually-hidden">Was </span>
          {money(coin.regular_price, coin.currency)}
        </s>{' '}
        <span>
          <span className="visually-hidden">now </span>
          {money(coin.price, coin.currency)}
        </span>{' '}
        {/* Under one percent off rounds down to none, and "0% off" is not
            said. */}
        {off > 0 && <span className="sale-off">{off}% off</span>}
      </p>
      {coin.sale_ends && (
        <p className="sale-ends small">Sale ends {monthDay(coin.sale_ends)}</p>
      )}
    </>
  )
}
