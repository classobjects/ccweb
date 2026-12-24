// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { SHOP_NAME } from '../../shared/site'
import About from './About'

const show = (contact) =>
  render(
    <MemoryRouter>
      <About contact={contact} />
    </MemoryRouter>,
  )

describe('About', () => {
  it('names the shop and says how it grades', () => {
    show({ email: '', phone: '', tel: '' })
    expect(
      screen.getByRole('heading', { name: `About ${SHOP_NAME}` }),
    ).toBeInTheDocument()
    expect(screen.getByText('SELF')).toBeInTheDocument()
  })

  it('links the email address and the phone number', () => {
    show({ email: 'help@example.com', phone: '+1 860-555-0100', tel: '+18605550100' })
    expect(screen.getByRole('link', { name: 'help@example.com' })).toHaveAttribute(
      'href',
      'mailto:help@example.com',
    )
    expect(screen.getByRole('link', { name: '+1 860-555-0100' })).toHaveAttribute(
      'href',
      'tel:+18605550100',
    )
  })

  it('points to Contact us when neither is set', () => {
    show({ email: '', phone: '', tel: '' })
    expect(screen.getByRole('link', { name: 'Contact us' })).toHaveAttribute(
      'href',
      '/contact',
    )
  })
})
