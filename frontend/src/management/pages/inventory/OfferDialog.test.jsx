// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import userEvent from '@testing-library/user-event'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: {
    listSalesVenues: vi.fn(),
    getOfferTitles: vi.fn(),
    createOffers: vi.fn(),
  },
}))

import { api } from '../../api'
import OfferDialog from './OfferDialog'
import {
  estimatedFees,
  hasDefaultFees,
  netAfterFees,
  netMarginPercent,
  priceForMargin,
  priceForMarginOnAll,
  suggestedPrice,
} from '../platform-rates'
import { ApiError } from '../../../shared/api'
import { renderWithProviders } from '../../../test/helpers'
import { uncovered } from '../../../test/helpCoverage'

// Two selected items: one costed, one not. `total_cost` is the cost basis an
// inventory row carries, and it arrives as a decimal string.
const ITEMS = [
  {
    id: 7,
    item_code: 'CC-000007',
    source_title: '1881-S Morgan Dollar',
    description: 'Blast white.',
    total_cost: '120.00',
  },
  {
    id: 9,
    item_code: 'CC-000009',
    source_title: '1923 Peace Dollar',
    description: 'Lightly toned.',
    total_cost: null,
  },
]

// eBay's published defaults; the web store charges itself nothing, which is
// not the same fact as "nobody has recorded what this platform charges".
const VENUES = [
  {
    id: 1,
    code: 'store',
    name: 'Web store',
    is_own_store: true,
    is_active: true,
    commission_rate: null,
    processing_rate: null,
    processing_fixed: null,
    listing_fee: null,
  },
  {
    id: 2,
    code: 'ebay',
    name: 'eBay',
    is_own_store: false,
    is_active: true,
    commission_rate: '0.1325',
    processing_rate: '0.0290',
    processing_fixed: '0.30',
    listing_fee: null,
  },
]

const LISTING = {
  id: 14,
  item_id: 7,
  item_code: 'CC-000007',
  item_title: '1881-S Morgan Dollar',
  venue: 'ebay',
  venue_name: 'eBay',
  format: 'fixed_price',
  status: 'active',
  price: '189.00',
  currency: 'USD',
  quantity_available: 1,
  title: '1881-S Morgan Dollar',
  description: 'Blast white.',
  external_id: null,
  external_url: null,
  listed_at: '2026-09-18T12:00:00Z',
  ended_at: null,
  paused_by_listing_id: null,
  cost_basis: '120.00',
  version: 1,
}

const rowFor = (code) => screen.getByRole('row', { name: new RegExp(`^${code}`) })

function renderDialog(props = {}, options) {
  return renderWithProviders(
    <OfferDialog
      items={ITEMS}
      onOffered={props.onOffered ?? vi.fn()}
      onClose={props.onClose ?? vi.fn()}
      skipped={props.skipped ?? 0}
    />,
    options,
  )
}

/** Choose eBay and put a price against each item, as the operator would. */
async function fillIn(user, { venue = 'ebay', prices = ['189.00', '99.00'] } = {}) {
  // Waited for the platform's own option, not merely for the picker: the
  // picker renders before the platforms have loaded, and choosing then would
  // be choosing from an empty list.
  await screen.findByRole('option', {
    name: VENUES.find((v) => v.code === venue).name,
  })
  await user.selectOptions(screen.getByLabelText('Platform'), venue)
  const codes = ITEMS.map((item) => item.item_code)
  for (const [index, code] of codes.entries()) {
    if (prices[index] === undefined) continue
    await user.type(screen.getByLabelText(`Price for ${code}`), prices[index])
  }
}

const offerButton = () => screen.getByRole('button', { name: /^Offer 2 for sale$/ })

beforeEach(() => {
  vi.resetAllMocks()
  api.getOfferTitles.mockResolvedValue({ titles: {} })
  api.listSalesVenues.mockResolvedValue(VENUES)
  api.createOffers.mockResolvedValue({ listings: [LISTING] })
})

