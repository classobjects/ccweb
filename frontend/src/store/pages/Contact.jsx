// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Link } from 'react-router-dom'

import { SHOP_CONTACT, SHOP_NAME } from '../../shared/site'

/**
 * How to reach the shop: its email address as a mail link and its phone
 * number as a call link, each shown only when the installation sets it
 * (VITE_SHOP_EMAIL, VITE_SHOP_PHONE). A question about one item is better
 * asked from that item's page, which names it, so the page says so.
 *
 * `contact` is the build's by default; a test passes its own.
 */
export default function Contact({ contact = SHOP_CONTACT }) {
  const { email, phone, tel } = contact
  return (
    <section className="narrow contact">
      <h1>Contact us</h1>
      {email || phone ? (
        <dl className="contact-ways">
          {email && (
            <>
              <dt>Email</dt>
              <dd>
                <a href={`mailto:${email}`}>{email}</a>
              </dd>
            </>
          )}
          {phone && (
            <>
              <dt>Phone</dt>
              <dd>
                <a href={`tel:${tel}`}>{phone}</a>
              </dd>
            </>
          )}
        </dl>
      ) : (
        <p>{SHOP_NAME} has not listed an email address or phone number yet.</p>
      )}
      <p className="muted">
        A question about an item? Use <strong>Ask a question</strong> on its page, so we
        know which one you mean. Your questions and our answers are kept under{' '}
        <Link to="/messages">Messages</Link>.
      </p>
    </section>
  )
}
