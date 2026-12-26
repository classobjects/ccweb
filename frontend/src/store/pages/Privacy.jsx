// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Link } from 'react-router-dom'

import { SHOP_CONTACT, SHOP_NAME } from '../../shared/site'

/** When the wording below last changed, as the page says it. */
const UPDATED = 'December 25, 2026'

/**
 * What the shop keeps about a buyer, why, who else handles it, and what the
 * buyer may ask for. It is shown while the shop is closed too: marketplaces
 * link to it, and an account can exist before opening day.
 *
 * Each statement describes what the application does. A change to what is
 * stored about a buyer, or to who receives it, changes this page with it.
 *
 * `contact` is the build's by default; a test passes its own.
 */
export default function Privacy({ contact = SHOP_CONTACT }) {
  const { email } = contact
  return (
    <section className="prose">
      <h1>Privacy</h1>
      <p className="muted">Last updated {UPDATED}</p>
      <p>
        This page says what {SHOP_NAME} keeps about you, why, and what you can ask us to
        do with it. {SHOP_NAME} runs this site and is responsible for that information.
      </p>

      <h2>What we keep</h2>
      <ul>
        <li>
          <strong>Your account:</strong> your name, email address, phone number and
          shipping address. When you change your address, we keep the earlier one on
          record. Your password is stored only in a scrambled form that we cannot read.
        </li>
        <li>
          <strong>Your orders:</strong> what you bought, the amounts, where it was sent,
          and its tracking number.
        </li>
        <li>
          <strong>Your payments:</strong> PayPal&rsquo;s reference for each payment, and
          a short label such as &ldquo;Visa ending 4242&rdquo; or the email address of
          your PayPal account. We never receive or keep your full card number.
        </li>
        <li>
          <strong>Your messages and offers:</strong> what you write to us, our answers,
          and the offers made on each side.
        </li>
        <li>
          <strong>Emails we send you,</strong> such as the one that confirms your
          address.
        </li>
        <li>
          <strong>Technical records:</strong> our server logs the internet address each
          request comes from, to keep the site running and secure. Older entries are
          overwritten as the log fills.
        </li>
      </ul>

      <h2>Purchases on eBay, Etsy and other marketplaces</h2>
      <p>
        When you buy from us on a marketplace, that marketplace holds your details under
        its own privacy policy. On this site we record the sale and its order number,
        and sometimes your username there. We do not copy your name or address here.
      </p>

      <h2>Why we use it</h2>
      <ul>
        <li>To sell to you: take payment, ship your order, and answer you.</li>
        <li>To keep the tax and accounting records the law requires.</li>
        <li>To protect the shop and its customers from fraud and misuse.</li>
      </ul>
      <p>
        We do not sell your information, show advertising, or use tracking or analytics
        services.
      </p>

      <h2>Who else handles it</h2>
      <ul>
        <li>
          <strong>PayPal</strong> takes payments, including cards and Venmo. Its code
          loads on the pages where you pay or save a payment method, and it collects
          what it needs under its own privacy policy.
        </li>
        <li>
          <strong>Shipping carriers</strong> receive your name and address to deliver
          your order.
        </li>
        <li>
          <strong>DigiCert</strong> supplies the security seal at the bottom of our
          pages, so your browser contacts DigiCert to show it.
        </li>
        <li>
          <strong>Authorities and advisers,</strong> such as tax offices and our
          accountant, when the law requires it.
        </li>
      </ul>

      <h2>What is kept in your browser</h2>
      <p>
        This site stores your sign-in, your cart and your choice of light or dark
        display in your browser. Signing out removes the sign-in. PayPal may set cookies
        of its own where you pay.
      </p>

      <h2>How long we keep it</h2>
      <p>
        We keep your account, messages and offers until you delete them. Our own copies
        of the emails we send are deleted after 90 days.
      </p>
      <p>
        When you delete your account, your sign-in, phone number, messages, offers and
        saved payment methods are deleted at once. The record of each purchase stays,
        for our tax and accounting records. Your name and the address it was sent to
        stay with it for seven years after the order, and are then removed. Deleted
        information can remain in our backups until those are replaced.
      </p>

      <h2>Your choices</h2>
      <p>
        You can change your name, phone number and address, and remove saved payment
        methods, on your <Link to="/account">Account</Link> page. There you can also
        download a copy of what we hold about you, and delete your account. An account
        cannot be deleted while an order is unfinished or a payment is in dispute.
      </p>
      <p>
        If you have no account here, or would rather we did it, write to us. We answer
        within one month, and we tell you if there is something we must keep.
      </p>
      <p>
        If you are in the European Union or the United Kingdom, you may also object to
        how we use your information, ask us to limit it, or complain to your data
        protection authority. We use your information to carry out our contract with
        you, to meet our legal duties, and for our legitimate interest in keeping the
        shop secure. It is stored in the United States.
      </p>

      <h2>How to reach us</h2>
      <p>
        {email ? (
          <>
            Write to <a href={`mailto:${email}`}>{email}</a>.
          </>
        ) : (
          <>
            See <Link to="/contact">Contact us</Link>.
          </>
        )}{' '}
        If this page changes, the new version appears here with its date.
      </p>
    </section>
  )
}
