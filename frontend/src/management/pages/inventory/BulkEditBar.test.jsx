// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: {
    bulkEditInventory: vi.fn(),
    addToLabelBatch: vi.fn(),
    markLabelsApplied: vi.fn(),
    // The location picker's own call.
    listStorageLocations: vi.fn(),
    // OfferDialog's own calls, reachable once "Offer for sale..." is pressed.
    listSalesVenues: vi.fn(),
    getOfferTitles: vi.fn(),
    createOffers: vi.fn(),
    // And the lot calls, reachable once "Group into lot..." is pressed.
    listLots: vi.fn(),
    createLot: vi.fn(),
    updateLot: vi.fn(),
  },
}))

import { api } from '../../api'
import BulkEditBar from './BulkEditBar'
import { emptyReference, renderWithProviders } from '../../../test/helpers'

// What the inventory page has on screen: the current page of results. Only
// these rows can be priced, because only these have been loaded.
const ROWS = [
  {
    id: 1,
    item_code: 'CC-000001',
    source_title: '1935 Silver Certificate $1',
    description: 'Blue seal.',
    total_cost: '12.00',
  },
  {
    id: 2,
    item_code: 'CC-000002',
    source_title: '1957 Silver Certificate $1',
    description: 'Blue seal.',
    total_cost: '9.00',
  },
]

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
]

/** The server's refusal of a change to items for sale: `for_sale` names them. */
const forSaleRefusal = (message) =>
  Object.assign(new Error(message), {
    status: 409,
    body: { detail: message, for_sale: ['CC-000001'] },
  })

beforeEach(() => {
  vi.resetAllMocks()
  api.getOfferTitles.mockResolvedValue({ titles: {} })
  api.listSalesVenues.mockResolvedValue(VENUES)
  api.listLots.mockResolvedValue({ lots: [] })
  api.listStorageLocations.mockResolvedValue([
    { id: 7, label: 'First National, box 101' },
    { id: 9, label: 'Home safe' },
  ])
})

