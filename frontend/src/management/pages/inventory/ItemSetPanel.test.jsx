// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: {
    getItemSetOf: vi.fn(),
    createItemSet: vi.fn(),
    joinItemSet: vi.fn(),
    addItemSetMembers: vi.fn(),
    removeItemSetMember: vi.fn(),
    shareItemSetPrice: vi.fn(),
  },
}))

import { api } from '../../api'
import ItemSetPanel from './ItemSetPanel'
import { emptyReference, renderWithProviders } from '../../../test/helpers'

const NOTE = { id: 7, item_code: 'CC-000007', item_kind: 'currency' }

const member = (id, code, serial, cost, district) => ({
  id,
  item_code: code,
  serial_number: serial,
  fed_district: district,
  printing_facility: null,
  purchase_order_id: 3,
  order_number: 'A-100',
  item_cost: cost,
  shipping_cost: '0.00',
})

const SET = {
  id: 11,
  set_form: 'matched_serial_set',
  set_form_label: 'Matched Serial Set',
  name: 'Twins',
  notes: null,
  members: [
    member(7, 'CC-000007', 'B12345678A', '60.00', 'B'),
    member(8, 'CC-000008', 'L12345678A', '40.01', 'L'),
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('ItemSetPanel', () => {
  it("offers the server's currency forms by their current names, and no coin form", async () => {
    api.getItemSetOf.mockResolvedValue(null)
    const setForms = [
      { code: 'mint_set', label: 'Mint Set', extra: { for_kind: 'coin' } },
      {
        code: 'matched_serial_set',
        label: 'Matched Serial Set',
        extra: { for_kind: 'currency' },
      },
      {
        code: 'consecutive_run',
        label: 'Sequential Run',
        extra: { for_kind: 'currency' },
      },
    ]
    renderWithProviders(<ItemSetPanel item={NOTE} />, {
      reference: emptyReference({ tables: { set_form: setForms } }),
    })
    await screen.findByText('Not in a set.')
    const offered = screen.getAllByRole('option').map((option) => option.textContent)
    expect(offered).toEqual(['Matched Serial Set', 'Sequential Run'])
  })

  it('starts a set with this note and the notes typed by code', async () => {
    api.getItemSetOf.mockResolvedValueOnce(null).mockResolvedValue(SET)
    api.createItemSet.mockResolvedValue(SET)
    renderWithProviders(<ItemSetPanel item={NOTE} />)
    await screen.findByText('Not in a set.')
    await userEvent.type(screen.getAllByPlaceholderText('item codes')[0], 'CC-000008')
    await userEvent.click(screen.getByRole('button', { name: 'Start set' }))
    expect(api.createItemSet).toHaveBeenCalledWith({
      set_form: 'matched_serial_set',
      item_ids: [7],
      item_codes: ['CC-000008'],
    })
    expect(
      await screen.findByText(/Matched Serial Set -- Twins, 2 notes/),
    ).toBeInTheDocument()
  })

  it('joins the set of another note by its code', async () => {
    api.getItemSetOf.mockResolvedValueOnce(null).mockResolvedValue(SET)
    api.joinItemSet.mockResolvedValue(SET)
    renderWithProviders(<ItemSetPanel item={NOTE} />)
    await screen.findByText('Not in a set.')
    await userEvent.type(screen.getByPlaceholderText('item code'), ' CC-000008 ')
    await userEvent.click(screen.getByRole('button', { name: 'Join' }))
    expect(api.joinItemSet).toHaveBeenCalledWith(7, 'CC-000008')
  })

  it('lists the notes in its set, linking to the others', async () => {
    api.getItemSetOf.mockResolvedValue(SET)
    renderWithProviders(<ItemSetPanel item={NOTE} />)
    const other = await screen.findByRole('link', { name: 'CC-000008' })
    expect(other).toHaveAttribute('href', '/inventory/currency?item=CC-000008')
    expect(screen.getByText(/L12345678A/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'CC-000007' })).toBeNull()
  })

  it('shares a price evenly, and saves only shares that add up', async () => {
    api.getItemSetOf.mockResolvedValue(SET)
    api.shareItemSetPrice.mockResolvedValue(SET)
    const onChanged = vi.fn()
    renderWithProviders(<ItemSetPanel item={NOTE} onChanged={onChanged} />)
    await userEvent.click(await screen.findByRole('button', { name: /Share price/ }))
    const first = screen.getByLabelText('Cost of CC-000007')
    const second = screen.getByLabelText('Cost of CC-000008')
    // 100.01 shared two ways: the first a cent larger.
    expect(first).toHaveValue(50.01)
    expect(second).toHaveValue(50)
    await userEvent.clear(first)
    await userEvent.type(first, '70')
    expect(screen.getByText(/must add up to/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save shares' })).toBeDisabled()
    await userEvent.clear(second)
    await userEvent.type(second, '30.01')
    await userEvent.click(screen.getByRole('button', { name: 'Save shares' }))
    expect(api.shareItemSetPrice).toHaveBeenCalledWith(11, {
      item_ids: [7, 8],
      prices: [
        { item_id: 7, item_cost: '70.00' },
        { item_id: 8, item_cost: '30.01' },
      ],
    })
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
  })

  it('leaves its set', async () => {
    api.getItemSetOf.mockResolvedValueOnce(SET).mockResolvedValue(null)
    api.removeItemSetMember.mockResolvedValue(null)
    renderWithProviders(<ItemSetPanel item={NOTE} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Leave set' }))
    expect(api.removeItemSetMember).toHaveBeenCalledWith(11, 7)
    expect(await screen.findByText('Not in a set.')).toBeInTheDocument()
  })
})