describe('OfferDialog', () => {
  it('offers every selected item in one batch, as one platform and one format', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    renderDialog({ onOffered })
    await fillIn(user)
    await user.click(offerButton())

    // Exact, not objectContaining: OfferIn and OfferItemIn both forbid extra
    // fields, `item_id` is an int and `price` a Decimal Pydantic reads from a
    // string -- a float here would lose cents and a stray key is a 422.
    expect(api.createOffers).toHaveBeenCalledWith({
      venue_ids: [2],
      format: 'fixed_price',
      items: [
        {
          item_id: 7,
          price: '189.00',
          title: '1881-S Morgan Dollar',
          description: 'Blast white.',
          external_id: null,
        },
        {
          item_id: 9,
          price: '99.00',
          title: '1923 Peace Dollar',
          description: 'Lightly toned.',
          external_id: null,
        },
      ],
    })
    await waitFor(() => expect(onOffered).toHaveBeenCalledWith([LISTING]))
  })

  it('sends a minimum offer typed on a fixed-price row, and none left empty', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user)
    await user.type(screen.getByLabelText('Minimum offer for CC-000007'), '150.00')
    await user.click(offerButton())

    const { items } = api.createOffers.mock.calls[0][0]
    expect(items[0].minimum_offer).toBe('150.00')
    expect('minimum_offer' in items[1]).toBe(false)
  })

  it('asks an auction for a starting bid and, where offered, Buy It Now', async () => {
    const user = userEvent.setup()
    api.listSalesVenues.mockResolvedValue(
      VENUES.map((v) => (v.code === 'ebay' ? { ...v, supports_buy_now: true } : v)),
    )
    renderDialog()
    await screen.findByRole('option', { name: 'eBay' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'ebay')
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')

    expect(
      screen.getByRole('columnheader', { name: 'Starting bid' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Minimum offer' })).toBeNull()
    await user.type(screen.getByLabelText('Starting bid for CC-000007'), '10.00')
    await user.type(screen.getByLabelText('Starting bid for CC-000009'), '5.00')
    await user.type(screen.getByLabelText('Buy It Now for CC-000007'), '150.00')
    await user.click(offerButton())

    const body = api.createOffers.mock.calls[0][0]
    expect(body.format).toBe('auction')
    expect(body.items[0]).toMatchObject({ price: '10.00', buy_now_price: '150.00' })
    expect('buy_now_price' in body.items[1]).toBe(false)
  })

  it('asks no Buy It Now on a platform without it', async () => {
    const user = userEvent.setup()
    renderDialog()
    await screen.findByRole('option', { name: 'eBay' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'ebay')
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')

    expect(screen.queryByRole('columnheader', { name: 'Buy It Now' })).toBeNull()
  })

  it('asks a fixed-price store offer for a discount and its days, sent with it', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    await user.type(screen.getByLabelText('Discount price for CC-000007'), '150.00')
    fireEvent.change(screen.getByLabelText('Sale starts'), {
      target: { value: '2026-12-01' },
    })
    fireEvent.change(screen.getByLabelText('Sale ends'), {
      target: { value: '2026-12-31' },
    })
    await user.click(offerButton())

    const { items } = api.createOffers.mock.calls[0][0]
    expect(items[0]).toMatchObject({
      discount_price: '150.00',
      discount_starts: '2026-12-01',
      discount_ends: '2026-12-31',
    })
    expect('discount_price' in items[1]).toBe(false)
    expect('discount_starts' in items[1]).toBe(false)
  })

  it('lets a fixed-price store offer accept buyers’ offers, sent for the batch', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    const box = screen.getByRole('checkbox', { name: 'Accepts offers' })
    expect(box).not.toBeChecked()
    await user.click(box)
    await user.click(offerButton())

    expect(api.createOffers.mock.calls[0][0]).toMatchObject({
      venue_ids: [1],
      format: 'fixed_price',
      accepts_offers: true,
    })
  })

  it('explains every field of a fixed-price store offer, Accepts offers included', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    expect(
      screen.getByRole('checkbox', { name: 'Accepts offers' }).closest('label'),
    ).toHaveAttribute('data-help', 'accepts_offers')
    expect(uncovered(screen.getByRole('dialog'))).toEqual([])
  })

  it('sends no Accepts offers left unticked', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    await user.click(offerButton())
    expect('accepts_offers' in api.createOffers.mock.calls[0][0]).toBe(false)
  })

  it('asks no Accepts offers off the web store, of an auction, or of a lot', async () => {
    const user = userEvent.setup()
    const { unmount } = renderDialog()
    await fillIn(user)
    expect(screen.queryByRole('checkbox', { name: 'Accepts offers' })).toBeNull()
    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')
    expect(screen.queryByRole('checkbox', { name: 'Accepts offers' })).toBeNull()
    unmount()

    renderWithProviders(
      <OfferDialog
        lot={{ id: 3, title: 'Three dollars', cost_basis: '50.00' }}
        onOffered={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    await screen.findByRole('option', { name: 'Web store' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    expect(screen.queryByRole('checkbox', { name: 'Accepts offers' })).toBeNull()
  })

  it('asks no discount off the web store, nor of an auction', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user)
    expect(screen.queryByRole('columnheader', { name: 'Discount price' })).toBeNull()
    expect(screen.queryByLabelText('Sale starts')).toBeNull()

    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    expect(
      screen.getByRole('columnheader', { name: 'Discount price' }),
    ).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')
    expect(screen.queryByRole('columnheader', { name: 'Discount price' })).toBeNull()
  })

  it('refuses sale days with no discount, or a sale that ends before it starts', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    fireEvent.change(screen.getByLabelText('Sale ends'), {
      target: { value: '2026-12-31' },
    })
    await user.click(offerButton())
    expect(
      await screen.findByText(
        'A sale date needs a discount price on at least one row.',
      ),
    ).toBeInTheDocument()

    await user.type(screen.getByLabelText('Discount price for CC-000007'), '150.00')
    fireEvent.change(screen.getByLabelText('Sale starts'), {
      target: { value: '2027-01-02' },
    })
    await user.click(offerButton())
    expect(
      await screen.findByText('The sale cannot start after it ends.'),
    ).toBeInTheDocument()
    expect(api.createOffers).not.toHaveBeenCalled()
  })

  it('sends an edited title, wording and listing number as typed', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user)
    const title = screen.getByLabelText('Title for CC-000007')
    await user.clear(title)
    await user.type(title, 'Morgan Dollar 1881-S MS64')
    await user.type(screen.getByLabelText('Listing number for CC-000007'), '1234567')
    await user.click(offerButton())

    expect(api.createOffers).toHaveBeenCalledWith({
      venue_ids: [2],
      format: 'fixed_price',
      items: [
        {
          item_id: 7,
          price: '189.00',
          title: 'Morgan Dollar 1881-S MS64',
          description: 'Blast white.',
          external_id: '1234567',
        },
        {
          item_id: 9,
          price: '99.00',
          title: '1923 Peace Dollar',
          description: 'Lightly toned.',
          external_id: null,
        },
      ],
    })
  })

  it('starts each title from the suggested title, not the purchase wording', async () => {
    api.getOfferTitles.mockResolvedValue({
      titles: { 7: '1881-S Morgan Dollar PCGS MS64' },
    })
    renderDialog()

    expect(api.getOfferTitles).toHaveBeenCalledWith([7, 9])
    await waitFor(() =>
      expect(screen.getByLabelText('Title for CC-000007')).toHaveValue(
        '1881-S Morgan Dollar PCGS MS64',
      ),
    )
    // No suggestion for this one: it keeps what it had.
    expect(screen.getByLabelText('Title for CC-000009')).toHaveValue(
      '1923 Peace Dollar',
    )
  })

  it('never overwrites a title the operator has already edited', async () => {
    let answer
    api.getOfferTitles.mockReturnValue(
      new Promise((resolve) => {
        answer = resolve
      }),
    )
    const user = userEvent.setup()
    renderDialog()
    const title = screen.getByLabelText('Title for CC-000007')
    await user.clear(title)
    await user.type(title, 'My own wording')

    await act(async () => answer({ titles: { 7: 'Suggested', 9: 'Also suggested' } }))

    expect(title).toHaveValue('My own wording')
    // The untouched row still takes its suggestion.
    expect(screen.getByLabelText('Title for CC-000009')).toHaveValue('Also suggested')
  })

  it('shows each item’s target price beside its cost', async () => {
    renderWithProviders(
      <OfferDialog
        items={[{ ...ITEMS[0], numismatic_value: '245.00' }, ITEMS[1]]}
        onOffered={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    await screen.findByRole('option', { name: 'eBay' })

    expect(screen.getByRole('columnheader', { name: 'Target' })).toBeInTheDocument()
    expect(within(rowFor('CC-000007')).getByText('245.00')).toBeInTheDocument()
    // No target recorded: blank-with-a-mark, not zero.
    const cells = within(rowFor('CC-000009')).getAllByRole('cell')
    const valueColumn = screen
      .getAllByRole('columnheader')
      .findIndex((header) => header.textContent === 'Target')
    expect(cells[valueColumn]).not.toHaveTextContent('0')
  })

  it('says so when the suggested titles cannot be loaded', async () => {
    api.getOfferTitles.mockRejectedValue(new Error('offline'))
    renderDialog()

    expect(
      await screen.findByText(/Suggested titles could not be loaded/),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Title for CC-000007')).toHaveValue(
      '1881-S Morgan Dollar',
    )
  })

  it('offers by auction when that format is chosen', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user)
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')
    await user.click(offerButton())

    expect(api.createOffers).toHaveBeenCalledWith({
      venue_ids: [2],
      format: 'auction',
      items: [
        {
          item_id: 7,
          price: '189.00',
          title: '1881-S Morgan Dollar',
          description: 'Blast white.',
          external_id: null,
        },
        {
          item_id: 9,
          price: '99.00',
          title: '1923 Peace Dollar',
          description: 'Lightly toned.',
          external_id: null,
        },
      ],
    })
  })

  // The price as it was typed, never through a float, and no invented
  // currency code: an inventory row carries no currency of its own.
  it("shows the platform's fees, what is left and the margin", async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { prices: ['189.00'] })

    const row = rowFor('CC-000007')
    expect(within(row).getByText('120.00')).toBeInTheDocument()
    expect(within(row).getByText('30.82')).toBeInTheDocument()
    expect(within(row).getByText('158.18')).toBeInTheDocument()
    expect(within(row).getByText('20.2%')).toBeInTheDocument()
  })

  // "Nobody has recorded this platform's fees" is not "this platform is
  // free", and an item nobody has costed has no margin. Both are blank.
  it('shows no fees for a platform with none recorded, and no margin without a cost', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store', prices: ['189.00', '99.00'] })

    // No recorded value, no fees, no net.
    expect(within(rowFor('CC-000007')).getAllByText('--')).toHaveLength(3)
    // The uncosted item: no cost, no value, no fees, no net, no margin.
    expect(within(rowFor('CC-000009')).getAllByText('--')).toHaveLength(5)
  })

  it('fills each blank price to the margin asked for after the fees', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { prices: [] })

    await user.click(screen.getByRole('button', { name: 'Fill blank prices' }))

    // Cost 120.00, eBay's 16.15% and 0.30, a 20% margin: 188.42 is the
    // lowest price that leaves it, and the row shows the margin it gives.
    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('188.42')
    expect(within(rowFor('CC-000007')).getByText('20%')).toBeInTheDocument()
    // No cost recorded: nothing to work a margin from, so it stays blank.
    expect(screen.getByLabelText('Price for CC-000009')).toHaveValue('')
    expect(screen.getByRole('status')).toHaveTextContent(
      '1 price(s) filled. 1 left blank: no cost to work a margin from.',
    )
  })

  it('fills nothing before a platform is chosen, and says why on the press', async () => {
    const user = userEvent.setup()
    renderDialog()
    await screen.findByRole('option', { name: 'eBay' })
    const fill = screen.getByRole('button', { name: 'Fill blank prices' })
    expect(fill).toBeEnabled()

    await user.click(fill)

    // A margin after fees is no margin at all with no platform's fees.
    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('')
    expect(screen.getByRole('status')).toHaveTextContent(
      'Choose a platform first: the margin is worked out after its fees.',
    )
  })

  it('never replaces a price that was typed', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { prices: ['250.00'] })

    await user.click(screen.getByRole('button', { name: 'Fill blank prices' }))

    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('250.00')
    expect(screen.getByRole('status')).toHaveTextContent('0 price(s) filled.')
  })

  it('works to the margin typed, and says why on the press for one that is not a margin', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store', prices: [] })
    const margin = screen.getByLabelText(/Margin after fees/)
    const fill = screen.getByRole('button', { name: 'Fill blank prices' })
    expect(margin).toHaveValue('20')

    // Live whatever is typed: a grayed-out button says nothing about why.
    await user.clear(margin)
    expect(fill).toBeEnabled()
    await user.click(fill)
    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('')
    expect(screen.getByRole('status')).toHaveTextContent(
      'The margin must be a number from 0 up to 100',
    )
    await user.type(margin, '100')
    expect(fill).toBeEnabled()
    await user.click(fill)
    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('')
    expect(screen.getByRole('status')).toHaveTextContent(
      'The margin must be a number from 0 up to 100',
    )

    await user.clear(margin)
    await user.type(margin, '40')
    await user.click(fill)
    // The store takes nothing: 120.00 is 60% of 200.00.
    expect(screen.getByLabelText('Price for CC-000007')).toHaveValue('200.00')
  })

  // The refusal that matters: the API refuses the whole batch and says why,
  // item by item. A dialog that closed here would take the reasons with it.
  it('lists every refused item with its reason and stays open', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    api.createOffers.mockRejectedValue(
      new ApiError(409, '2 item(s) cannot be offered', {
        detail: '2 item(s) cannot be offered',
        refused: [
          { item_code: 'CC-000007', reason: 'is not received (it is ordered)' },
          {
            item_code: 'CC-000009',
            reason: 'is active on eBay, listing #14: end it first',
          },
        ],
      }),
    )
    renderDialog({ onOffered })
    await fillIn(user)
    await user.click(offerButton())

    expect(await screen.findByText(/is not received \(it is ordered\)/)).toBeVisible()
    expect(screen.getByText(/end it first/)).toBeVisible()
    expect(screen.getByText('2 item(s) cannot be offered')).toBeVisible()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(onOffered).not.toHaveBeenCalled()
  })

  // The race the writer cannot attribute: a 409 whose `refused` is empty. It
  // must still say something, and must not throw looking for a list.
  it('shows a refusal that names no item', async () => {
    const user = userEvent.setup()
    api.createOffers.mockRejectedValue(
      new ApiError(409, 'One of those items was offered somewhere else just now', {
        detail: 'One of those items was offered somewhere else just now',
        refused: [],
      }),
    )
    renderDialog()
    await fillIn(user)
    await user.click(offerButton())

    expect(await screen.findByText(/offered somewhere else just now/)).toBeVisible()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('names the items whose price is not an amount, without calling the API', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { prices: ['189.00'] })
    await user.click(offerButton())

    expect(api.createOffers).not.toHaveBeenCalled()
    expect(screen.getByText(/CC-000009/, { selector: '.error' })).toBeVisible()
  })

  it('will not offer until a platform is chosen', async () => {
    const user = userEvent.setup()
    renderDialog()
    await screen.findByRole('option', { name: 'eBay' })
    await user.type(screen.getByLabelText('Price for CC-000007'), '189.00')
    await user.type(screen.getByLabelText('Price for CC-000009'), '99.00')
    await user.click(offerButton())

    expect(api.createOffers).not.toHaveBeenCalled()
    // Anchored on the whole sentence: the picker's own blank option reads
    // "Choose a platform" too, and a looser match finds that instead.
    expect(screen.getByText('Choose a platform to offer these on.')).toBeVisible()
  })

  // A selection can span pages; only the rows on this one can be priced, and
  // silently dropping the rest is exactly the kind of quiet default that
  // hides a mistake.
  it('says how many selected items are not on this page', async () => {
    renderDialog({ skipped: 3 })
    expect(
      await screen.findByText(/3 other selected item\(s\) are not on this page/),
    ).toBeVisible()
  })

  // Read off the rendered dialog rather than a table of letters: a table can
  // agree with itself while a control is left without its attribute.
  it('gives the dialog unique, unreserved access keys', async () => {
    renderDialog()
    const dialog = await screen.findByRole('dialog')
    const letters = [...dialog.querySelectorAll('[accesskey]')].map((el) =>
      el.getAttribute('accesskey'),
    )
    expect(letters).toHaveLength(3)
    expect(new Set(letters).size).toBe(letters.length)
    // Chrome and Edge keep D, E and F for the address bar and menus.
    expect(letters.filter((l) => 'def'.includes(l))).toEqual([])
  })

  it('offers with Ctrl+S', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user)
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })

    await waitFor(() =>
      expect(api.createOffers).toHaveBeenCalledWith({
        venue_ids: [2],
        format: 'fixed_price',
        items: [
          {
            item_id: 7,
            price: '189.00',
            title: '1881-S Morgan Dollar',
            description: 'Blast white.',
            external_id: null,
          },
          {
            item_id: 9,
            price: '99.00',
            title: '1923 Peace Dollar',
            description: 'Lightly toned.',
            external_id: null,
          },
        ],
      }),
    )
  })

  // In StrictMode, which is how the console really runs (`management/main.jsx`),
  // React runs every effect setup, cleanup, setup on mount. A "still mounted?"
  // guard armed once at useRef(true) is left false by that first cleanup, and
  // an offer the API accepted would never reach the parent: the dialog would
  // sit on "Offering..." with the items already listed on eBay.
  it('applies a successful offer in StrictMode, where effects run twice', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    renderDialog({ onOffered }, { strict: true })
    await fillIn(user)
    await user.click(offerButton())

    await waitFor(() => expect(onOffered).toHaveBeenCalledWith([LISTING]))
  })

  it('does not apply an offer the user canceled before it resolved', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    let resolveOffer
    api.createOffers.mockReturnValue(
      new Promise((resolve) => {
        resolveOffer = resolve
      }),
    )

    function Harness() {
      const [open, setOpen] = useState(true)
      return open ? (
        <OfferDialog
          items={ITEMS}
          skipped={0}
          onOffered={onOffered}
          onClose={() => setOpen(false)}
        />
      ) : null
    }

    render(<Harness />)
    await fillIn(user)
    await user.click(offerButton())
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()

    await act(async () => {
      resolveOffer({ listings: [LISTING] })
    })
    expect(onOffered).not.toHaveBeenCalled()
  })
})

