// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useId, useRef, useState } from 'react'

import { useAuth } from '../shared/auth-context'
import ThemeSwitch from '../shared/ThemeSwitch'

/**
 * The account menu at the right of the console's header: a person icon that
 * opens a small panel with who is signed in, the theme choice and Sign out.
 *
 * It closes as the console's own menu does: on Escape (focus returns to the
 * icon), on a click outside it, when focus moves outside it, and when Sign
 * out is chosen. Focus staying inside -- on the Theme list, say -- never
 * closes it, so the list stays usable. A click on the console's menu closes
 * this panel, and a click on the icon closes the console's open group,
 * because each treats a click outside itself as a reason to close.
 */
export default function UserMenu() {
  const { user, logout } = useAuth()
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const root = useRef(null)
  const button = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    function onOutside(event) {
      if (!root.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('mousedown', onOutside)
    document.addEventListener('focusin', onOutside)
    return () => {
      document.removeEventListener('mousedown', onOutside)
      document.removeEventListener('focusin', onOutside)
    }
  }, [open])

  function onKeyDown(event) {
    if (event.key !== 'Escape' || !open) return
    // Kept from a dialog or page behind the menu: this Escape was for it.
    event.stopPropagation()
    setOpen(false)
    button.current?.focus()
  }

  return (
    <div ref={root} className="user-menu" onKeyDown={onKeyDown}>
      <button
        ref={button}
        type="button"
        className="user-menu-button"
        aria-label="Account"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen(!open)}
      >
        <svg
          viewBox="0 0 24 24"
          width="22"
          height="22"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
          focusable="false"
        >
          <circle cx="12" cy="8" r="4" />
          <path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7" />
        </svg>
      </button>
      {open && (
        <div id={panelId} className="user-menu-panel" role="group" aria-label="Account">
          <div className="user-menu-who">
            <span className="muted">Signed in as</span>
            <span className="user-menu-email">{user.email}</span>
          </div>
          <ThemeSwitch />
          <button
            type="button"
            className="user-menu-signout"
            onClick={() => {
              setOpen(false)
              logout()
            }}
          >
            Sign out
          </button>
        </div>
      )}
    </div>
  )
}
