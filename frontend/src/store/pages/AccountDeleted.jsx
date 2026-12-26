// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

import { signOut } from '../../shared/api'

/**
 * What a buyer sees once their account is deleted. Arriving from the deletion
 * ends the session here; the address typed by hand signs nobody out.
 */
export default function AccountDeleted() {
  const deleted = useLocation().state?.deleted

  useEffect(() => {
    if (deleted) signOut()
  }, [deleted])

  if (!deleted) return <p className="muted">Page not found.</p>
  return (
    <section className="narrow">
      <h1>Your account is deleted</h1>
      {deleted.orders_kept > 0 ? (
        <p>
          We keep the record of your purchases for our tax records. Your name and
          address are removed from each one {deleted.years} years after the order.
        </p>
      ) : (
        <p>We no longer hold your name, address or email.</p>
      )}
    </section>
  )
}
