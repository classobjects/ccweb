// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({ api: { bulkEditInventory: vi.fn() } }))

import { ReferenceContext } from '../../shared/reference-context'
import { api } from '../api'
import ChangeAllItems from './ChangeAllItems'

const STATUSES = [
  { code: 'received', label: 'Received' },
  { code: 'returned', label: 'Returned' },
]
const PURCHASE = {
  id: 22,
  order_number: '25-1',
  default_tax_rate: '0.0635',
  lines: [
    { id: 1, status: 'received', tax_rate: '0.0635' },
    { id: 2, status: 'returned', tax_rate: '0.0635' },
    { id: 3, status: 'received', tax_rate: '0.0000' },
  ],
}

function show() {
  const onChanged = vi.fn()
  render(
    <ReferenceContext.Provider
      value={{ tables: { item_status: STATUSES }, load: () => {} }}
    >
      <ChangeAllItems purchase={PURCHASE} onChanged={onChanged} onClose={vi.fn()} />
    </ReferenceContext.Provider>,
  )
  return { onChanged, user: userEvent.setup() }
}

const press = (user) => user.click(screen.getByRole('button', { name: 'Change all 3' }))

describe('ChangeAllItems', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.bulkEditInventory.mockResolvedValue({ updated: 3 })
  })

  it('says what the items hold now', () => {
    show()
    expect(
      screen.getByText(
        'Now: 2 Received, 1 Returned; 2 taxed at 0.0635, 1 with no sales tax.',
      ),
    ).toBeInTheDocument()
  })

  it('sets only the status when only it is chosen', async () => {
    const { user, onChanged } = show()
    await user.selectOptions(screen.getByLabelText('Status'), 'returned')
    await press(user)
    expect(api.bulkEditInventory).toHaveBeenCalledWith([1, 2, 3], {
      status: 'returned',
    })
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith({ status: 'returned' }))
  })

  it('sets a zero rate for no sales tax', async () => {
    const { user } = show()
    await user.selectOptions(screen.getByLabelText('Sales tax'), 'none')
    await press(user)
    expect(api.bulkEditInventory).toHaveBeenCalledWith([1, 2, 3], { tax_rate: '0' })
  })

  it('starts a charged tax at the configured rate and refuses one out of range', async () => {
    const { user } = show()
    await user.selectOptions(screen.getByLabelText('Sales tax'), 'charged')
    const rate = screen.getByLabelText('Rate')
    expect(rate).toHaveValue('0.0635')
    await user.clear(rate)
    await user.type(rate, '6.35')
    await press(user)
    expect(screen.getByText(/between 0 and 1/)).toBeInTheDocument()
    expect(api.bulkEditInventory).not.toHaveBeenCalled()
    await user.clear(rate)
    await user.type(rate, '0.07')
    await press(user)
    expect(api.bulkEditInventory).toHaveBeenCalledWith([1, 2, 3], { tax_rate: '0.07' })
  })

  it('asks for a choice when nothing is chosen', async () => {
    const { user } = show()
    await press(user)
    expect(screen.getByText(/Choose a status or a sales tax/)).toBeInTheDocument()
    expect(api.bulkEditInventory).not.toHaveBeenCalled()
  })

  it('asks before changing items that are for sale', async () => {
    const refusal = Object.assign(new Error('CC-000001 is for sale.'), {
      body: { for_sale: [{}] },
    })
    api.bulkEditInventory.mockRejectedValueOnce(refusal)
    const { user, onChanged } = show()
    await user.selectOptions(screen.getByLabelText('Status'), 'returned')
    await press(user)
    expect(await screen.findByText('CC-000001 is for sale.')).toBeInTheDocument()
    expect(onChanged).not.toHaveBeenCalled()
    await user.click(screen.getByLabelText('Change the items for sale too'))
    await press(user)
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2, 3], {
      status: 'returned',
      acknowledge_for_sale: true,
    })
  })
})
