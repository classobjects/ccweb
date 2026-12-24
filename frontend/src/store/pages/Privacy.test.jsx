// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import Privacy from './Privacy'

const show = (contact) =>
  render(
    <MemoryRouter>
      <Privacy contact={contact} />
    </MemoryRouter>,
  )

describe('Privacy', () => {
  it('says what is kept, who handles it and what a buyer may ask for', () => {
    show({ email: 'help@example.com' })
    for (const name of [
      'What we keep',
      'Who else handles it',
      'How long we keep it',
      'Your choices',
    ]) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    }
  })

  it('gives the shop’s email address for a request', () => {
    show({ email: 'help@example.com' })
    expect(screen.getByRole('link', { name: 'help@example.com' })).toHaveAttribute(
      'href',
      'mailto:help@example.com',
    )
  })

  it('points to Contact us when no email address is set', () => {
    show({ email: '' })
    expect(screen.getByRole('link', { name: 'Contact us' })).toHaveAttribute(
      'href',
      '/contact',
    )
  })
})
