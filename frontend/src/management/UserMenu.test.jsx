// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { fireEvent, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import UserMenu from './UserMenu'
import { adminAuth, renderWithProviders } from '../test/helpers'

function setup(overrides = {}) {
  const auth = adminAuth({
    logout: vi.fn(),
    theme: 'auto',
    setTheme: vi.fn(),
    ...overrides,
  })
  renderWithProviders(<UserMenu />, { auth })
  return {
    auth,
    user: userEvent.setup(),
    icon: screen.getByRole('button', { name: 'Account' }),
  }
}

describe('the account menu', () => {
  it('is closed until the icon is pressed, then shows the email', async () => {
    const { user, icon } = setup()
    expect(icon).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('admin@example.com')).not.toBeInTheDocument()

    await user.click(icon)

    expect(icon).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Signed in as')).toBeInTheDocument()
    expect(screen.getByText('admin@example.com')).toBeInTheDocument()
    expect(screen.getByLabelText('Theme')).toBeInTheDocument()
  })

  it('signs out, and closes', async () => {
    const { auth, user, icon } = setup()
    await user.click(icon)
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(auth.logout).toHaveBeenCalledTimes(1)
    expect(icon).toHaveAttribute('aria-expanded', 'false')
  })

  it('closes on Escape and returns focus to the icon', async () => {
    const { user, icon } = setup()
    await user.click(icon)
    await user.click(screen.getByLabelText('Theme'))
    await user.keyboard('{Escape}')
    expect(icon).toHaveAttribute('aria-expanded', 'false')
    expect(icon).toHaveFocus()
  })

  it('closes on a click outside it', async () => {
    const { user, icon } = setup()
    await user.click(icon)
    fireEvent.mouseDown(document.body)
    expect(icon).toHaveAttribute('aria-expanded', 'false')
  })

  it('stays open while the theme is changed', async () => {
    const { auth, user, icon } = setup()
    await user.click(icon)
    await user.selectOptions(screen.getByLabelText('Theme'), 'dark')
    expect(auth.setTheme).toHaveBeenCalledWith('dark')
    expect(icon).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('admin@example.com')).toBeInTheDocument()
  })
})
