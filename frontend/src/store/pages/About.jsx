// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Link } from 'react-router-dom'

import { SHOP_CONTACT, SHOP_NAME } from '../../shared/site'

/**
 * Who the shop is and how it describes and sells what it has. It is shown
 * while the shop is closed too, so a marketplace or a listing elsewhere can
 * link to it before opening day.
 *
 * `contact` is the build's by default; a test passes its own.
 */
export default function About({ contact = SHOP_CONTACT }) {
  const { email, phone, tel } = contact
  return (
    <section className="prose">
      <h1>About {SHOP_NAME}</h1>
      <p>
        {SHOP_NAME} sells collectible paper money, coins and bullion. The shop grew out
        of a personal collection of several thousand pieces, built over many years.
      </p>

      <h2>How we describe what we sell</h2>
      <ul>
        <li>
          Each graded piece says who graded it and the grade given. A grade marked{' '}
          <strong>SELF</strong> is our own opinion, not a grading service&rsquo;s.
        </li>
        <li>
          If something is unclear, use <strong>Ask a question</strong> on the
          item&rsquo;s page before you buy.
        </li>
      </ul>

      <h2>Where we sell</h2>
      <p>
        We sell here and on marketplaces such as eBay and Etsy. Each piece is a single
        item, so once it sells in one place we take it off sale in the others.
      </p>

      <h2>How to reach us</h2>
      <p>
        {email && (
          <>
            Write to <a href={`mailto:${email}`}>{email}</a>
            {phone ? ' or call ' : '.'}
          </>
        )}
        {!email && phone && 'Call '}
        {phone && (
          <>
            <a href={`tel:${tel}`}>{phone}</a>.
          </>
        )}
        {!email && !phone && (
          <>
            See <Link to="/contact">Contact us</Link>.
          </>
        )}{' '}
        What we keep about our customers is on the <Link to="/privacy">Privacy</Link>{' '}
        page.
      </p>
    </section>
  )
}