describe('BulkEditBar', () => {
  it('adds the selection to the label batch and says how many', async () => {
    const user = userEvent.setup()
    api.addToLabelBatch.mockResolvedValue([{}, {}])
    render(<BulkEditBar view="coins" ids={[1, 2]} onClear={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Add to label batch' }))
    expect(api.addToLabelBatch).toHaveBeenCalledWith([1, 2])
    expect(await screen.findByText('2 added')).toBeVisible()
  })

  it('names the items the label batch refused', async () => {
    const user = userEvent.setup()
    api.addToLabelBatch.mockRejectedValue(
      new Error('Not labelable: CC-000002. Nothing was added.'),
    )
    render(<BulkEditBar view="coins" ids={[1, 2]} onClear={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Add to label batch' }))
    expect(await screen.findByText(/Not labelable: CC-000002/)).toBeVisible()
    expect(screen.queryByText('2 added')).toBeNull()
  })

  it('marks the selected labels applied and names those not waiting', async () => {
    const user = userEvent.setup()
    const onApplied = vi.fn()
    api.markLabelsApplied.mockResolvedValue({ done: 1, not_waiting: ['CC-000002'] })
    render(
      <BulkEditBar view="coins" ids={[1, 2]} onApplied={onApplied} onClear={vi.fn()} />,
    )
    await user.click(screen.getByRole('button', { name: 'Mark label applied' }))
    expect(api.markLabelsApplied).toHaveBeenCalledWith([1, 2])
    expect(
      await screen.findByText('1 marked applied; no label was waiting for CC-000002'),
    ).toBeVisible()
    expect(onApplied).toHaveBeenCalled()
  })

  it('offers a note selection no Year, and starts it on another field', () => {
    render(
      <BulkEditBar view="currency" ids={[1]} onApplied={vi.fn()} onClear={vi.fn()} />,
    )
    const options = [...screen.getByRole('combobox').options].map((o) => o.value)
    expect(options).not.toContain('year_start')
    expect(screen.getByRole('combobox')).toHaveValue(options[0])
  })

  it('offers to change items for sale only once the server names them', async () => {
    const user = userEvent.setup()
    const onApplied = vi.fn()
    api.bulkEditInventory
      .mockRejectedValueOnce(
        forSaleRefusal(
          'For sale -- CC-000001: listing #3 at 189.00. A change shows ...',
        ),
      )
      .mockResolvedValueOnce({ updated: 2 })
    // The coin view: Year is a coin's field (a note's year is its series year).
    render(
      <BulkEditBar view="coins" ids={[1, 2]} onApplied={onApplied} onClear={vi.fn()} />,
    )

    expect(screen.queryByRole('checkbox')).toBeNull()
    await user.type(screen.getByPlaceholderText('New value'), '1964')
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], { year_start: 1964 })
    expect(await screen.findByText(/CC-000001/)).toBeVisible()

    await user.click(
      screen.getByRole('checkbox', { name: 'Change the items for sale too' }),
    )
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], {
      year_start: 1964,
      acknowledge_for_sale: true,
    })
    expect(onApplied).toHaveBeenCalled()
    expect(screen.queryByRole('checkbox')).toBeNull()
  })

  it('shows its own heading but not the explanation the server message already gives', async () => {
    // The server's refusal already reads "A change shows to buyers at once" --
    // ForSaleNotice must not repeat that sentence when it has no `uses` of its
    // own to explain, or the operator sees it stacked twice.
    const user = userEvent.setup()
    api.bulkEditInventory.mockRejectedValueOnce(
      forSaleRefusal('For sale -- CC-000001: listing #3 at 189.00. A change shows ...'),
    )
    render(<BulkEditBar ids={[1, 2]} onApplied={vi.fn()} onClear={vi.fn()} />)
    await user.type(screen.getByPlaceholderText('New value'), '1964')
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))
    await screen.findByText(/CC-000001/)

    const notice = screen.getByRole('alert')
    expect(notice).toHaveTextContent('Some of the selected items are for sale.')
    expect(notice).not.toHaveTextContent(
      'A change shows to buyers at once; each sale keeps the item as it was sold.',
    )
  })

  // The refusal is known by the `for_sale` its body carries: the wording of
  // a message is for people, and may change.
  it.each([
    [
      'offers the box for a refusal naming items for sale, whatever its words',
      forSaleRefusal('CC-000001 is offered: listing #3 at 189.00.'),
      true,
    ],
    [
      'offers no box for another 409 whose words begin the same way',
      Object.assign(new Error('For sale prices are being recalculated; try again.'), {
        status: 409,
        body: { detail: 'For sale prices are being recalculated; try again.' },
      }),
      false,
    ],
  ])('%s', async (_what, refusal, offered) => {
    const user = userEvent.setup()
    api.bulkEditInventory.mockRejectedValueOnce(refusal)
    render(
      <BulkEditBar view="coins" ids={[1, 2]} onApplied={vi.fn()} onClear={vi.fn()} />,
    )
    await user.type(screen.getByPlaceholderText('New value'), '1964')
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))

    expect(await screen.findByText(refusal.message)).toBeVisible()
    const box = screen.queryByRole('checkbox', {
      name: 'Change the items for sale too',
    })
    expect(box !== null).toBe(offered)
  })

  // Paper has no metal, and the API has no metal on the currency view.
  it('offers Metal on the coin view', () => {
    render(<BulkEditBar view="coins" ids={[1]} onApplied={vi.fn()} onClear={vi.fn()} />)
    const fields = Array.from(
      screen.getByRole('combobox').querySelectorAll('option'),
    ).map((o) => o.textContent)
    expect(fields).toContain('Metal')
  })

  it('does not offer Metal on the currency view', () => {
    render(
      <BulkEditBar view="currency" ids={[1]} onApplied={vi.fn()} onClear={vi.fn()} />,
    )
    const fields = Array.from(
      screen.getByRole('combobox').querySelectorAll('option'),
    ).map((o) => o.textContent)
    expect(fields).not.toContain('Metal')
    expect(fields).toContain('Grade')
  })

  it('offers the selection for sale, and says which ids were offered', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    api.createOffers.mockResolvedValue({ listings: [{ id: 21 }, { id: 22 }] })
    render(
      <BulkEditBar
        ids={[1, 2]}
        rows={ROWS}
        onApplied={vi.fn()}
        onOffered={onOffered}
        onClear={vi.fn()}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Offer for sale...' }))

    await screen.findByRole('option', { name: 'Web store' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    await user.type(screen.getByLabelText('Price for CC-000001'), '24.00')
    await user.type(screen.getByLabelText('Price for CC-000002'), '18.00')
    await user.click(screen.getByRole('button', { name: 'Offer 2 for sale' }))

    expect(api.createOffers).toHaveBeenCalledWith({
      venue_ids: [1],
      format: 'fixed_price',
      items: [
        {
          item_id: 1,
          price: '24.00',
          title: '1935 Silver Certificate $1',
          description: 'Blue seal.',
          external_id: null,
        },
        {
          item_id: 2,
          price: '18.00',
          title: '1957 Silver Certificate $1',
          description: 'Blue seal.',
          external_id: null,
        },
      ],
    })
    // Exactly the ids that were offered, so the parent can take those out of
    // the selection and leave the rest of it alone.
    await waitFor(() => expect(onOffered).toHaveBeenCalledWith([1, 2]))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  // The other half of naming the off-page rows: they were not offered, so
  // they are still the operator's to deal with and must stay selected. The
  // bulk edit's own callback would have dropped the whole selection.
  it('leaves the ids it could not offer out of what it reports as offered', async () => {
    const user = userEvent.setup()
    const onOffered = vi.fn()
    const onApplied = vi.fn()
    api.createOffers.mockResolvedValue({ listings: [{ id: 21 }, { id: 22 }] })
    render(
      <BulkEditBar
        ids={[1, 2, 5, 6]}
        rows={ROWS}
        onApplied={onApplied}
        onOffered={onOffered}
        onClear={vi.fn()}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Offer for sale...' }))
    await screen.findByRole('option', { name: 'Web store' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    await user.type(screen.getByLabelText('Price for CC-000001'), '24.00')
    await user.type(screen.getByLabelText('Price for CC-000002'), '18.00')
    await user.click(screen.getByRole('button', { name: 'Offer 2 for sale' }))

    await waitFor(() => expect(onOffered).toHaveBeenCalledWith([1, 2]))
    expect(onApplied).not.toHaveBeenCalled()
  })

  // A selection survives paging, and a row from another page has no price,
  // no title and no cost on screen. Dropping it quietly is how a batch
  // silently offers fewer items than the count on the button.
  it('says how many of the selection are not on this page', async () => {
    const user = userEvent.setup()
    render(
      <BulkEditBar
        ids={[1, 2, 5, 6]}
        rows={ROWS}
        onApplied={vi.fn()}
        onClear={vi.fn()}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Offer for sale...' }))
    expect(
      await screen.findByText(/2 other selected item\(s\) are not on this page/),
    ).toBeVisible()
  })

  it('says why it cannot offer a selection with nothing on this page', async () => {
    const user = userEvent.setup()
    render(<BulkEditBar ids={[5]} rows={ROWS} onApplied={vi.fn()} onClear={vi.fn()} />)
    const offer = screen.getByRole('button', { name: 'Offer for sale...' })
    expect(offer).toBeEnabled()
    await user.click(offer)
    expect(screen.getByText(/None of the selected items is on this page/)).toBeVisible()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('flags the selection for grading, and clears the flag as Not for grading', async () => {
    const user = userEvent.setup()
    api.bulkEditInventory.mockResolvedValue({ updated: 2 })
    render(
      <BulkEditBar
        view="currency"
        ids={[1, 2]}
        onApplied={vi.fn()}
        onClear={vi.fn()}
      />,
    )
    await user.selectOptions(screen.getByLabelText('Field to change'), 'grading_flag')
    const apply = screen.getByRole('button', { name: 'Apply to 2' })

    await user.click(apply)
    expect(screen.getByText('Choose the new value first.')).toBeVisible()
    expect(api.bulkEditInventory).not.toHaveBeenCalled()

    await user.selectOptions(screen.getByLabelText('New value'), 'send')
    await user.click(apply)
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], {
      grading_flag: 'send',
    })

    await user.selectOptions(screen.getByLabelText('New value'), 'none')
    await user.click(apply)
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], {
      grading_flag: null,
    })
  })

  it('says a value is wanted when Apply is pressed with none, and sends nothing', async () => {
    const user = userEvent.setup()
    render(
      <BulkEditBar view="coins" ids={[1, 2]} onApplied={vi.fn()} onClear={vi.fn()} />,
    )
    const apply = screen.getByRole('button', { name: 'Apply to 2' })
    expect(apply).toBeEnabled()
    await user.click(apply)
    expect(screen.getByText('Type the new value first.')).toBeVisible()
    expect(api.bulkEditInventory).not.toHaveBeenCalled()
  })

  // Two calls, not one: `api.createLot({add_item_ids: [1, 2]})` is a body the
  // API refuses. `SalesLotIn` is `extra="forbid"` over `title` and
  // `description` alone -- a lot "begins `assembling` and empty; members are a
  // PATCH" -- so a single-call assertion would pin a request that is a 422
  // every time it is really sent. `management/api.test.js` pins each body.
  it('groups the selection into a lot', async () => {
    const user = userEvent.setup()
    api.createLot.mockResolvedValue({
      id: 5,
      title: 'Two silver certificates',
      version: 1,
      members: [],
    })
    api.updateLot.mockResolvedValue({
      id: 5,
      title: 'Two silver certificates',
      version: 2,
      members: [],
    })
    renderWithProviders(<BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.type(await screen.findByLabelText('Title'), 'Two silver certificates')
    await user.click(await screen.findByRole('button', { name: /^create lot$/i }))

    expect(api.createLot).toHaveBeenCalledWith({
      title: 'Two silver certificates',
      description: '',
    })
    expect(api.updateLot).toHaveBeenCalledWith(
      5,
      expect.objectContaining({ add_item_ids: [1, 2] }),
    )
  })

  it('adds the selection to a lot that is already assembling', async () => {
    // The other half of the dialog, and the one the Lots page relies on for
    // its own "add": a coin joins an existing lot with one PATCH and no new
    // lot at all. Without this case, a dialog that quietly started a second
    // lot named after the first would still pass everything above.
    const user = userEvent.setup()
    api.listLots.mockResolvedValue({
      lots: [{ id: 3, title: 'Three Morgans', version: 7, members: [] }],
    })
    api.updateLot.mockResolvedValue({
      id: 3,
      title: 'Three Morgans',
      version: 8,
      members: [],
    })
    renderWithProviders(<BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.selectOptions(await screen.findByLabelText('Lot'), '3')
    await user.click(await screen.findByRole('button', { name: /^add to lot$/i }))

    expect(api.createLot).not.toHaveBeenCalled()
    expect(api.updateLot).toHaveBeenCalledWith(3, {
      add_item_ids: [1, 2],
      version: 7,
    })
  })

  it('retries an add refused as changed elsewhere with the lot as it is now', async () => {
    const user = userEvent.setup()
    api.listLots
      .mockResolvedValueOnce({
        lots: [{ id: 3, title: 'Three Morgans', version: 7, members: [] }],
      })
      .mockResolvedValue({
        // Someone else added a coin meanwhile.
        lots: [{ id: 3, title: 'Three Morgans', version: 9, members: [{ id: 9 }] }],
      })
    api.updateLot
      .mockRejectedValueOnce(
        Object.assign(new Error('The lot was changed elsewhere'), { status: 409 }),
      )
      .mockResolvedValue({ id: 3, title: 'Three Morgans', version: 10, members: [] })
    renderWithProviders(<BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" />)
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.selectOptions(await screen.findByLabelText('Lot'), '3')
    await user.click(await screen.findByRole('button', { name: /^add to lot$/i }))
    await screen.findByText('The lot was changed elsewhere')
    await screen.findByRole('option', { name: 'Three Morgans (1 so far)' })

    await user.click(screen.getByRole('button', { name: /^add to lot$/i }))
    await waitFor(() =>
      expect(api.updateLot).toHaveBeenLastCalledWith(3, {
        add_item_ids: [1, 2],
        version: 9,
      }),
    )
  })

  it('groups a selection that reaches past this page of results', async () => {
    // Grouping needs only ids, so the off-page half of a selection goes in
    // too. Offering cannot do that -- it needs a price and a cost basis per
    // item -- and copying its `chosen` rows here would have built a lot of
    // two out of a selection of four without saying so.
    const user = userEvent.setup()
    api.createLot.mockResolvedValue({ id: 5, title: 'Four', version: 1, members: [] })
    api.updateLot.mockResolvedValue({ id: 5, title: 'Four', version: 2, members: [] })
    renderWithProviders(<BulkEditBar ids={[1, 2, 5, 6]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.type(await screen.findByLabelText('Title'), 'Four')
    await user.click(await screen.findByRole('button', { name: /^create lot$/i }))

    expect(api.updateLot).toHaveBeenCalledWith(
      5,
      expect.objectContaining({ add_item_ids: [1, 2, 5, 6] }),
    )
  })

  it('accounts for the selected rows it cannot name', async () => {
    // The heading counts the whole selection; the line under it can only
    // name the rows this page has loaded. "Group 4 item(s) into a lot" over
    // two codes reads as two, and the two it does not name are the ones the
    // operator cannot check.
    const user = userEvent.setup()
    renderWithProviders(<BulkEditBar ids={[1, 2, 5, 6]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    const dialog = await screen.findByRole('dialog', {
      name: 'Group 4 item(s) into a lot',
    })

    expect(
      within(dialog).getByText(
        /CC-000001, CC-000002 and 2 more not on this page, which are grouped too\./,
      ),
    ).toBeVisible()
  })

  it('says "which is" when exactly one selected row is off this page', async () => {
    // One off-page id must not read "and 1 more ... which are grouped too".
    const user = userEvent.setup()
    renderWithProviders(<BulkEditBar ids={[1, 2, 5]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    const dialog = await screen.findByRole('dialog')

    expect(
      within(dialog).getByText(
        /CC-000001, CC-000002 and 1 more not on this page, which is grouped too\./,
      ),
    ).toBeVisible()
  })

  it('names every selected row when they are all on this page', async () => {
    // The other side of it: no dangling "and 0 more".
    const user = userEvent.setup()
    renderWithProviders(<BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    const dialog = await screen.findByRole('dialog')

    expect(within(dialog).getByText('CC-000001, CC-000002')).toBeVisible()
    expect(within(dialog).queryByText(/not on this page/)).toBeNull()
  })

  it('says the lot was started when only its coins were refused', async () => {
    // The PATCH is all or nothing, so a refusal leaves a lot that exists and
    // is empty. Reporting the bare refusal would send the operator looking
    // for a lot they had been told nothing about.
    const user = userEvent.setup()
    api.createLot.mockResolvedValue({ id: 5, title: 'Two', version: 1, members: [] })
    api.updateLot.mockRejectedValue(new Error('CC-000002 is already in a lot'))
    renderWithProviders(<BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" />, {
      strict: true,
    })
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.type(await screen.findByLabelText('Title'), 'Two')
    await user.click(await screen.findByRole('button', { name: /^create lot$/i }))

    expect(
      await screen.findByText(
        'Two was started but is empty: CC-000002 is already in a lot',
      ),
    ).toBeVisible()
  })

  it('fills the lot it started when asked again, and starts no second one', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    api.createLot.mockResolvedValue({ id: 5, title: 'Two', version: 1, members: [] })
    api.updateLot
      .mockRejectedValueOnce(new Error('CC-000002 is already in a lot'))
      .mockResolvedValueOnce({ id: 5, title: 'Two', version: 2 })
    renderWithProviders(
      <BulkEditBar ids={[1, 2]} rows={ROWS} view="coins" onClear={onClose} />,
    )
    await user.click(screen.getByRole('button', { name: /group into lot/i }))
    await user.type(await screen.findByLabelText('Title'), 'Two')
    await user.click(await screen.findByRole('button', { name: /^create lot$/i }))
    await screen.findByText(/Two was started but is empty/)

    await user.click(screen.getByRole('button', { name: /^create lot$/i }))

    expect(await screen.findByText('2 item(s) are in Two.')).toBeVisible()
    expect(api.createLot).toHaveBeenCalledTimes(1)
    expect(api.updateLot).toHaveBeenCalledTimes(2)
    expect(api.updateLot).toHaveBeenLastCalledWith(5, {
      add_item_ids: [1, 2],
      version: 1,
    })
  })

  it('asks again about items for sale once the selection is another one', async () => {
    const user = userEvent.setup()
    api.bulkEditInventory
      .mockRejectedValueOnce(
        forSaleRefusal('For sale -- CC-000001: listing #3 at 189.00.'),
      )
      .mockResolvedValueOnce({ updated: 3 })
    const bar = (ids) => (
      <BulkEditBar view="coins" ids={ids} onApplied={vi.fn()} onClear={vi.fn()} />
    )
    const { rerender } = render(bar([1, 2]))
    await user.type(screen.getByPlaceholderText('New value'), '1964')
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))
    await user.click(
      await screen.findByRole('checkbox', { name: 'Change the items for sale too' }),
    )

    // A third item joins: the tick was given for the two the server named.
    rerender(bar([1, 2, 3]))
    expect(screen.queryByRole('checkbox')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Apply to 3' }))
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2, 3], {
      year_start: 1964,
    })
  })

  it('moves the selection to a storage location picked from the list', async () => {
    const user = userEvent.setup()
    const onApplied = vi.fn()
    api.bulkEditInventory.mockResolvedValueOnce({ updated: 2 })
    render(
      <BulkEditBar
        view="currency"
        ids={[1, 2]}
        onApplied={onApplied}
        onClear={vi.fn()}
      />,
    )

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Field to change' }),
      'Storage location',
    )
    // A picker of the places there are, not a box to type an id into.
    expect(screen.queryByPlaceholderText('New value')).toBeNull()
    const apply = screen.getByRole('button', { name: 'Apply to 2' })
    await user.click(apply)
    expect(screen.getByText('Choose the location first.')).toBeVisible()
    expect(api.bulkEditInventory).not.toHaveBeenCalled()

    await user.selectOptions(
      await screen
        .findByRole('option', { name: 'Home safe' })
        .then((o) => o.closest('select')),
      'Home safe',
    )
    await user.click(apply)

    // The location's id, as a number: the schema takes no "9".
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], {
      storage_location_id: 9,
    })
    await waitFor(() => expect(onApplied).toHaveBeenCalled())
  })

  it('forgets a value typed for one field when another is chosen', async () => {
    const user = userEvent.setup()
    render(<BulkEditBar view="coins" ids={[1]} onApplied={vi.fn()} onClear={vi.fn()} />)

    await user.type(screen.getByPlaceholderText('New value'), '1964')
    const field = screen.getByRole('combobox', { name: 'Field to change' })
    await user.selectOptions(field, 'Storage location')
    // 1964 is a year, not location number 1964: nothing is chosen yet.
    await user.click(screen.getByRole('button', { name: 'Apply to 1' }))
    expect(screen.getByText('Choose the location first.')).toBeVisible()

    await user.selectOptions(field, 'Grade')
    expect(screen.getByPlaceholderText('New value')).toHaveValue('')
    expect(api.bulkEditInventory).not.toHaveBeenCalled()
  })

  it('does not offer it for another refusal', async () => {
    const user = userEvent.setup()
    api.bulkEditInventory.mockRejectedValueOnce(new Error('Unknown grade: zz'))
    render(<BulkEditBar ids={[1]} onApplied={vi.fn()} onClear={vi.fn()} />)
    await user.type(screen.getByPlaceholderText('New value'), '1964')
    await user.click(screen.getByRole('button', { name: 'Apply to 1' }))
    expect(await screen.findByText('Unknown grade: zz')).toBeVisible()
    expect(screen.queryByRole('checkbox')).toBeNull()
  })
})

describe("BulkEditBar: a denomination picked for the selection's country", () => {
  const entryOf = (code, label, extra = {}) => ({
    code,
    label,
    source: 'seeded',
    extra,
  })
  const world = () =>
    emptyReference({
      tables: {
        country_currency: [
          entryOf('us_usd', 'United States: US Dollar', {
            country: 'US',
            currency: 'USD',
          }),
          entryOf('lebanon_lbp', 'Lebanon: Lebanese Pound', {
            country: 'lebanon',
            currency: 'LBP',
          }),
        ],
        currency: [entryOf('USD', 'US Dollar'), entryOf('LBP', 'Lebanese Pound')],
        denomination: [
          entryOf('usd_note_1', '$1 Bill', { kind: 'note', currency: 'USD' }),
          entryOf('usd_coin_1_00', 'Dollar', { kind: 'coin', currency: 'USD' }),
          entryOf('lbp_note_25', '25 Livres', { kind: 'note', currency: 'LBP' }),
        ],
      },
    })
  const offered = () =>
    [...screen.getByLabelText('denomination').options]
      .map((option) => option.textContent)
      .filter((text) => text !== '--')

  async function pickDenomination(rows, ids = rows.map((row) => row.id)) {
    const user = userEvent.setup()
    renderWithProviders(
      <BulkEditBar view="currency" ids={ids} rows={rows} onClear={vi.fn()} />,
      { reference: world() },
    )
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Field to change' }),
      'denomination',
    )
    return user
  }

  it('offers the notes of the country every selected item shares, and sends the code', async () => {
    api.bulkEditInventory.mockResolvedValueOnce({ updated: 2 })
    const user = await pickDenomination([
      { id: 1, country: 'lebanon' },
      { id: 2, country: 'lebanon' },
    ])
    expect(offered()).toEqual(['25 Livres (Lebanese Pound)'])
    await user.selectOptions(screen.getByLabelText('denomination'), 'lbp_note_25')
    await user.click(screen.getByRole('button', { name: 'Apply to 2' }))
    expect(api.bulkEditInventory).toHaveBeenLastCalledWith([1, 2], {
      denomination: 'lbp_note_25',
    })
  })

  it("offers every country's notes for a mixed selection", async () => {
    await pickDenomination([
      { id: 1, country: 'lebanon' },
      { id: 2, country: null },
    ])
    expect(offered()).toEqual(['$1 Bill', '25 Livres (Lebanese Pound)'])
  })

  it("offers every country's notes when the selection reaches past this page", async () => {
    await pickDenomination([{ id: 1, country: 'lebanon' }], [1, 7])
    expect(offered()).toEqual(['$1 Bill', '25 Livres (Lebanese Pound)'])
  })
})
