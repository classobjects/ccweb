// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Fragment } from 'react'

import { money } from '../../../shared/format'
import { shippingLines } from '../../../shared/shipping-lines'

/**
 * An order's saved subtotal, shipping, sales tax and total, and its ship-to
 * address. Read-only, and shown for an order of any status: the address is
 * wanted most once the order is packed or shipped, when it can no longer be
 * edited. An order with no address was charged no shipping or tax.
 */
export default function OrderFigures({ order }) {
  const address = order.shipping_address
  return (
    <>
      <dl className="order-figures" data-help="order_figures">
        <dt>Subtotal</dt>
        <dd>{money(order.subtotal_amount)}</dd>
        {shippingLines(order.shipping_amount, order.insurance_amount).map(
          ([label, value]) => (
            <Fragment key={label}>
              <dt>{label}</dt>
              <dd>{money(value)}</dd>
            </Fragment>
          ),
        )}
        <dt>Sales tax</dt>
        <dd>{money(order.tax_amount)}</dd>
        <dt>Total</dt>
        <dd>{money(order.total_amount)}</dd>
      </dl>
      <div data-help="order_ship_to">
        <strong>Ship to</strong>
        {address ? (
          <div className="cell-scroll">
            <div>{address.line1}</div>
            {address.line2 && <div>{address.line2}</div>}
            <div>
              {address.city}, {address.state} {address.postal_code}
            </div>
            <div>{address.country}</div>
          </div>
        ) : (
          <p className="muted">No shipping address: no shipping or tax charged</p>
        )}
      </div>
    </>
  )
}
