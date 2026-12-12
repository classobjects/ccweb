// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

/**
 * A password box with a *Show password* checkbox under it.
 *
 * Ticking the box turns the field into plain text so a mistyped password can be
 * seen and corrected; unticking it hides the text again. The field keeps its
 * `autoComplete`, so a password manager still fills and saves it either way.
 * Spell-check and auto-capitalization stay off while the text shows: a browser
 * may otherwise send the password to a dictionary service, or change a capital
 * the person typed.
 */
export default function PasswordField({
  label = 'Password',
  hint = null,
  autoComplete,
  value,
  onChange,
  required = false,
  minLength,
}) {
  const [shown, setShown] = useState(false)
  return (
    <>
      <label>
        {label}
        {/* */}
        <input
          type={shown ? 'text' : 'password'}
          autoComplete={autoComplete}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          required={required}
          minLength={minLength}
          value={value}
          onChange={onChange}
        />
        {hint && <span className="muted small">{hint}</span>}
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={shown}
          onChange={(e) => setShown(e.target.checked)}
        />
        Show password
      </label>
    </>
  )
}
