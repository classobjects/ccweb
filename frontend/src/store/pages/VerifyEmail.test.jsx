// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', () => ({ api: { verifyEmail: vi.fn() } }))

import { api } from '../../shared/api'
import VerifyEmail from './VerifyEmail'
import { renderWithProviders } from '../../test/helpers'

beforeEach(() => vi.clearAllMocks())

describe('VerifyEmail', () => {
  it('posts the token from the link once and says the email is confirmed', async () => {
    api.verifyEmail.mockResolvedValue({})
    // StrictMode runs the effect twice, as in development.
    renderWithProviders(<VerifyEmail />, {
      route: '/verify-email?token=abc',
      strict: true,
    })

    expect(await screen.findByText('Your email is confirmed.')).toBeInTheDocument()
    expect(api.verifyEmail).toHaveBeenCalledTimes(1)
    expect(api.verifyEmail).toHaveBeenCalledWith('abc')
  })

  it("shows the server's message when the link is refused", async () => {
    api.verifyEmail.mockRejectedValue(new Error('Invalid or expired token'))
    renderWithProviders(<VerifyEmail />, { route: '/verify-email?token=old' })

    expect(await screen.findByText('Invalid or expired token')).toBeInTheDocument()
    expect(screen.queryByText('Your email is confirmed.')).toBeNull()
  })

  it('says so, without a request, when the link has no token', () => {
    renderWithProviders(<VerifyEmail />, { route: '/verify-email' })

    expect(screen.getByText('This link has no token.')).toBeInTheDocument()
    expect(api.verifyEmail).not.toHaveBeenCalled()
  })
})
