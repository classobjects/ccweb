// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({ api: { listOrderChanges: vi.fn() } }))

import { api } from '../../api'
import OrderHistory from './OrderHistory'
import { describeChange } from './describeChange'

const at = '2026-09-15T14:40:00Z'
const row = (id, change, extra = {}) => ({
  id,
  change,
  changed_at: at,
  changed_by_email: 'admin@example.com',
  listing_id: 3,
  listing_title: 'Morgan',
  from_value: null,
  to_value: null,
  ...extra,
})

describe('OrderHistory', () => {
  it('describes a line, total and placed change', () => {
    expect(describeChange(row(1, 'quantity', { from_value: '2', to_value: '3' }))).toBe(
      'Morgan quantity 2 -> 3',
    )
    expect(
      describeChange(
        row(2, 'unit_price', { from_value: '189.00', to_value: '150.00' }),
      ),
    ).toBe('Morgan price $189.00 -> $150.00')
    expect(describeChange(row(3, 'line_added', { to_value: '1 @ 10.00' }))).toBe(
      'added Morgan: 1 @ 10.00',
    )
    expect(describeChange(row(4, 'line_removed', { from_value: '2 @ 189.00' }))).toBe(
      'removed Morgan (was 2 @ 189.00)',
    )
    expect(
      describeChange(
        row(5, 'total', {
          listing_title: null,
          from_value: '378.00',
          to_value: '450.00',
        }),
      ),
    ).toBe('total $378.00 -> $450.00')
    expect(describeChange(row(6, 'placed', { to_value: 'admin@example.com' }))).toBe(
      'placed by admin@example.com',
    )
  })

  it('reads payment, refund, dispute and attention changes as plain words', () => {
    expect(
      describeChange(row(7, 'payment', { to_value: '189.00 by Visa ending 4242' })),
    ).toBe('payment: $189.00 by Visa ending 4242')
    expect(
      describeChange(
        row(13, 'payment', { to_value: 'PayPal refunded 50.00 (70.00 was asked)' }),
      ),
    ).toBe('payment: PayPal refunded $50.00 ($70.00 was asked)')
    expect(
      describeChange(row(14, 'payment', { to_value: 'Capture pending at PayPal' })),
    ).toBe('payment: Capture pending at PayPal')
    expect(describeChange(row(8, 'refund', { to_value: '50.00' }))).toBe(
      'refunded $50.00',
    )
    expect(describeChange(row(9, 'dispute', { to_value: 'PP-D-1: OPEN' }))).toBe(
      'dispute PP-D-1: OPEN',
    )
    expect(
      describeChange(
        row(10, 'dispute', {
          from_value: 'PP-D-1: OPEN',
          to_value: 'PP-D-1: RESOLVED',
        }),
      ),
    ).toBe('dispute PP-D-1: OPEN -> PP-D-1: RESOLVED')
    expect(
      describeChange(row(11, 'attention', { to_value: 'Dispute opened on PayPal' })),
    ).toBe('needs attention: Dispute opened on PayPal')
    expect(
      describeChange(row(12, 'attention', { from_value: 'Dispute opened on PayPal' })),
    ).toBe('attention handled (was: Dispute opened on PayPal)')
    expect(
      describeChange(
        row(15, 'offer', {
          to_value: 'Placed from offer 5 at 70.00, accepted by Test Admin',
        }),
      ),
    ).toBe('Placed from offer 5 at $70.00, accepted by Test Admin')
  })

  it('shows the figures and ship-to address of a shipped order', async () => {
    api.listOrderChanges.mockResolvedValue([])
    render(
      <OrderHistory
        order={{
          id: 12,
          status: 'shipped',
          subtotal_amount: '378.00',
          shipping_amount: '8.50',
          tax_amount: '31.20',
          total_amount: '417.70',
          shipping_address: {
            line1: '1 Main St',
            line2: null,
            city: 'Springfield',
            state: 'IL',
            postal_code: '62701',
            country: 'US',
          },
        }}
        onClose={vi.fn()}
      />,
    )
    expect(screen.getByText('Sales tax').nextSibling).toHaveTextContent('$31.20')
    expect(screen.getByText('Total').nextSibling).toHaveTextContent('$417.70')
    expect(screen.getByText('1 Main St')).toBeInTheDocument()
    expect(screen.getByText('Springfield, IL 62701')).toBeInTheDocument()
    expect(await screen.findByText('No recorded changes.')).toBeInTheDocument()
  })

  it('groups one save into one entry', async () => {
    api.listOrderChanges.mockResolvedValue([
      row(3, 'total', { from_value: '378.00', to_value: '567.00' }),
      row(2, 'quantity', { from_value: '2', to_value: '3' }),
      row(1, 'placed', {
        changed_at: '2026-09-14T10:00:00Z',
        to_value: 'customer@example.com',
      }),
    ])
    render(<OrderHistory order={{ id: 12 }} onClose={vi.fn()} />)
    const entries = await screen.findAllByRole('listitem')
    expect(entries).toHaveLength(2)
    expect(entries[0]).toHaveTextContent(
      'Morgan quantity 2 -> 3; total $378.00 -> $567.00',
    )
  })
})
