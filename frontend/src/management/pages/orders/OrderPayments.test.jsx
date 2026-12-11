// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: { refundOrder: vi.fn(), clearOrderAttention: vi.fn() },
}))

import { api } from '../../api'
import OrderPayments from './OrderPayments'
import { uncovered } from '../../../test/helpCoverage'

const PAYMENT = {
  method: 'card',
  display_hint: 'Visa ending 4242',
  amount: '189.00',
  status: 'captured',
  captured_at: '2026-09-14T15:05:00Z',
  refunds: [
    { amount: '50.00', source: 'console', refunded_at: '2026-09-15T10:00:00Z' },
  ],
  disputes: [
    {
      reason: 'ITEM_NOT_RECEIVED',
      status: 'OPEN',
      opened_at: '2026-09-16T10:00:00Z',
      resolved_at: null,
    },
  ],
  refundable: '139.00',
}

const ORDER = {
  id: 12,
  version: 3,
  status: 'paid',
  paid_by_paypal: true,
  attention: 'Dispute opened on PayPal',
  payments: [PAYMENT],
}

function show(order = ORDER) {
  const onSaved = vi.fn()
  const onReload = vi.fn()
  render(
    <OrderPayments
      order={order}
      onClose={vi.fn()}
      onSaved={onSaved}
      onReload={onReload}
    />,
  )
  return { onSaved, onReload, user: userEvent.setup() }
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('OrderPayments', () => {
  it('shows the payment, its refunds and its disputes', () => {
    show()
    expect(screen.getByText('Visa ending 4242')).toBeInTheDocument()
    expect(screen.getByText('$189.00')).toBeInTheDocument()
    expect(screen.getByText(/refunded \$50\.00/i)).toBeInTheDocument()
    expect(screen.getByText(/ITEM_NOT_RECEIVED/)).toBeInTheDocument()
    expect(screen.getByText(/OPEN/)).toBeInTheDocument()
  })

  it('offers all that is left to refund, and refunds it at the order version', async () => {
    api.refundOrder.mockResolvedValue({ ...ORDER, version: 4, refund_note: null })
    const { user, onSaved } = show()
    expect(screen.getByLabelText('Refund amount')).toHaveValue('139.00')
    expect(screen.getByText(/\$139\.00 can still be refunded/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Refund' }))

    expect(window.confirm).toHaveBeenCalledWith(
      'Refund $139.00 to the buyer through PayPal? This cannot be undone here.',
    )
    expect(api.refundOrder).toHaveBeenCalledWith(12, '139.00', 3)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(onSaved.mock.calls[0][0].version).toBe(4)
  })

  it('refunds a smaller amount when one is typed', async () => {
    api.refundOrder.mockResolvedValue({ ...ORDER, version: 4, refund_note: null })
    const { user } = show()
    const box = screen.getByLabelText('Refund amount')
    await user.clear(box)
    await user.type(box, '25.5')
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(window.confirm).toHaveBeenCalledWith(
      'Refund $25.50 to the buyer through PayPal? This cannot be undone here.',
    )
    expect(api.refundOrder).toHaveBeenCalledWith(12, '25.50', 3)
  })

  it('sends nothing when the question is declined', async () => {
    window.confirm.mockReturnValue(false)
    const { user } = show()
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(api.refundOrder).not.toHaveBeenCalled()
  })

  it('refuses an amount above what is left, or not money, before asking', async () => {
    const { user } = show()
    const box = screen.getByLabelText('Refund amount')
    await user.clear(box)
    await user.type(box, '140.00')
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(screen.getByText(/at most \$139\.00/)).toBeInTheDocument()
    await user.clear(box)
    await user.type(box, 'abc')
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(screen.getByText(/Enter the amount to refund/)).toBeInTheDocument()
    expect(window.confirm).not.toHaveBeenCalled()
    expect(api.refundOrder).not.toHaveBeenCalled()
  })

  it("shows the server's note when it refunded another amount", async () => {
    api.refundOrder.mockResolvedValue({
      ...ORDER,
      version: 4,
      refund_note:
        'PayPal returned an earlier refund of 50.00; nothing new was refunded.',
    })
    const { user } = show()
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(await screen.findByText(/earlier refund of 50\.00/)).toBeInTheDocument()
  })

  it('disables the button while the request is out', async () => {
    let finish
    api.refundOrder.mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const { user } = show()
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(screen.getByRole('button', { name: 'Refunding...' })).toBeDisabled()
    finish({ ...ORDER, version: 4, refund_note: null })
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Refund' })).toBeEnabled(),
    )
  })

  it('shows the may-have-been-made answer, reloads the order and does not retry', async () => {
    const said =
      'PayPal did not answer; the refund may have been made. Reload the order before trying again.'
    api.refundOrder.mockRejectedValue(new Error(said))
    const { user, onReload } = show()
    await user.click(screen.getByRole('button', { name: 'Refund' }))
    expect(await screen.findByText(said)).toBeInTheDocument()
    expect(onReload).toHaveBeenCalled()
    expect(api.refundOrder).toHaveBeenCalledTimes(1)
  })

  it('offers no Refund when nothing is left to refund', () => {
    show({ ...ORDER, payments: [{ ...PAYMENT, refundable: '0.00' }] })
    expect(screen.queryByRole('button', { name: 'Refund' })).toBeNull()
  })

  it('refunds against the newest captured payment, not an older one with money left', () => {
    const newest = { ...PAYMENT, refundable: '0.00' }
    const older = { ...PAYMENT, refundable: '40.00' }
    show({ ...ORDER, payments: [older, newest] })
    expect(screen.queryByRole('button', { name: 'Refund' })).toBeNull()
  })

  it('marks the attention note handled at the order version', async () => {
    api.clearOrderAttention.mockResolvedValue({ ...ORDER, attention: null, version: 4 })
    const { user, onSaved } = show()
    expect(screen.getByText('Dispute opened on PayPal')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Mark handled' }))

    expect(api.clearOrderAttention).toHaveBeenCalledWith(12, 3)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(onSaved.mock.calls[0][0].attention).toBeNull()
  })

  it('shows a capture PayPal still holds as pending, with nothing to refund', () => {
    const held = {
      ...PAYMENT,
      method: null,
      display_hint: null,
      status: 'created',
      captured_at: null,
      refunds: [],
      disputes: [],
      refundable: '0.00',
      pending: true,
    }
    show({
      ...ORDER,
      status: 'pending',
      attention: 'Payment pending at PayPal: do not cancel',
      payments: [held],
    })
    expect(screen.getByText('Pending at PayPal')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Refund' })).toBeNull()
  })

  it('has no banner when nothing needs attention', () => {
    show({ ...ORDER, attention: null })
    expect(screen.queryByRole('button', { name: 'Mark handled' })).toBeNull()
  })

  it('explains the refund amount box', () => {
    show()
    expect(uncovered(document.body)).toEqual([])
  })
})