describe('OfferDialog: a lot offered with no title', () => {
  const LOT = { id: 3, title: 'Three dollars', description: '', cost_basis: '50.00' }

  async function openLot(user, venue) {
    renderWithProviders(<OfferDialog lot={LOT} onOffered={vi.fn()} onClose={vi.fn()} />)
    await screen.findByRole('option', {
      name: VENUES.find((v) => v.code === venue).name,
    })
    await user.selectOptions(screen.getByLabelText('Platform'), venue)
    await user.type(screen.getByLabelText('Price for Three dollars'), '75.00')
    await user.clear(screen.getByLabelText('Title for Three dollars'))
  }

  const offerLot = () => screen.getByRole('button', { name: 'Offer the lot for sale' })

  it('sends nothing to the web store, and says a buyer sees only the title', async () => {
    const user = userEvent.setup()
    await openLot(user, 'store')
    await user.click(offerLot())

    expect(
      screen.getByText('Give the lot a title: it is the only name a buyer sees.'),
    ).toBeVisible()
    expect(api.createOffers).not.toHaveBeenCalled()
    // Live, to be pressed again once the title is in.
    expect(offerLot()).toBeEnabled()

    await user.type(screen.getByLabelText('Title for Three dollars'), 'Three Morgans')
    await user.click(offerLot())
    await waitFor(() =>
      expect(api.createOffers).toHaveBeenCalledWith(
        expect.objectContaining({ venue_ids: [1], lot_id: 3, title: 'Three Morgans' }),
      ),
    )
  })

  it('leaves an outside platform to take the lot untitled', async () => {
    const user = userEvent.setup()
    await openLot(user, 'ebay')
    await user.click(offerLot())
    await waitFor(() =>
      expect(api.createOffers).toHaveBeenCalledWith(
        expect.objectContaining({ venue_ids: [2], lot_id: 3, title: '' }),
      ),
    )
  })

  it('sends no auction to the web store, and says why on the press', async () => {
    const user = userEvent.setup()
    await openLot(user, 'store')
    await user.type(screen.getByLabelText('Title for Three dollars'), 'Three Morgans')
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')
    await user.click(offerLot())

    expect(
      screen.getByText(/The web store sells at a fixed price through checkout/),
    ).toBeVisible()
    expect(api.createOffers).not.toHaveBeenCalled()
    // Live, to be pressed again once the format is changed.
    expect(offerLot()).toBeEnabled()

    await user.selectOptions(screen.getByLabelText('Format'), 'fixed_price')
    await user.click(offerLot())
    await waitFor(() =>
      expect(api.createOffers).toHaveBeenCalledWith(
        expect.objectContaining({ venue_ids: [1], format: 'fixed_price', lot_id: 3 }),
      ),
    )
  })

  it('sends no auction of an item to the web store either', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    await user.selectOptions(screen.getByLabelText('Format'), 'auction')
    await user.click(offerButton())

    expect(
      screen.getByText(/The web store sells at a fixed price through checkout/),
    ).toBeVisible()
    expect(api.createOffers).not.toHaveBeenCalled()
  })

  it('asks no title of an item offered in the web store', async () => {
    const user = userEvent.setup()
    renderDialog()
    await fillIn(user, { venue: 'store' })
    await user.clear(screen.getByLabelText('Title for CC-000007'))
    await user.click(offerButton())
    await waitFor(() => expect(api.createOffers).toHaveBeenCalled())
    expect(screen.queryByText(/Give the lot a title/)).toBeNull()
  })
})

