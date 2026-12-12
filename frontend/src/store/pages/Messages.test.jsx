// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../shared/api', () => ({
  api: {
    getThread: vi.fn(),
    sendMessage: vi.fn(),
    markMessagesRead: vi.fn(),
  },
}))

import { api } from '../../shared/api'
import Messages from './Messages'
import { customerAuth, renderWithProviders } from '../../test/helpers'

const BLOCKED = 'Messages to the seller are turned off for this account'

const message = (id, extra = {}) => ({
  id,
  body: `message ${id}`,
  from_owner: false,
  created_at: '2026-03-14T12:00:00Z',
  listing_id: null,
  listing_title: null,
  sales_order_id: null,
  ...extra,
})

const thread = (messages, extra = {}) => ({
  messages,
  older: false,
  can_send: true,
  cannot_send_reason: null,
  ...extra,
})

const show = (route = '/messages') =>
  renderWithProviders(<Messages />, { auth: customerAuth(), route })

beforeEach(() => {
  vi.clearAllMocks()
  api.markMessagesRead.mockResolvedValue(null)
})

describe('Messages', () => {
  it('shows the thread oldest first', async () => {
    api.getThread.mockResolvedValue(
      thread([
        message(1, { body: 'first one' }),
        message(2, { body: 'second one', from_owner: true }),
        message(3, {
          body: 'third one',
          listing_id: 9,
          listing_title: 'Morgan Dollar',
        }),
        message(4, { body: 'fourth one', sales_order_id: 5 }),
      ]),
    )
    show()

    const bodies = (await screen.findAllByTestId('message-body')).map(
      (n) => n.textContent,
    )
    expect(bodies).toEqual(['first one', 'second one', 'third one', 'fourth one'])
    expect(screen.getAllByText('You')).toHaveLength(3)
    expect(screen.getAllByText('Seller')).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'Morgan Dollar' })).toHaveAttribute(
      'href',
      '/coins/9',
    )
    expect(screen.getByRole('link', { name: 'Order #5' })).toHaveAttribute(
      'href',
      '/orders',
    )
  })

  it('renders a message as text', async () => {
    api.getThread.mockResolvedValue(
      thread([message(1, { body: '<b>bold</b>', from_owner: true })]),
    )
    const { container } = show()

    expect(await screen.findByText('<b>bold</b>')).toBeInTheDocument()
    expect(container.querySelector('b')).toBeNull()
  })

  it('loads earlier messages before the oldest shown', async () => {
    api.getThread
      .mockResolvedValueOnce(thread([message(5), message(6)], { older: true }))
      .mockResolvedValueOnce(thread([message(3), message(4)]))
    show()

    await userEvent.click(
      await screen.findByRole('button', { name: 'Show earlier messages' }),
    )

    await waitFor(() => expect(api.getThread).toHaveBeenLastCalledWith(5))
    const bodies = (await screen.findAllByTestId('message-body')).map(
      (n) => n.textContent,
    )
    expect(bodies).toEqual(['message 3', 'message 4', 'message 5', 'message 6'])
    expect(
      screen.queryByRole('button', { name: 'Show earlier messages' }),
    ).not.toBeInTheDocument()
  })

  it('marks read through the newest message', async () => {
    api.getThread.mockResolvedValue(
      thread([message(4), message(7, { from_owner: true })]),
    )
    show()

    await waitFor(() => expect(api.markMessagesRead).toHaveBeenCalledWith(7))
  })

  it('sends with the subject from the address', async () => {
    api.getThread.mockResolvedValue(thread([]))
    api.sendMessage.mockResolvedValue(
      message(8, { body: 'Is it original?', listing_id: 12 }),
    )
    show('/messages?listing=12')

    expect(await screen.findByText(/About: .*12/)).toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox'), 'Is it original?')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() =>
      expect(api.sendMessage).toHaveBeenCalledWith('Is it original?', {
        listing_id: 12,
      }),
    )
    expect(await screen.findByTestId('message-body')).toHaveTextContent(
      'Is it original?',
    )
    await waitFor(() => expect(api.markMessagesRead).toHaveBeenCalledWith(8))
    expect(screen.getByRole('textbox')).toHaveValue('')
  })

  it('sends an order as the subject and lets the buyer remove it', async () => {
    api.getThread.mockResolvedValue(thread([]))
    api.sendMessage.mockResolvedValue(message(9, { sales_order_id: 3 }))
    show('/messages?order=3')

    expect(await screen.findByText(/About: .*3/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
    expect(screen.queryByText(/About:/)).not.toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox'), 'hello')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledWith('hello', {}))
  })

  it('keeps the text when the send is refused', async () => {
    api.getThread.mockResolvedValue(thread([]))
    api.sendMessage.mockRejectedValue(
      new Error('You can send at most 20 messages a day'),
    )
    show()

    await userEvent.type(await screen.findByRole('textbox'), 'please keep me')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(
      await screen.findByText('You can send at most 20 messages a day'),
    ).toHaveClass('error')
    expect(screen.getByRole('textbox')).toHaveValue('please keep me')
  })

  it('counts characters and stops at 4000', async () => {
    api.getThread.mockResolvedValue(thread([]))
    show()

    const box = await screen.findByRole('textbox')
    const send = screen.getByRole('button', { name: 'Send' })
    expect(send).toBeDisabled()
    expect(screen.getByText('0 / 4000')).toBeInTheDocument()

    fireEvent.change(box, { target: { value: 'a'.repeat(4000) } })
    expect(screen.getByText('4000 / 4000')).toBeInTheDocument()
    expect(send).toBeEnabled()

    fireEvent.change(box, { target: { value: 'a'.repeat(4001) } })
    expect(screen.getByText('4001 / 4000')).toBeInTheDocument()
    expect(send).toBeDisabled()

    fireEvent.change(box, { target: { value: '   ' } })
    expect(send).toBeDisabled()
  })

  it('replaces the composer when the email is unconfirmed', async () => {
    api.getThread.mockResolvedValue(
      thread([message(1)], { can_send: false, cannot_send_reason: 'email_unverified' }),
    )
    show()

    expect(await screen.findByText(/to send messages/)).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: /confirm your email address/i }),
    ).toHaveAttribute('href', '/account')
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('replaces the composer with the blocked sentence', async () => {
    api.getThread.mockResolvedValue(
      thread([], { can_send: false, cannot_send_reason: 'blocked' }),
    )
    show()

    expect(await screen.findByText(BLOCKED)).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })

  it('shows a load failure as an error', async () => {
    api.getThread.mockRejectedValue(new Error('Request failed'))
    show()
    const err = await screen.findByText('Request failed')
    expect(within(err.parentElement).queryByRole('textbox')).toBeNull()
  })
})
