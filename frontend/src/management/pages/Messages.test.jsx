// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: {
    listConversations: vi.fn(),
    getConversation: vi.fn(),
    sendConversationMessage: vi.fn(),
    markConversationRead: vi.fn(),
    setCustomerBlocked: vi.fn(),
  },
}))

import { api } from '../api'
import Messages from './Messages'
import { adminAuth, renderWithProviders } from '../../test/helpers'
import { uncovered } from '../../test/helpCoverage'

const summary = (id, extra = {}) => ({
  id,
  customer_id: id + 100,
  customer_name: `Buyer ${id}`,
  customer_email: `buyer${id}@example.com`,
  last_message_at: '2026-03-14T12:00:00Z',
  preview: `preview ${id}`,
  unread: 0,
  blocked: false,
  ...extra,
})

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

const conversation = (messages, extra = {}) => ({
  ...summary(4),
  messages,
  older: false,
  ...extra,
})

const show = (route) =>
  renderWithProviders(
    <Routes>
      <Route path="/messages" element={<Messages />} />
      <Route path="/messages/:id" element={<Messages />} />
    </Routes>,
    { auth: adminAuth(), route },
  )

beforeEach(() => {
  vi.clearAllMocks()
  api.markConversationRead.mockResolvedValue(null)
})

describe('console Messages list', () => {
  it('lists unread conversations first', async () => {
    api.listConversations.mockResolvedValue([
      summary(1, { preview: 'old and read' }),
      summary(2, { preview: 'new and unread', unread: 3 }),
    ])
    show('/messages')

    await screen.findByText('new and unread')
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows[0]).toHaveTextContent('Buyer 2')
    expect(rows[0]).toHaveTextContent('buyer2@example.com')
    expect(rows[0]).toHaveTextContent('3 unread')
    expect(rows[1]).toHaveTextContent('Buyer 1')
    expect(rows[1]).not.toHaveTextContent('unread')
  })

  it('opens a conversation from its row', async () => {
    api.listConversations.mockResolvedValue([summary(1)])
    api.getConversation.mockResolvedValue(conversation([message(1)], { id: 1 }))
    show('/messages')

    await userEvent.click(await screen.findByRole('link', { name: 'Buyer 1' }))

    expect(await screen.findByTestId('message-body')).toHaveTextContent('message 1')
    expect(api.getConversation).toHaveBeenCalledWith(1, undefined)
  })

  it('says when there are none', async () => {
    api.listConversations.mockResolvedValue([])
    show('/messages')
    expect(await screen.findByText(/No conversations yet/)).toBeInTheDocument()
  })

  it('shows a load failure', async () => {
    api.listConversations.mockRejectedValue(new Error('Request failed'))
    show('/messages')
    expect(await screen.findByText('Request failed')).toHaveClass('error')
  })
})

