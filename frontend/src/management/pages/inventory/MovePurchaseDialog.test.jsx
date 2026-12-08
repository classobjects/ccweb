// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: { listPurchaseOrders: vi.fn(), moveItem: vi.fn() },
}))

import { api } from '../../api'
import { FIELD_HELP } from '../../fieldHelp'
import { renderWithProviders } from '../../../test/helpers'
import MovePurchaseDialog from './MovePurchaseDialog'

const ITEM = {
  id: 77,
  item_code: 'CC-000077',
  version: 4,
  purchase_order_id: 10,
  order_number: 'W-1',
  vendor: 'Wrong Seller',
}

const ORDERS = [
  { id: 10, order_number: 'W-1', vendor: 'Wrong Seller', ordered_on: '2026-11-01' },
  { id: 11, order_number: 'R-1', vendor: 'Right Seller', ordered_on: '2026-11-02' },
  { id: 12, order_number: null, vendor: 'Show Table', ordered_on: '2026-11-03' },
]

function open(item = ITEM) {
  const onMoved = vi.fn()
  renderWithProviders(
    <MovePurchaseDialog item={item} onMoved={onMoved} onCancel={vi.fn()} />,
  )
  return onMoved
}

beforeEach(() => {
  vi.clearAllMocks()
  api.listPurchaseOrders.mockResolvedValue(ORDERS)
  api.moveItem.mockResolvedValue({ ...ITEM, purchase_order_id: 11 })
})

describe('MovePurchaseDialog', () => {
  it('lists every purchase but the item’s own', async () => {
    open()
    const list = await screen.findByRole('listbox', { name: /Purchase/ })
    const names = within(list)
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(names).toEqual([
      'R-1 · Right Seller · 2026-11-02',
      'no order number (#12) · Show Table · 2026-11-03',
    ])
  })

  it('narrows the list to what is typed', async () => {
    open()
    await screen.findByRole('listbox', { name: /Purchase/ })
    await userEvent.type(screen.getByRole('searchbox'), 'show')
    expect(screen.getAllByRole('option').map((o) => o.value)).toEqual(['12'])
  })

  it('moves the item to the purchase picked, against the version it read', async () => {
    const onMoved = open()
    const list = await screen.findByRole('listbox', { name: /Purchase/ })
    await userEvent.selectOptions(list, '11')
    await userEvent.click(screen.getByRole('button', { name: 'Move' }))
    expect(api.moveItem).toHaveBeenCalledWith(77, 11, 4)
    expect(onMoved).toHaveBeenCalledWith(
      expect.objectContaining({ purchase_order_id: 11 }),
    )
  })

  it('moves to the row shown selected, though it was never changed', async () => {
    // The list opens with its first row selected; clicking that row again
    // fires no change, so what is shown selected is what is moved to.
    open()
    const list = await screen.findByRole('listbox', { name: /Purchase/ })
    expect(list.value).toBe('11')
    await userEvent.click(screen.getByRole('button', { name: 'Move' }))
    expect(api.moveItem).toHaveBeenCalledWith(77, 11, 4)
  })

  it('asks for a purchase rather than moving to none', async () => {
    open()
    await screen.findByRole('listbox', { name: /Purchase/ })
    await userEvent.type(screen.getByRole('searchbox'), 'nothing like this')
    await userEvent.click(screen.getByRole('button', { name: 'Move' }))
    expect(api.moveItem).not.toHaveBeenCalled()
    expect(screen.getByText('Pick the purchase to move it to.')).toBeInTheDocument()
  })

  it('says a split lot moves whole', async () => {
    open({ ...ITEM, piece_codes: ['CC-000078', 'CC-000079'] })
    expect(
      await screen.findByText(/so does the rest of its split lot/),
    ).toBeInTheDocument()
  })

  it('shows the server’s refusal and stays open', async () => {
    api.moveItem.mockRejectedValue(new Error('CC-000077 was changed by someone else'))
    const onMoved = open()
    const list = await screen.findByRole('listbox', { name: /Purchase/ })
    await userEvent.selectOptions(list, '11')
    await userEvent.click(screen.getByRole('button', { name: 'Move' }))
    expect(await screen.findByText(/changed by someone else/)).toBeInTheDocument()
    expect(onMoved).not.toHaveBeenCalled()
  })

  it('has help for its fields', () => {
    expect(FIELD_HELP.move_purchase.title).toBe('Move to another purchase')
  })
})