// The arithmetic itself, against its own table of cases. Whole cents
// throughout: a float cannot hold them, and these numbers decide what the
// owner thinks a sale is worth.
describe('platform fees', () => {
  const ebay = VENUES[1]
  const store = VENUES[0]
  //: A platform charging a flat fee per listing and nothing else.
  const flat = { commission_rate: null, processing_rate: null, listing_fee: '0.35' }

  it('knows which platforms have a recorded fee', () => {
    expect(hasDefaultFees(ebay)).toBe(true)
    expect(hasDefaultFees(store)).toBe(false)
    expect(hasDefaultFees(null)).toBe(false)
    // A recorded zero is a fact: this platform charges nothing.
    expect(hasDefaultFees({ commission_rate: '0.0000' })).toBe(true)
  })

  it.each([
    ['189.00', ebay, '30.82'],
    ['100.00', ebay, '16.45'],
    ['10.00', flat, '0.35'],
    // No recorded fees is not a fee of zero.
    ['189.00', store, ''],
    ['', ebay, ''],
    [null, ebay, ''],
  ])('fees on %s are %s', (price, venue, expected) => {
    expect(estimatedFees(price, venue)).toBe(expected)
  })

  it.each([
    ['189.00', ebay, '158.18'],
    ['100.00', ebay, '83.55'],
    // Priced below the platform's own fixed fee: the net is negative, and
    // saying so is the point.
    ['0.10', flat, '-0.25'],
    ['189.00', store, ''],
  ])('what is left of %s is %s', (price, venue, expected) => {
    expect(netAfterFees(price, venue)).toBe(expected)
  })

  it.each([
    ['189.00', '120.00', ebay, '20.2'],
    // The same sale with no platform taking a cut.
    ['189.00', '120.00', store, '36.5'],
    ['189.00', '120.00', null, '36.5'],
    // Unknowable, and therefore blank rather than zero.
    ['189.00', null, ebay, ''],
    ['0.00', '10.00', ebay, ''],
  ])('margin on %s costing %s is %s', (price, cost, venue, expected) => {
    expect(netMarginPercent(price, cost, venue)).toBe(expected)
  })

  it.each([
    // No fees: the cost is 80% of the price.
    ['120.00', '20', store, '150.00'],
    // eBay's 16.15% and 0.30: one cent less leaves under 20%.
    ['120.00', '20', ebay, '188.42'],
    // Nothing asked for but the cost back, after a flat fee.
    ['10.00', '0', flat, '10.35'],
    ['120.00', '0', store, '120.00'],
    ['120.00', ' 20 ', store, '150.00'],
    // A fraction of a percent is a margin too.
    ['100.00', '12.5', store, '114.29'],
  ])(
    'the price that leaves %s a margin of %s%% is %s',
    (cost, margin, venue, expected) => {
      expect(priceForMargin(cost, margin, venue)).toBe(expected)
    },
  )

  it('finds the lowest such price, to the cent', () => {
    expect(priceForMargin('120.00', '20', ebay)).toBe('188.42')
    // At 188.42 the fees leave 157.69: 37.69 over cost, a fifth of the price
    // or more. One cent less leaves 157.68: 37.68, a hair under a fifth.
    expect(netAfterFees('188.42', ebay)).toBe('157.69')
    expect(3769 * 100).toBeGreaterThanOrEqual(20 * 18842)
    expect(netAfterFees('188.41', ebay)).toBe('157.68')
    expect(3768 * 100).toBeLessThan(20 * 18841)
  })

  it.each([
    // Nothing to work from: no cost, or a cost of nothing.
    ['', '20', ebay],
    [null, '20', ebay],
    ['0.00', '20', ebay],
    // Not a margin.
    ['120.00', '', ebay],
    ['120.00', null, ebay],
    ['120.00', 'a fifth', ebay],
    ['120.00', '-5', ebay],
    ['120.00', '100', ebay],
    // The platform takes 90%: no price leaves 20% as well.
    ['120.00', '20', { commission_rate: '0.9000' }],
  ])('there is no price for a cost of %s at %s%%', (cost, margin, venue) => {
    expect(priceForMargin(cost, margin, venue)).toBe('')
  })

  it.each([
    ['100.00', '0.85', '117.65'],
    ['85.00', '0.85', '100.00'],
    // Half a cent rounds up: 0.01 / 0.4 is 0.025.
    ['0.01', '0.4', '0.03'],
    ['0.01', '0.8', '0.01'],
    ['1.00', '1', '1.00'],
    // Nothing to work from.
    [null, '0.85', ''],
    ['100.00', '', ''],
    ['100.00', '0', ''],
    ['100.00', 'most', ''],
  ])('suggests %s / %s as %s', (target, divisor, expected) => {
    expect(suggestedPrice(target, divisor)).toBe(expected)
  })

  it('works a margin to the platform that takes most, so every one leaves it', () => {
    const one = priceForMargin('120.00', '20', ebay)
    expect(priceForMarginOnAll('120.00', '20', [store, ebay])).toBe(one)
    expect(priceForMarginOnAll('120.00', '20', [])).toBe('')
    expect(
      priceForMarginOnAll('120.00', '20', [ebay, { commission_rate: '0.9000' }]),
    ).toBe('')
  })
})

