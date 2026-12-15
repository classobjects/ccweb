// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: { takeOut: vi.fn() },
}))

import { api } from '../../api'
import { FIELD_HELP } from '../../fieldHelp'
import { renderWithProviders } from '../../../test/helpers'
import TakeOutDialog from './TakeOutDialog'

// A roll of twenty copper rounds, used one at a time.
const ROLL = {
  id: 7,
  item_code: 'CC-000007',
  piece_count: 20,
  item_cost: '30.00',
  shipping_cost: '4.00',
  sale_state: [],
}

const RESULT = {
  item_code: 'CC-000007',
  piece_count: 19,
  item_cost: '28.50',
  shipping_cost: '3.80',
  piece: { item_code: 'CC-000099', piece_count: 1, total_cost: '1.70' },
}

function open(item = ROLL) {
  const onTaken = vi.fn()
  renderWithProviders(<TakeOutDialog item={item} onTaken={onTaken} onClose={vi.fn()} />)
  return onTaken
}

beforeEach(() => {
  vi.clearAllMocks()
  api.takeOut.mockResolvedValue(RESULT)
})

describe('TakeOutDialog', () => {
  it('takes one out by default, with its share of the cost', async () => {
    const user = userEvent.setup()
    const onTaken = open()

    expect(screen.getByLabelText('How many to take out')).toHaveValue('1')
    expect(screen.getByText(/about 1\.50 of its 30\.00 cost/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Take out 1' }))

    expect(api.takeOut).toHaveBeenCalledWith(7, { count: 1 })
    expect(onTaken).toHaveBeenCalledWith(RESULT)
  })

  it('takes several out at once', async () => {
    const user = userEvent.setup()
    open()
    const box = screen.getByLabelText('How many to take out')
    await user.clear(box)
    await user.type(box, '5')
    await user.click(screen.getByRole('button', { name: 'Take out 5' }))

    expect(api.takeOut).toHaveBeenCalledWith(7, { count: 5 })
  })

  it('will not take out all of them: the roll itself is the last', async () => {
    const user = userEvent.setup()
    open()
    const box = screen.getByLabelText('How many to take out')
    await user.clear(box)
    await user.type(box, '20')

    expect(screen.getByText(/fewer than 20/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Take out 20' }))
    expect(api.takeOut).not.toHaveBeenCalled()
  })

  it('asks first when the roll is listed, and says so when sent', async () => {
    const user = userEvent.setup()
    open({ ...ROLL, sale_state: [{ kind: 'listing', text: 'Listed in the shop' }] })

    await user.click(screen.getByRole('button', { name: 'Take out 1' }))
    expect(api.takeOut).not.toHaveBeenCalled()
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Take out 1' }))

    expect(api.takeOut).toHaveBeenCalledWith(7, {
      count: 1,
      acknowledge_for_sale: true,
    })
  })

  it("shows the server's refusal and stays open", async () => {
    const user = userEvent.setup()
    api.takeOut.mockRejectedValue(new Error('CC-000007 appears in an order'))
    const onTaken = open()

    await user.click(screen.getByRole('button', { name: 'Take out 1' }))

    expect(await screen.findByText('CC-000007 appears in an order')).toBeVisible()
    expect(onTaken).not.toHaveBeenCalled()
  })

  it('has a help topic for its box', () => {
    expect(FIELD_HELP.take_out_count.title).toBe('How many')
    expect(FIELD_HELP.take_out.title).toBe('Take out')
  })
})
