// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({ api: { getSameListing: vi.fn() } }))

import { api } from '../../api'
import SameListing from './SameListing'

const TUBE = { item_code: 'CC-006127', piece_count: 20, same_purchase: true }

beforeEach(() => vi.clearAllMocks())

describe('SameListing', () => {
  it('names what the listing already has', async () => {
    api.getSameListing.mockResolvedValue({
      total: 5,
      items: [TUBE, { item_code: 'CC-000009', piece_count: 1, same_purchase: false }],
    })
    render(<SameListing itemId={7} listing=" 287335120458 " />)
    expect(await screen.findByRole('status')).toHaveTextContent(
      'This listing is already recorded as CC-006127 (20 pieces, on this purchase), ' +
        'CC-000009 (1 piece, on another purchase) and 3 more. If this is not another ' +
        'one, close without saving.',
    )
    expect(api.getSameListing).toHaveBeenCalledWith(7, '287335120458')
  })

  it('says nothing for a listing with no other items, or none typed', async () => {
    api.getSameListing.mockResolvedValue({ total: 0, items: [] })
    const { rerender } = render(<SameListing itemId={7} listing="1" />)
    await waitFor(() => expect(api.getSameListing).toHaveBeenCalledTimes(1))
    expect(screen.queryByRole('status')).toBeNull()
    rerender(<SameListing itemId={7} listing={null} />)
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('shows nothing when the search fails', async () => {
    api.getSameListing.mockRejectedValue(new Error('boom'))
    render(<SameListing itemId={7} listing="1" />)
    await waitFor(() => expect(api.getSameListing).toHaveBeenCalled())
    expect(screen.queryByRole('status')).toBeNull()
  })
})