describe('console conversation', () => {
  it('shows the thread with names and subject links', async () => {
    api.getConversation.mockResolvedValue(
      conversation([
        message(1, { body: 'first one' }),
        message(2, { body: 'second one', from_owner: true }),
        message(3, { listing_id: 9, listing_title: 'Morgan Dollar' }),
        message(4, { sales_order_id: 5 }),
      ]),
    )
    show('/messages/4')

    const bodies = (await screen.findAllByTestId('message-body')).map(
      (n) => n.textContent,
    )
    expect(bodies).toEqual(['first one', 'second one', 'message 3', 'message 4'])
    expect(screen.getAllByText('Buyer 4')).toHaveLength(3)
    expect(screen.getAllByText('You')).toHaveLength(1)
    expect(screen.getByRole('link', { name: 'Morgan Dollar' })).toHaveAttribute(
      'href',
      '/listings',
    )
    expect(screen.getByRole('link', { name: 'Order #5' })).toHaveAttribute(
      'href',
      '/sales',
    )
  })

  it('renders a message as text', async () => {
    api.getConversation.mockResolvedValue(
      conversation([message(1, { body: '<b>bold</b>' })]),
    )
    const { container } = show('/messages/4')

    expect(await screen.findByText('<b>bold</b>')).toBeInTheDocument()
    expect(container.querySelector('b')).toBeNull()
  })

  it('marks read on opening', async () => {
    api.getConversation.mockResolvedValue(
      conversation([message(4), message(7, { from_owner: true })]),
    )
    show('/messages/4')

    await waitFor(() => expect(api.markConversationRead).toHaveBeenCalledWith(4, 7))
  })

  it('posts no read marker on an empty thread', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    show('/messages/4')
    await screen.findByText('No messages yet.')
    expect(api.markConversationRead).not.toHaveBeenCalled()
  })

  it('replies and shows the reply', async () => {
    api.getConversation.mockResolvedValue(conversation([message(1)]))
    api.sendConversationMessage.mockResolvedValue(
      message(2, { body: 'Yes, it is original', from_owner: true }),
    )
    show('/messages/4')

    await userEvent.type(await screen.findByRole('textbox'), '  Yes, it is original ')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() =>
      expect(api.sendConversationMessage).toHaveBeenCalledWith(
        4,
        '  Yes, it is original ',
        {},
      ),
    )
    expect(await screen.findByText('Yes, it is original')).toBeInTheDocument()
    expect(screen.getByRole('textbox')).toHaveValue('')
    await waitFor(() => expect(api.markConversationRead).toHaveBeenCalledWith(4, 2))
  })

  it('links a message about an offer to that offer on the Offers page', async () => {
    api.getConversation.mockResolvedValue(
      conversation([message(1, { body: 'about my offer', buyer_offer_id: 6 })]),
    )
    show('/messages/4')

    expect(await screen.findByRole('link', { name: 'Offer #6' })).toHaveAttribute(
      'href',
      '/buyer-offers?offer_id=6',
    )
  })

  it('sends an offer as the subject, once, and can leave it off', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    api.sendConversationMessage.mockResolvedValue(
      message(2, { body: 'Can you do 85?', from_owner: true, buyer_offer_id: 6 }),
    )
    show('/messages/4?offer=6')

    expect(await screen.findByText(/About: Offer #6/)).toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox'), 'Can you do 85?')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() =>
      expect(api.sendConversationMessage).toHaveBeenCalledWith(4, 'Can you do 85?', {
        buyer_offer_id: 6,
      }),
    )
    // Sent with the first message only: the next is about nothing named.
    await waitFor(() => expect(screen.queryByText(/About: Offer #6/)).toBeNull())
  })

  it('removes the offer as the subject on request', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    api.sendConversationMessage.mockResolvedValue(message(2, { from_owner: true }))
    show('/messages/4?offer=6')

    await screen.findByText(/About: Offer #6/)
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await userEvent.type(screen.getByRole('textbox'), 'hello')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() =>
      expect(api.sendConversationMessage).toHaveBeenCalledWith(4, 'hello', {}),
    )
  })

  it('keeps the text when the send is refused', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    api.sendConversationMessage.mockRejectedValue(new Error('Not found'))
    show('/messages/4')

    await userEvent.type(await screen.findByRole('textbox'), 'keep me')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('Not found')).toHaveClass('error')
    expect(screen.getByRole('textbox')).toHaveValue('keep me')
  })

  it('counts characters, emoji as one, and stops at 4000', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    show('/messages/4')

    const box = await screen.findByRole('textbox')
    const send = screen.getByRole('button', { name: 'Send' })
    expect(send).toBeDisabled()
    fireEvent.change(box, { target: { value: '\u{1F600}'.repeat(4000) } })
    expect(screen.getByText('4000 / 4000')).toBeInTheDocument()
    expect(send).toBeEnabled()
    fireEvent.change(box, { target: { value: 'a'.repeat(4001) } })
    expect(send).toBeDisabled()
    fireEvent.change(box, { target: { value: '   ' } })
    expect(send).toBeDisabled()
  })

  it('asks for the earlier page once on a double click, without repeats', async () => {
    let resolve
    api.getConversation
      .mockResolvedValueOnce(conversation([message(5)], { older: true }))
      .mockReturnValueOnce(new Promise((r) => (resolve = r)))
    show('/messages/4')

    const more = await screen.findByRole('button', { name: 'Show earlier messages' })
    fireEvent.click(more)
    fireEvent.click(more)
    resolve(conversation([message(4), message(5)]))

    await screen.findByText('message 4')
    expect(api.getConversation).toHaveBeenCalledTimes(2)
    expect(api.getConversation).toHaveBeenLastCalledWith(4, 5)
    expect(screen.getAllByText('message 5')).toHaveLength(1)
  })

  it('blocks and unblocks', async () => {
    api.getConversation.mockResolvedValue(conversation([message(1)]))
    api.setCustomerBlocked.mockResolvedValue(null)
    show('/messages/4')

    expect(await screen.findByText(/stops their messages/i)).toBeInTheDocument()
    expect(screen.queryByText(/offers/i)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Block messages' }))
    await waitFor(() =>
      expect(api.setCustomerBlocked).toHaveBeenLastCalledWith(104, true),
    )

    await userEvent.click(
      await screen.findByRole('button', { name: 'Unblock messages' }),
    )
    await waitFor(() =>
      expect(api.setCustomerBlocked).toHaveBeenLastCalledWith(104, false),
    )
    expect(
      await screen.findByRole('button', { name: 'Block messages' }),
    ).toBeInTheDocument()
  })

  it('shows a blocked buyer as blocked, and the owner may still write', async () => {
    api.getConversation.mockResolvedValue(conversation([], { blocked: true }))
    show('/messages/4')
    expect(
      await screen.findByRole('button', { name: 'Unblock messages' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('textbox')).toBeInTheDocument()
  })

  it('shows a block failure and keeps the state', async () => {
    api.getConversation.mockResolvedValue(conversation([message(1)]))
    api.setCustomerBlocked.mockRejectedValue(new Error('Request failed'))
    show('/messages/4')

    await userEvent.click(await screen.findByRole('button', { name: 'Block messages' }))
    expect(await screen.findByText('Request failed')).toHaveClass('error')
    expect(screen.getByRole('button', { name: 'Block messages' })).toBeInTheDocument()
  })

  it('shows a load failure', async () => {
    api.getConversation.mockRejectedValue(new Error('Not found'))
    show('/messages/4')
    expect(await screen.findByText('Not found')).toHaveClass('error')
  })

  it('shows an address id that is not a number as not found', () => {
    show('/messages/abc')
    expect(screen.getByText('Not found')).toHaveClass('error')
    show('/messages/99999999999999999999')
    expect(screen.getAllByText('Not found')).toHaveLength(2)
    expect(api.getConversation).not.toHaveBeenCalled()
  })

  it('sends once while a send is out', async () => {
    api.getConversation.mockResolvedValue(conversation([]))
    api.sendConversationMessage.mockReturnValue(new Promise(() => {}))
    show('/messages/4')

    fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'hello' } })
    const form = screen.getByRole('button', { name: 'Send' }).closest('form')
    fireEvent.submit(form)
    fireEvent.submit(form)

    expect(api.sendConversationMessage).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
  })

  it('shows a failed Show earlier as an error and keeps the thread', async () => {
    api.getConversation
      .mockResolvedValueOnce(conversation([message(5)], { older: true }))
      .mockRejectedValueOnce(new Error('Request failed'))
    show('/messages/4')

    await userEvent.click(
      await screen.findByRole('button', { name: 'Show earlier messages' }),
    )

    expect(await screen.findByText('Request failed')).toHaveClass('error')
    expect(screen.getByText('message 5')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show earlier messages' })).toBeEnabled()
  })

  it('shows script and image markup as text', async () => {
    const script = '<script>alert(1)</script>'
    const img = '<img src=x onerror="alert(2)">'
    api.getConversation.mockResolvedValue(
      conversation([message(1, { body: script }), message(2, { body: img })]),
    )
    const { container } = show('/messages/4')

    expect(await screen.findByText(script)).toBeInTheDocument()
    expect(screen.getByText(img)).toBeInTheDocument()
    expect(container.querySelector('script, img')).toBeNull()
  })

  it('explains the reply box', async () => {
    api.getConversation.mockResolvedValue(conversation([message(1)]))
    show('/messages/4')
    await screen.findByRole('textbox')
    expect(uncovered(document.body)).toEqual([])
  })
})

describe('console Messages list rows', () => {
  it('labels every cell of a stacked row', async () => {
    api.listConversations.mockResolvedValue([summary(1, { unread: 2 })])
    show('/messages')
    await screen.findByText('2 unread')
    const cells = [...screen.getAllByRole('row')[1].querySelectorAll('td')]
    expect(cells.every((td) => td.hasAttribute('data-label'))).toBe(true)
    expect(screen.getByText('2 unread').closest('td')).toHaveAttribute(
      'data-label',
      'Unread',
    )
  })
})
