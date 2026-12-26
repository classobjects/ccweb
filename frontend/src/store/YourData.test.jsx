// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../shared/api', () => ({
  signOut: vi.fn(),
  api: { downloadMyData: vi.fn(), deleteMyAccount: vi.fn() },
}))

import { api, signOut } from '../shared/api'
import { customerAuth, renderWithProviders } from '../test/helpers'
import AccountDeleted from './pages/AccountDeleted'
import YourData from './YourData'

function show(route = '/account') {
  renderWithProviders(
    <Routes>
      <Route path="/account" element={<YourData />} />
      <Route path="/account-deleted" element={<AccountDeleted />} />
    </Routes>,
    { auth: customerAuth(), route },
  )
  return userEvent.setup()
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('YourData', () => {
  it('saves the file the server sends', async () => {
    const create = vi.fn(() => 'blob:data')
    vi.stubGlobal('URL', { ...URL, createObjectURL: create, revokeObjectURL: vi.fn() })
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})
    const blob = new Blob(['{}'])
    api.downloadMyData.mockResolvedValue({ blob, filename: 'my-data.json' })
    const user = show()
    await user.click(screen.getByRole('button', { name: 'Download my data' }))
    expect(create).toHaveBeenCalledWith(blob)
    expect(click).toHaveBeenCalledOnce()
    click.mockRestore()
    vi.unstubAllGlobals()
  })

  it('deletes only after the password, then signs out on the page that says so', async () => {
    api.deleteMyAccount.mockResolvedValue({ orders_kept: 1, years: 7 })
    const user = show()
    await user.click(screen.getByRole('button', { name: 'Delete my account' }))
    const confirm = screen.getByRole('button', { name: 'Delete my account for good' })
    await user.click(confirm)
    expect(api.deleteMyAccount).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('Your password'), 'secret-one')
    await user.click(confirm)
    expect(api.deleteMyAccount).toHaveBeenCalledWith('secret-one')
    expect(
      await screen.findByRole('heading', { name: 'Your account is deleted' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/7 years after the order/)).toBeInTheDocument()
    expect(signOut).toHaveBeenCalled()
  })

  it('shows why a deletion is refused, and stays signed in', async () => {
    api.deleteMyAccount.mockRejectedValue(new Error('Order #4 is not finished.'))
    const user = show()
    await user.click(screen.getByRole('button', { name: 'Delete my account' }))
    await user.type(screen.getByLabelText('Your password'), 'x')
    await user.click(screen.getByRole('button', { name: 'Delete my account for good' }))
    expect(await screen.findByText('Order #4 is not finished.')).toBeInTheDocument()
    expect(signOut).not.toHaveBeenCalled()
  })

  it('signs nobody out who types the address by hand', () => {
    show('/account-deleted')
    expect(screen.getByText('Page not found.')).toBeInTheDocument()
    expect(signOut).not.toHaveBeenCalled()
  })
})
