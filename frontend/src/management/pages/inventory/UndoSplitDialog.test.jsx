// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: { previewUndoSplit: vi.fn(), undoSplit: vi.fn() },
}))

import { api } from '../../api'
import { FIELD_HELP } from '../../fieldHelp'
import { renderWithProviders } from '../../../test/helpers'
import UndoSplitDialog from './UndoSplitDialog'

const piece = (n, more = {}) => ({
  item_code: `CC-00010${n}`,
  description: `Half Dollar ${n}`,
  changed: [],
  photographs: 0,
  ...more,
})
const PLAN = {
  item_code: 'CC-000007',
  total_cost: '99.95',
  pieces: [piece(1), piece(2)],
}

function open() {
  const on = { onUndone: vi.fn(), onClose: vi.fn() }
  const view = renderWithProviders(
    <UndoSplitDialog lotId={7} lotCode="CC-000007" {...on} />,
  )
  return { ...on, ...view }
}

beforeEach(() => {
  vi.clearAllMocks()
  api.previewUndoSplit.mockResolvedValue(PLAN)
  api.undoSplit.mockResolvedValue(PLAN)
})

describe('UndoSplitDialog', () => {
  it('names the pieces, undoes the split, and says so before it closes', async () => {
    const user = userEvent.setup()
    const { onUndone, onClose } = open()

    expect(await screen.findByText('CC-000101')).toBeVisible()
    expect(screen.queryByRole('checkbox')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Undo the split' }))

    expect(api.undoSplit).toHaveBeenCalledWith(7, { discard_changes: false })
    expect(await screen.findByRole('status')).toHaveTextContent(
      'CC-000007 is one item again, costing 99.95. Its 2 pieces were deleted.',
    )
    expect(onUndone).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Done' }))
    expect(onUndone).toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('asks before discarding what was entered on a piece', async () => {
    const user = userEvent.setup()
    api.previewUndoSplit.mockResolvedValue({
      ...PLAN,
      pieces: [piece(1, { changed: ['rating'], photographs: 2 }), piece(2)],
    })
    open()

    expect(await screen.findByText(/, 2 photographs$/)).toBeVisible()
    const button = screen.getByRole('button', { name: 'Undo the split' })
    expect(button).toBeDisabled()
    const box = screen.getByRole('checkbox', {
      name: 'Discard what was entered on the pieces',
    })
    expect(FIELD_HELP[box.closest('[data-help]').dataset.help]).toBeDefined()
    await user.click(box)
    await user.click(button)
    expect(api.undoSplit).toHaveBeenCalledWith(7, { discard_changes: true })
  })

  it('says why a split can no longer be undone, and offers no button', async () => {
    api.previewUndoSplit.mockRejectedValue(
      new Error('CC-000101 has been offered for sale, so the split cannot be undone'),
    )
    open()
    expect(await screen.findByText(/has been offered for sale/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Undo the split' })).toBeNull()
  })

  it('stays open with the reason when the server refuses it', async () => {
    const user = userEvent.setup()
    api.undoSplit.mockRejectedValue(new Error('CC-000102 is in sales lot #3'))
    const { onUndone } = open()
    await user.click(await screen.findByRole('button', { name: 'Undo the split' }))
    expect(await screen.findByText('CC-000102 is in sales lot #3')).toBeVisible()
    expect(onUndone).not.toHaveBeenCalled()
  })
})
