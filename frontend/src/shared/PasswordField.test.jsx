// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'

import PasswordField from './PasswordField'

function Harness(props) {
  const [value, setValue] = useState('')
  return (
    <PasswordField
      autoComplete="current-password"
      value={value}
      onChange={(e) => setValue(e.target.value)}
      {...props}
    />
  )
}

describe('PasswordField', () => {
  it('hides the password until Show password is ticked', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    const field = screen.getByLabelText(/^password/i)
    await user.type(field, 'hunter2')
    expect(field).toHaveAttribute('type', 'password')

    await user.click(screen.getByRole('checkbox', { name: 'Show password' }))
    expect(field).toHaveAttribute('type', 'text')
    expect(field).toHaveValue('hunter2')

    await user.click(screen.getByRole('checkbox', { name: 'Show password' }))
    expect(field).toHaveAttribute('type', 'password')
  })

  it('keeps what the browser needs to fill and save the password', () => {
    render(<Harness autoComplete="new-password" required minLength={8} />)
    const field = screen.getByLabelText(/^password/i)
    expect(field).toHaveAttribute('autocomplete', 'new-password')
    expect(field).toBeRequired()
    expect(field).toHaveAttribute('minlength', '8')
    // Showing the password must not invite the browser to spell-check or
    // auto-capitalize it, which would send the text to a dictionary service
    // or change what was typed.
    expect(field).toHaveAttribute('spellcheck', 'false')
    expect(field).toHaveAttribute('autocapitalize', 'off')
  })

  it('shows its hint inside the label', () => {
    render(<Harness hint="At least 8 characters." />)
    expect(screen.getByText('At least 8 characters.')).toBeInTheDocument()
  })

  it('names itself as asked', () => {
    render(<Harness label="New password" />)
    expect(screen.getByLabelText(/^new password/i)).toHaveAttribute('type', 'password')
  })
})
