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

  it('sends an offer as the subject', async () => {
    api.getThread.mockResolvedValue(thread([]))
    api.sendMessage.mockResolvedValue(message(10, { buyer_offer_id: 4 }))
    show('/messages?offer=4')

    expect(await screen.findByText('About: Offer #4')).toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox'), 'Would you take less?')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() =>
      expect(api.sendMessage).toHaveBeenCalledWith('Would you take less?', {
        buyer_offer_id: 4,
      }),
    )
  })

  it("links a message about an offer to the buyer's offers", async () => {
    api.getThread.mockResolvedValue(
      thread([message(1, { body: 'about my offer', buyer_offer_id: 4 })]),
    )
    show()

    expect(await screen.findByRole('link', { name: 'Offer #4' })).toHaveAttribute(
      'href',
      '/offers',
    )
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

  it('asks for the earlier page once on a double click', async () => {
    let resolve
    api.getThread
      .mockResolvedValueOnce(thread([message(5)], { older: true }))
      .mockReturnValueOnce(new Promise((r) => (resolve = r)))
    show()

    const more = await screen.findByRole('button', { name: 'Show earlier messages' })
    fireEvent.click(more)
    fireEvent.click(more)
    resolve(thread([message(4)]))

    await screen.findByText('message 4')
    expect(api.getThread).toHaveBeenCalledTimes(2)
    expect(screen.getAllByText('message 4')).toHaveLength(1)
  })

  it('tells the shell when it has marked messages read', async () => {
    const heard = vi.fn()
    window.addEventListener('ccweb:messages-read', heard)
    api.getThread.mockResolvedValue(thread([message(2)]))
    show()
    await waitFor(() => expect(heard).toHaveBeenCalled())
    window.removeEventListener('ccweb:messages-read', heard)
  })

  it('posts no read marker on an empty thread', async () => {
    api.getThread.mockResolvedValue(thread([]))
    show()
    await screen.findByText('No messages yet.')
    expect(api.markMessagesRead).not.toHaveBeenCalled()
  })

  it('counts an emoji as one character', async () => {
    api.getThread.mockResolvedValue(thread([]))
    show()
    const box = await screen.findByRole('textbox')
    fireEvent.change(box, { target: { value: '\u{1F600}'.repeat(4000) } })
    expect(screen.getByText('4000 / 4000')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled()
  })

  it('ignores an address id that is not a safe integer', async () => {
    api.getThread.mockResolvedValue(thread([]))
    show('/messages?listing=99999999999999999999')
    await screen.findByRole('textbox')
    expect(screen.queryByText(/About:/)).not.toBeInTheDocument()
  })

  it('clears an earlier load error when a later load succeeds', async () => {
    api.getThread
      .mockResolvedValueOnce(thread([message(5)], { older: true }))
      .mockRejectedValueOnce(new Error('Request failed'))
      .mockResolvedValueOnce(thread([message(4)]))
    show()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Show earlier messages' }),
    )
    expect(await screen.findByText('Request failed')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show earlier messages' }))
    await screen.findByText('message 4')
    expect(screen.queryByText('Request failed')).not.toBeInTheDocument()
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
