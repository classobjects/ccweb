// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import Contact from './Contact'

const show = (contact) =>
  render(
    <MemoryRouter>
      <Contact contact={contact} />
    </MemoryRouter>,
  )

describe('Contact', () => {
  it('links the email to mail and the phone to a call', () => {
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

  it('leaves out what is not set', () => {
    show({ email: 'help@example.com', phone: '', tel: '' })
    expect(screen.queryByText('Phone')).toBeNull()
    expect(screen.getByText('Email')).toBeInTheDocument()
  })

  it('says so when nothing is set', () => {
    show({ email: '', phone: '', tel: '' })
    expect(
      screen.getByText(/has not listed an email address or phone number/),
    ).toBeVisible()
  })

  it('points a question about an item to that item and to Messages', () => {
    show({ email: '', phone: '', tel: '' })
    expect(screen.getByRole('link', { name: 'Messages' })).toHaveAttribute(
      'href',
      '/messages',
    )
  })
})
