// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({ api: { compareEbayTotals: vi.fn() } }))

import { api } from '../../api'
import EbayTotals from './EbayTotals'

const FILE = new File(['x'], '2026.xlsx')
const RESULT = {
  columns: [
    { key: 'order_number', label: 'Order number', kind: 'text' },
    { key: 'difference', label: 'Difference', kind: 'money' },
  ],
  rows: [{ order_number: '20-14630-31526', difference: '6.38' }],
  drills: ['/receiving?order=3057'],
  link_column: 'order_number',
  notes: ['1 of the 1 orders in these files are in ccweb.'],
  totals: null,
}

const show = () =>
  render(
    <MemoryRouter>
      <EbayTotals />
    </MemoryRouter>,
  )

beforeEach(() => vi.clearAllMocks())

describe('EbayTotals', () => {
  it('compares the chosen files and lists the orders that differ', async () => {
    api.compareEbayTotals.mockResolvedValue(RESULT)
    show()
    await userEvent.upload(screen.getByLabelText('eBay purchase history files'), FILE)
    await userEvent.click(screen.getByRole('button', { name: 'Compare' }))
    expect(await screen.findByRole('link', { name: '20-14630-31526' })).toHaveAttribute(
      'href',
      '/receiving?order=3057',
    )
    expect(api.compareEbayTotals).toHaveBeenCalledWith([FILE])
    expect(screen.getByText(RESULT.notes[0])).toBeInTheDocument()
  })

  it('asks for a file before sending anything, and shows a refusal', async () => {
    show()
    await userEvent.click(screen.getByRole('button', { name: 'Compare' }))
    expect(screen.getByText(/Choose one or more/)).toBeInTheDocument()
    expect(api.compareEbayTotals).not.toHaveBeenCalled()

    api.compareEbayTotals.mockRejectedValue(new Error('not an Excel workbook'))
    await userEvent.upload(screen.getByLabelText('eBay purchase history files'), FILE)
    await userEvent.click(screen.getByRole('button', { name: 'Compare' }))
    expect(await screen.findByText('not an Excel workbook')).toBeInTheDocument()
  })
})