// Etsy, connected: ccweb lists there beside the web store.
const ETSY = {
  id: 3,
  code: 'etsy',
  name: 'Etsy',
  is_own_store: false,
  is_active: true,
  connected: true,
  connection_id: 5,
  commission_rate: '0.0650',
  processing_rate: '0.0300',
  processing_fixed: '0.25',
  listing_fee: '0.20',
}

//: The 409 a connected platform that is not ready answers with.
const NOT_READY = 'Choose a shipping profile for Etsy on the Marketplaces page first'

describe('OfferDialog: the store and connected platforms together', () => {
  beforeEach(() => {
    api.listSalesVenues.mockResolvedValue([...VENUES, ETSY])
  })

  const box = (name) => screen.getByRole('checkbox', { name: new RegExp(`^${name}`) })

  async function pricedBoth(user) {
    await screen.findByRole('checkbox', { name: /^Etsy/ })
    await user.click(box('Web store'))
    await user.click(box('Etsy'))
    await user.type(screen.getByLabelText('Price for CC-000007'), '189.00')
    await user.type(screen.getByLabelText('Price for CC-000009'), '99.00')
  }

  it('offers on the store and Etsy at once, by id', async () => {
    const user = userEvent.setup()
    renderDialog()
    await pricedBoth(user)
    await user.click(offerButton())

    expect(api.createOffers).toHaveBeenCalledWith(
      expect.objectContaining({ venue_ids: [1, 3], format: 'fixed_price' }),
    )
    // A listing number is one platform's own: none asked, none sent.
    expect(screen.queryByLabelText('Listing number for CC-000007')).toBeNull()
    expect(api.createOffers.mock.calls[0][0].items[0].external_id).toBeNull()
  })

  it('offers a hand-managed platform alone: ticking it clears the others', async () => {
    const user = userEvent.setup()
    renderDialog()
    await screen.findByRole('checkbox', { name: /^Etsy/ })
    await user.click(box('Web store'))
    await user.click(box('Etsy'))
    await user.click(box('eBay'))

    expect(box('eBay')).toBeChecked()
    expect(box('Web store')).not.toBeChecked()
    expect(box('Etsy')).not.toBeChecked()

    // And ticking the store again clears eBay.
    await user.click(box('Web store'))
    expect(box('eBay')).not.toBeChecked()
    expect(box('Web store')).toBeChecked()
  })

  describe('a title too long for a marketplace', () => {
    const LONG = 'A long title '.repeat(10).trim()
    const title = () => screen.getByLabelText('Title for CC-000007')

    beforeEach(() => {
      api.listSalesVenues.mockResolvedValue([...VENUES, { ...ETSY, title_max: 80 }])
      api.getOfferTitles.mockResolvedValue({
        titles: { 7: LONG },
        short_titles: { 7: '1881-S Morgan Dollar', 9: LONG },
      })
    })

    it('warns at once, and only while that marketplace is chosen', async () => {
      const user = userEvent.setup()
      renderDialog()
      await screen.findByRole('checkbox', { name: /^Etsy/ })
      await waitFor(() => expect(title()).toHaveValue(LONG))
      await user.click(box('Web store'))
      expect(screen.queryByText(/characters/)).toBeNull()

      await user.click(box('Etsy'))
      const row = within(rowFor('CC-000007'))
      expect(
        row.getByText(`Too long: ${LONG.length} characters. Etsy allows 80.`),
      ).toBeInTheDocument()
      expect(title()).toBeInvalid()
      expect(
        within(rowFor('CC-000009')).getByText('17 of 80 characters (Etsy)'),
      ).toBeInTheDocument()
    })

    it('offers the shorter title, and clears once it is used', async () => {
      const user = userEvent.setup()
      renderDialog()
      await screen.findByRole('checkbox', { name: /^Etsy/ })
      await user.click(box('Etsy'))
      await user.click(
        await screen.findByRole('button', { name: 'Use: 1881-S Morgan Dollar' }),
      )
      expect(title()).toHaveValue('1881-S Morgan Dollar')
      expect(title()).toBeValid()
      expect(screen.queryByText(/Too long/)).toBeNull()
    })

    it('offers no replacement that would not fit either', async () => {
      const user = userEvent.setup()
      renderDialog()
      await screen.findByRole('checkbox', { name: /^Etsy/ })
      await user.click(box('Etsy'))
      const nine = screen.getByLabelText('Title for CC-000009')
      await user.clear(nine)
      await user.type(nine, LONG)
      const row = within(rowFor('CC-000009'))
      expect(row.getByText(/Too long/)).toBeInTheDocument()
      expect(row.queryByRole('button', { name: /^Use:/ })).toBeNull()
    })

    it('sends nothing until it fits, naming the item', async () => {
      const user = userEvent.setup()
      renderDialog()
      await waitFor(() => expect(title()).toHaveValue(LONG))
      await pricedBoth(user)
      await user.click(offerButton())
      expect(
        screen.getByText('Shorten the title: Etsy allows 80 characters: CC-000007'),
      ).toBeInTheDocument()
      expect(api.createOffers).not.toHaveBeenCalled()
    })
  })

  it('suggests the target / the divisor as the price', async () => {
    api.getOfferTitles.mockResolvedValue({ titles: {}, market_price_divisor: '0.85' })
    renderWithProviders(
      <OfferDialog
        items={[{ ...ITEMS[0], numismatic_value: '100.00' }, ITEMS[1]]}
        onOffered={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    expect(
      await within(rowFor('CC-000007')).findByText('Suggested 117.65 (100.00 / 0.85)'),
    ).toBeInTheDocument()
    // No target, no suggestion.
    expect(within(rowFor('CC-000009')).queryByText(/Suggested/)).toBeNull()
  })

  it('shows an item already for sale at its set’s price, read-only', async () => {
    const user = userEvent.setup()
    api.getOfferTitles.mockResolvedValue({
      titles: {},
      market_price_divisor: '0.85',
      set_prices: { 7: { price: '117.65', venue_names: ['Web store'] } },
    })
    renderWithProviders(
      <OfferDialog
        items={[{ ...ITEMS[0], numismatic_value: '100.00' }, ITEMS[1]]}
        onOffered={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    const row = within(rowFor('CC-000007'))
    expect(
      await row.findByText(
        'Already for sale at 117.65 on Web store; the new platform uses the same price. Change the price on the Listings page.',
      ),
    ).toBeInTheDocument()
    // No box to type a different price into, and no suggestion either.
    expect(screen.queryByLabelText('Price for CC-000007')).toBeNull()
    expect(row.queryByText(/Suggested/)).toBeNull()
    // The other item, in no set, is priced as before.
    expect(screen.getByLabelText('Price for CC-000009')).toBeInTheDocument()

    await screen.findByRole('checkbox', { name: /^Etsy/ })
    await user.click(box('Etsy'))
    await user.type(screen.getByLabelText('Price for CC-000009'), '99.00')
    await user.click(offerButton())

    const sent = api.createOffers.mock.calls[0][0]
    expect(sent.venue_ids).toEqual([3])
    expect(sent.items.map((line) => line.price)).toEqual(['117.65', '99.00'])
    // What is kept is worked out on the set's price.
    expect(row.getByText(netAfterFees('117.65', ETSY))).toBeInTheDocument()
  })

  it('fills no price for an item already for sale', async () => {
    const user = userEvent.setup()
    api.getOfferTitles.mockResolvedValue({
      titles: {},
      market_price_divisor: '0.85',
      set_prices: { 7: { price: '117.65', venue_names: ['Web store', 'Etsy'] } },
    })
    renderDialog()
    await screen.findByText(/Already for sale at 117.65 on Web store, Etsy/)
    await screen.findByRole('checkbox', { name: /^Etsy/ })
    await user.click(box('Etsy'))
    await user.click(screen.getByRole('button', { name: 'Fill blank prices' }))
    // CC-000007 has a cost but is in a set: skipped, not filled. CC-000009
    // has no cost to work from.
    expect(
      screen.getByText(
        '0 price(s) filled. 1 left blank: no cost to work a margin from.',
      ),
    ).toBeInTheDocument()
  })

  it('shows what is kept on each chosen platform', async () => {
    const user = userEvent.setup()
    renderDialog()
    await pricedBoth(user)

    const row = within(rowFor('CC-000007'))
    expect(row.getByText(`Etsy: ${netAfterFees('189.00', ETSY)}`)).toBeInTheDocument()
    // The store has no recorded fees: blank-with-a-mark, named.
    expect(row.getAllByText('Web store: --').length).toBeGreaterThan(0)
  })

  it('names a listing its marketplace did not take before it closes', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    const onEtsy = { ...LISTING, id: 15, venue: 'etsy', venue_name: 'Etsy' }
    api.createOffers.mockResolvedValue({
      listings: [LISTING, onEtsy],
      sync: [{ listing_id: 15, ok: false, error: 'Etsy answered 503' }],
    })
    renderDialog({ onOffered })
    await pricedBoth(user)
    await user.click(offerButton())

    expect(
      await screen.findByText('Listing #15 on Etsy: Etsy answered 503'),
    ).toBeInTheDocument()
    expect(onOffered).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Done' }))
    expect(onOffered).toHaveBeenCalledWith([LISTING, onEtsy])
  })

  it('shows a connected platform’s refusal in the dialog', async () => {
    const user = userEvent.setup()
    api.createOffers.mockRejectedValue(
      new ApiError(409, NOT_READY, { detail: NOT_READY, refused: [] }),
    )
    renderDialog()
    await pricedBoth(user)
    await user.click(offerButton())

    expect(await screen.findByText(NOT_READY)).toBeInTheDocument()
  })

  it('explains the platform boxes', async () => {
    renderDialog()
    await screen.findByRole('checkbox', { name: /^Etsy/ })
    expect(box('Etsy').closest('[data-help]')).toHaveAttribute(
      'data-help',
      'offer_platforms',
    )
    expect(uncovered(screen.getByRole('dialog'))).toEqual([])
  })

  it('offers a lot on several platforms at once, from its own price', async () => {
    const user = userEvent.setup()
    api.createOffers.mockResolvedValue({ listings: [{ id: 1 }, { id: 2 }], sync: [] })
    renderWithProviders(
      <OfferDialog
        lot={{
          id: 3,
          title: 'Three Morgans',
          description: '',
          cost_basis: '600.00',
          asking_price: '900.00',
        }}
        onOffered={vi.fn()}
        onClose={vi.fn()}
      />,
    )
    await user.click(await screen.findByRole('checkbox', { name: /^Etsy/ }))
    await user.click(screen.getByRole('checkbox', { name: /^Web store/i }))
    await user.click(screen.getByRole('button', { name: 'Offer the lot for sale' }))
    const [body] = api.createOffers.mock.calls[0]
    expect(body.venue_ids).toHaveLength(2)
    expect(body).toMatchObject({ lot_id: 3, price: '900.00', external_id: null })
  })
})
