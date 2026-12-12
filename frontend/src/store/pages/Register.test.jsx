// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import Register from './Register'
import { anonymousAuth, renderWithProviders } from '../../test/helpers'

describe('Register', () => {
  it('renders the account form', () => {
    renderWithProviders(<Register />)
    expect(
      screen.getByRole('heading', { name: /create an account/i }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText(/full name/i)).toBeInTheDocument()
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument()
    expect(screen.getByLabelText(/^password/i)).toBeInTheDocument()
  })

  it('submits every field it collected', async () => {
    const user = userEvent.setup()
    const register = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<Register />, { auth: anonymousAuth({ register }) })

    await user.type(screen.getByLabelText(/full name/i), 'Ada Lovelace')
    await user.type(screen.getByLabelText(/email/i), 'ada@example.com')
    await user.type(screen.getByLabelText(/^password/i), 'analytical')
    await user.click(
      screen.getByRole('button', { name: /create account|register|sign up/i }),
    )

    await waitFor(() =>
      expect(register).toHaveBeenCalledWith({
        full_name: 'Ada Lovelace',
        email: 'ada@example.com',
        password: 'analytical',
      }),
    )
  })

  it('tells a new customer to check their email', async () => {
    const user = userEvent.setup()
    const register = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<Register />, { auth: anonymousAuth({ register }) })

    await user.type(screen.getByLabelText(/email/i), 'ada@example.com')
    await user.type(screen.getByLabelText(/^password/i), 'analytical')
    await user.click(screen.getByRole('button', { name: /create account/i }))

    expect(
      await screen.findByText('Check your email to confirm your address.'),
    ).toBeInTheDocument()
  })

  it('reports why the registration was refused', async () => {
    const user = userEvent.setup()
    const register = vi.fn().mockRejectedValue(new Error('email already registered'))
    renderWithProviders(<Register />, { auth: anonymousAuth({ register }) })

    await user.type(screen.getByLabelText(/email/i), 'taken@example.com')
    await user.type(screen.getByLabelText(/^password/i), 'whatever')
    await user.click(
      screen.getByRole('button', { name: /create account|register|sign up/i }),
    )

    expect(await screen.findByText('email already registered')).toBeInTheDocument()
  })
})
