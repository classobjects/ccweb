// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({ api: { deletePurchaseOrder: vi.fn() } }))

import { ReferenceContext } from '../../shared/reference-context'
import { api } from '../api'
import DeletePurchase from './DeletePurchase'

const LINES = [
  { id: 1, item_code: 'CC-000001', status: 'ordered', description: '1921 Morgan' },
  {
    id: 2,
    item_code: 'CC-000002',
    status: 'received',
    description: '',
    source_title: 'LOT 7',
  },
]

function show(lines) {
  const onDeleted = vi.fn()
  render(
    <ReferenceContext.Provider
      value={{
        tables: {
          item_status: [
            { code: 'ordered', label: 'Ordered' },
            { code: 'received', label: 'Received' },
          ],
        },
        load: () => {},
      }}
    >
      <DeletePurchase
        purchase={{ id: 22, order_number: '25-1', lines }}
        onDeleted={onDeleted}
        onClose={vi.fn()}
      />
    </ReferenceContext.Provider>,
  )
  return { onDeleted, user: userEvent.setup() }
}

describe('DeletePurchase', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.deletePurchaseOrder.mockResolvedValue(null)
  })

  it('lists the items that go with it, and says how many it showed', async () => {
    const { user, onDeleted } = show(LINES)
    expect(screen.getByText('CC-000001 (Ordered): 1921 Morgan')).toBeInTheDocument()
    expect(screen.getByText('CC-000002 (Received): LOT 7')).toBeInTheDocument()
    expect(api.deletePurchaseOrder).not.toHaveBeenCalled()
    await user.click(
      screen.getByRole('button', { name: 'Delete purchase and 2 items' }),
    )
    expect(api.deletePurchaseOrder).toHaveBeenCalledWith(22, 2)
    await waitFor(() => expect(onDeleted).toHaveBeenCalled())
  })

  it('deletes one with no items', async () => {
    const { user } = show([])
    expect(screen.getByText(/It has no items/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Delete purchase' }))
    expect(api.deletePurchaseOrder).toHaveBeenCalledWith(22, 0)
  })

  it('shows why it was refused and stays open', async () => {
    api.deletePurchaseOrder.mockRejectedValue(new Error('CC-000002 has been offered'))
    const { user, onDeleted } = show(LINES)
    const button = screen.getByRole('button', { name: 'Delete purchase and 2 items' })
    await user.click(button)
    expect(await screen.findByText('CC-000002 has been offered')).toBeInTheDocument()
    expect(onDeleted).not.toHaveBeenCalled()
    expect(button).toBeEnabled()
  })
})
