// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({
  api: {
    getInventoryItem: vi.fn(),
    getItemSales: vi.fn(),
    getItemHistory: vi.fn(),
    updateInventoryItem: vi.fn(),
    // Asked a moment after every change; see ItemEditForm.entry.test.jsx
    // for what the form does with the answer.
    previewItem: vi.fn(),
    getItemErrors: vi.fn(),
    setItemErrors: vi.fn(),
    // OffersPanel's own calls: it reads the item's offers on mount, and its
    // Offer button opens the dialog that starts one.
    listListings: vi.fn(),
    endListing: vi.fn(),
    listSalesVenues: vi.fn(),
    getOfferTitles: vi.fn(),
    createOffers: vi.fn(),
    // PhotosPanel's own calls: it reads the item's photographs on mount.
    listItemImages: vi.fn(),
    uploadImage: vi.fn(),
    addImageFromUrl: vi.fn(),
    // FriedbergPanel's, through Save.
    attachFriedberg: vi.fn(),
    clearFriedberg: vi.fn(),
    getSignatureChoices: vi.fn(),
    searchFriedberg: vi.fn(),
    createFriedbergNumber: vi.fn(),
    updateImageLink: vi.fn(),
    detachImage: vi.fn(),
    moveImageLink: vi.fn(),
    searchInventory: vi.fn(),
    splitItem: vi.fn(),
    takeOut: vi.fn(),
    previewUndoSplit: vi.fn(),
    undoSplit: vi.fn(),
    addToLabelBatch: vi.fn(),
    // The storage location picker's list.
    listStorageLocations: vi.fn(),
    // CertPopulation's and CertPriceGuide's, and Save's for a certificate
    // typed new.
    setCertPopulation: vi.fn(),
    setCertPriceGuide: vi.fn(),
  },
}))

// ReferenceSelect's "add a value" posts through shared/api.js, not management/api.js
// -- shared/reference.jsx stays outside management/ -- so it needs its own mock.
vi.mock('../../../shared/api', () => ({
  api: { addReferenceValue: vi.fn() },
}))

import { api } from '../../api'
import { api as sharedApi } from '../../../shared/api'
import { date } from '../../../shared/format'
import { emptyReference, renderWithProviders } from '../../../test/helpers'
import ItemEditForm from './ItemEditForm'

const item = {
  id: 12,
  item_code: 'C-012',
  description: 'Mercury Dime',
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getOfferTitles.mockResolvedValue({ titles: {} })
  api.listStorageLocations.mockResolvedValue([])
  api.getItemSales.mockResolvedValue([])
  api.getItemHistory.mockResolvedValue([])
  api.listListings.mockResolvedValue([])
  // The offers panel reads the platforms too, to tell the shop from the rest.
  api.listSalesVenues.mockResolvedValue([])
  api.getInventoryItem.mockResolvedValue(item)
  api.getItemErrors.mockResolvedValue({ inventory_item_id: 12, errors: [] })
  api.listItemImages.mockResolvedValue([])
  // Never answers unless a test says what the facts decide.
  api.previewItem.mockReturnValue(new Promise(() => {}))
})

//: What Save says when pressed with something in its way.
const NOTHING_TO_SAVE = /^Nothing to save/
const TICK_FIRST = /is for sale: tick .* above, then Save/
const CHOOSE_FIRST = /Choose Keep mine or Use theirs/
const ROLES_FIRST = /Say what each new photograph shows/

/** Every call a save could make. */
const writes = () =>
  [
    api.updateInventoryItem,
    api.setItemErrors,
    api.addImageFromUrl,
    api.uploadImage,
    api.updateImageLink,
    api.detachImage,
    api.moveImageLink,
    api.attachFriedberg,
    api.clearFriedberg,
  ].reduce((sum, call) => sum + call.mock.calls.length, 0)

/**
 * Save, live, pressed with `reason` in its way: it says so and writes
 * nothing. The button is never grayed out: the press is what explains.
 */
async function expectSaveRefused(reason) {
  const save = screen.getByRole('button', { name: 'Save' })
  expect(save).toBeEnabled()
  const before = writes()
  fireEvent.click(save)
  expect(await screen.findByText(reason)).toBeInTheDocument()
  expect(writes()).toBe(before)
}

describe('ItemEditForm', () => {
  it('edits the target price, and an emptied box clears it', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({
      ...item,
      numismatic_value: '245.00',
      version: 3,
    })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const box = await screen.findByRole('textbox', { name: /target price/i })
    expect(box).toHaveValue('245.00')

    await user.clear(box)
    await user.type(box, '120')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ numismatic_value: '120' }),
      ),
    )

    api.updateInventoryItem.mockClear()
    await user.clear(box)
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ numismatic_value: null }),
      ),
    )
  })

  it('loads the item it was given', async () => {
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(api.getInventoryItem).toHaveBeenCalledWith(12)
  })

  it('names its purchase, and where to change the order number', async () => {
    // The owner looked for the order number in the item editor: it belongs to
    // the purchase, so the link says so even when there is no number yet.
    api.getInventoryItem.mockResolvedValue({
      ...item,
      purchase_order_id: 127,
      order_number: null,
      vendor: 'ebay.com',
      sellers_item_id: '474747474747',
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const purchase = await screen.findByRole('link', {
      name: /^Purchase: no order number/,
    })
    expect(purchase).toHaveTextContent('Purchase: no order number · ebay.com -- edit')
    expect(purchase).toHaveAttribute('href', '/management/purchases?order=127')
    expect(
      screen.getByRole('link', { name: /eBay item 474747474747/ }),
    ).toHaveAttribute('href', 'https://www.ebay.com/itm/474747474747')
  })

  it("keeps a seller's item id inside the eBay link's path", async () => {
    // Typed by hand, so it can hold anything: a slash or a `?` would
    // otherwise send the link to another page of eBay's.
    api.getInventoryItem.mockResolvedValue({
      ...item,
      vendor: 'ebay.com',
      sellers_item_id: '27641/../usr?x=1',
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    expect(
      await screen.findByRole('link', { name: /eBay item 27641/ }),
    ).toHaveAttribute('href', 'https://www.ebay.com/itm/27641%2F..%2Fusr%3Fx%3D1')
  })

  it('splits a lot, says what it made, and refreshes what is behind it', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const onChanged = vi.fn()
    api.getInventoryItem.mockResolvedValue({
      ...item,
      piece_count: 2,
      item_cost: '14.12',
    })
    api.splitItem.mockResolvedValue({
      parent_total_cost: '14.12',
      allocated_total_cost: '14.12',
      pieces: [{ item_code: 'C-013' }, { item_code: 'C-014' }],
    })
    render(
      <ItemEditForm
        itemId={12}
        onSaved={onSaved}
        onChanged={onChanged}
        onClose={vi.fn()}
      />,
    )
    await user.click(
      await screen.findByRole('button', { name: 'Split into pieces...' }),
    )
    await user.click(screen.getByRole('button', { name: 'Split into 2 pieces' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Split into 2 pieces: C-013, C-014. They cost 14.12 in all; the lot cost 14.12.',
    )
    expect(onChanged).toHaveBeenCalled()
    // Kept open to say so: onSaved closes the editor.
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('takes a round out of a roll, says what it made, and stays open', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const onChanged = vi.fn()
    api.getInventoryItem.mockResolvedValue({
      ...item,
      piece_count: 20,
      item_cost: '30.00',
    })
    api.takeOut.mockResolvedValue({
      item_code: 'C-012',
      piece_count: 19,
      piece: { item_code: 'C-099', piece_count: 1, total_cost: '1.70' },
    })
    render(
      <ItemEditForm
        itemId={12}
        onSaved={onSaved}
        onChanged={onChanged}
        onClose={vi.fn()}
      />,
    )
    await user.click(await screen.findByRole('button', { name: 'Take out...' }))
    await user.click(screen.getByRole('button', { name: 'Take out 1' }))

    expect(api.takeOut).toHaveBeenCalledWith(12, { count: 1 })
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Took 1 out as C-099, costing 1.70. C-012 holds 19 now.',
    )
    expect(onChanged).toHaveBeenCalled()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it.each([
    ['a single piece', { piece_count: 1 }],
    ['a split lot', { piece_count: 4, split_at: '2026-09-25T10:00:00Z' }],
  ])('offers no take-out for %s', async (_what, state) => {
    api.getInventoryItem.mockResolvedValue({ ...item, ...state })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('button', { name: 'Take out...' })).toBeNull()
  })

  it.each([
    ['the split lot', { split_at: '2026-09-25T10:00:00Z' }, 12],
    [
      'a piece of it',
      { parent_item_id: 11, parent_item_code: 'C-011', parent_split: true },
      11,
    ],
  ])('undoes a split from %s', async (_what, state, lotId) => {
    const user = userEvent.setup()
    const onChanged = vi.fn()
    const onDeleted = vi.fn()
    api.getInventoryItem.mockResolvedValue({ ...item, ...state })
    const plan = { item_code: 'C-011', total_cost: '14.12', pieces: [] }
    api.previewUndoSplit.mockResolvedValue(plan)
    api.undoSplit.mockResolvedValue(plan)
    render(
      <ItemEditForm
        itemId={12}
        onSaved={vi.fn()}
        onChanged={onChanged}
        onDeleted={onDeleted}
        onClose={vi.fn()}
      />,
    )
    await user.click(await screen.findByRole('button', { name: 'Undo split...' }))
    await user.click(await screen.findByRole('button', { name: 'Undo the split' }))
    expect(api.undoSplit).toHaveBeenCalledWith(lotId, { discard_changes: false })
    await user.click(await screen.findByRole('button', { name: 'Done' }))
    // The lot is an item again and stays open; a piece is gone.
    expect(onChanged).toHaveBeenCalledTimes(lotId === 12 ? 1 : 0)
    expect(onDeleted).toHaveBeenCalledTimes(lotId === 12 ? 0 : 1)
  })

  it('offers no undo for a piece taken out of a roll', async () => {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      parent_item_id: 11,
      parent_item_code: 'C-011',
      parent_split: false,
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('button', { name: 'Undo split...' })).toBeNull()
  })

  it('offers take-out for a roll that is itself a piece of a lot', async () => {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      piece_count: 20,
      parent_item_id: 11,
      parent_item_code: 'C-011',
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByRole('button', { name: 'Take out...' })).toBeEnabled()
  })

  it('adds the item to the label batch, or names why it was refused', async () => {
    const user = userEvent.setup()
    api.addToLabelBatch
      .mockResolvedValueOnce([{}])
      .mockRejectedValueOnce(new Error('Not labelable: C-012. Nothing was added.'))
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const button = await screen.findByRole('button', { name: 'Add to label batch' })
    await user.click(button)
    expect(api.addToLabelBatch).toHaveBeenCalledWith([12])
    expect(await screen.findByText('Added to the label batch')).toBeVisible()
    await user.click(button)
    expect(await screen.findByText(/Not labelable: C-012/)).toBeVisible()
  })

  it('does not carry what the label button said over to the next item', async () => {
    const user = userEvent.setup()
    api.addToLabelBatch.mockResolvedValueOnce([{}])
    const { rerender } = render(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
    )
    await user.click(await screen.findByRole('button', { name: 'Add to label batch' }))
    expect(await screen.findByText('Added to the label batch')).toBeVisible()

    rerender(<ItemEditForm itemId={13} onSaved={vi.fn()} onClose={vi.fn()} />)

    expect(screen.queryByText('Added to the label batch')).toBeNull()
  })

  it('deletes the item once asked, and closes over a list read again', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const asked = vi.spyOn(window, 'confirm').mockReturnValueOnce(false)
    api.deleteInventoryItem = vi.fn().mockResolvedValue(null)
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    const button = await screen.findByRole('button', { name: 'Delete item...' })

    // Answered no: nothing is deleted and the editor stays.
    await user.click(button)
    expect(asked).toHaveBeenCalledWith(expect.stringContaining('Delete C-012?'))
    expect(api.deleteInventoryItem).not.toHaveBeenCalled()

    asked.mockReturnValueOnce(true)
    await user.click(button)
    expect(api.deleteInventoryItem).toHaveBeenCalledWith(12)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    asked.mockRestore()
  })

  it('tells an opener that tells them apart of a deletion, not a save', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const onDeleted = vi.fn()
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    api.deleteInventoryItem = vi.fn().mockResolvedValue(null)
    render(<ItemEditForm itemId={12} onSaved={onSaved} onDeleted={onDeleted} />)

    await user.click(await screen.findByRole('button', { name: 'Delete item...' }))
    await waitFor(() => expect(onDeleted).toHaveBeenCalled())
    expect(onSaved).not.toHaveBeenCalled()
    asked.mockRestore()
  })

  it("says why an item was not deleted, in the server's words, and stays open", async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    api.deleteInventoryItem = vi
      .fn()
      .mockRejectedValue(new Error('C-012 has been offered and cannot be deleted.'))
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: 'Delete item...' }))

    expect(
      await screen.findByText('C-012 has been offered and cannot be deleted.'),
    ).toBeInTheDocument()
    expect(onSaved).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Delete item...' })).toBeEnabled()
    asked.mockRestore()
  })

  it('splits only what is saved', async () => {
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const description = await screen.findByDisplayValue('Mercury Dime')
    await user.type(description, ', toned')
    expect(screen.getByRole('button', { name: 'Split into pieces...' })).toBeDisabled()
    expect(
      screen.getByText('Save or undo your changes to split it.'),
    ).toBeInTheDocument()
  })

  it.each([
    [
      'a split lot',
      { split_at: '2026-09-25T10:00:00Z', piece_codes: ['C-013', 'C-014'] },
    ],
    ['a piece of one', { parent_item_id: 11, parent_item_code: 'C-011' }],
  ])('offers no split for %s', async (_what, state) => {
    api.getInventoryItem.mockResolvedValue({ ...item, ...state })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('button', { name: 'Split into pieces...' })).toBeNull()
    if (state.piece_codes) {
      expect(screen.getByText('split into C-013, C-014')).toBeInTheDocument()
      expect(screen.getByText(/no longer counted: edit the pieces/)).toBeInTheDocument()
    }
  })

  it('offers no confirmation box beside any field', async () => {
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('checkbox', { name: /confirmed/i })).toBeNull()
  })

  it('reports a failed load rather than showing an empty form', async () => {
    api.getInventoryItem.mockRejectedValue(new Error('item 12 is gone'))
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText('item 12 is gone')).toBeInTheDocument()
  })
})

describe('Changes made elsewhere while the form is open', () => {
  // Warn and refresh, field by field: a change elsewhere to a field not being
  // edited here is simply taken in.
  const opened = {
    ...item,
    version: 1,
    source_title: 'Dime',
    description: 'Mercury Dime',
  }

  async function openAndEditDescription(user) {
    api.getInventoryItem.mockResolvedValueOnce(opened)
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const description = await screen.findByDisplayValue('Mercury Dime')
    await user.clear(description)
    await user.type(description, 'Winged Liberty dime')
  }

  async function somebodyElseSaves(changes) {
    api.getInventoryItem.mockResolvedValue({ ...opened, version: 2, ...changes })
    // What the form does when the window gets focus back.
    fireEvent.focus(window)
    await waitFor(() => expect(api.getInventoryItem).toHaveBeenCalledTimes(2))
  }

  it('takes in a change to another field without a word of conflict', async () => {
    const user = userEvent.setup()
    await openAndEditDescription(user)
    await somebodyElseSaves({ source_title: 'Mercury Dime 1943' })

    expect(await screen.findByDisplayValue('Mercury Dime 1943')).toBeInTheDocument()
    expect(screen.getByDisplayValue('Winged Liberty dime')).toBeInTheDocument()
    expect(screen.queryByText(/changed elsewhere while you were editing/i)).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent(
      /updated with changes made elsewhere/i,
    )
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
  })

  it('stops to ask when the same field was changed, and saves mine on Keep mine', async () => {
    const user = userEvent.setup()
    api.updateInventoryItem.mockResolvedValue({})
    await openAndEditDescription(user)
    await somebodyElseSaves({ description: 'Mercury dime, cleaned' })

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      'Description: now Mercury dime, cleaned; yours Winged Liberty dime',
    )
    await expectSaveRefused(CHOOSE_FIRST)

    await user.click(screen.getByRole('button', { name: 'Keep mine' }))
    expect(screen.queryByText(/changed elsewhere while you were editing/i)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    // Based on their value now, so the server takes mine knowingly.
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(12, {
        description: 'Winged Liberty dime',
        version: 2,
        base: { description: 'Mercury dime, cleaned' },
      }),
    )
  })

  it('says who made the other change, from the change log', async () => {
    const user = userEvent.setup()
    await openAndEditDescription(user)
    await somebodyElseSaves({
      description: 'Mercury dime, cleaned',
      last_changes: {
        description: { by: 'Pat Buyer', at: '2026-09-23T21:41:00Z' },
      },
    })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      /now Mercury dime, cleaned, changed by Pat Buyer at /,
    )
    expect(alert).toHaveTextContent(/; yours Winged Liberty dime/)
  })

  it('drops my edit on Use theirs', async () => {
    const user = userEvent.setup()
    await openAndEditDescription(user)
    await somebodyElseSaves({ description: 'Mercury dime, cleaned' })

    await user.click(await screen.findByRole('button', { name: 'Use theirs' }))
    expect(screen.getByDisplayValue('Mercury dime, cleaned')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
    await expectSaveRefused(NOTHING_TO_SAVE) // nothing left to save
  })

  it("never goes back to an older item when a check answers after a save's read-back", async () => {
    const user = userEvent.setup()
    let answerCheck
    const saved = { ...opened, version: 3, description: 'Winged Liberty dime' }
    api.getInventoryItem
      .mockResolvedValueOnce(opened)
      // The check, sent before the save and answered after it.
      .mockReturnValueOnce(
        new Promise((resolve) => {
          answerCheck = resolve
        }),
      )
      // The save's read-back.
      .mockResolvedValue(saved)
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const description = await screen.findByDisplayValue('Mercury Dime')
    fireEvent.focus(window)
    await waitFor(() => expect(api.getInventoryItem).toHaveBeenCalledTimes(2))

    await user.clear(description)
    await user.type(description, 'Winged Liberty dime')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.getInventoryItem).toHaveBeenCalledTimes(3))
    await screen.findByDisplayValue('Winged Liberty dime')

    // Newer than the item opened, older than the one saved.
    await act(async () => {
      answerCheck({ ...opened, version: 2, description: 'Mercury dime, cleaned' })
    })
    expect(screen.getByDisplayValue('Winged Liberty dime')).toBeInTheDocument()
    expect(screen.queryByDisplayValue('Mercury dime, cleaned')).toBeNull()
    expect(screen.queryByText(/updated with changes made elsewhere/i)).toBeNull()
  })

  it('shows the conflict when the server finds it at save time', async () => {
    const user = userEvent.setup()
    await openAndEditDescription(user)
    api.updateInventoryItem.mockRejectedValue(
      Object.assign(new Error('Dime was changed by someone else'), {
        status: 409,
        body: {
          detail: 'Dime was changed by someone else',
          conflicts: [{ field: 'description' }],
        },
      }),
    )
    api.getInventoryItem.mockResolvedValue({
      ...opened,
      version: 2,
      description: 'cleaned',
    })

    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(
      await screen.findByText(/changed elsewhere while you were editing/i),
    ).toBeInTheDocument()
  })
})

describe('No sales tax charged', () => {
  const taxed = {
    ...item,
    version: 3,
    item_cost: '179.00',
    shipping_cost: '0.00',
    sales_tax: '11.37',
    total_cost: '190.37',
    tax_rate: '0.0635',
    tax_includes_shipping: true,
    default_tax_rate: '0.0635',
  }
  const untaxed = {
    ...taxed,
    sales_tax: '0.00',
    total_cost: '179.00',
    tax_rate: '0.0000',
  }

  async function saveAfterClicking(loaded) {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(loaded)
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await user.click(
      await screen.findByRole('checkbox', { name: /no sales tax charged/i }),
    )
    await user.click(screen.getByRole('button', { name: /save/i }))
  }

  it('sets the rate to zero when ticked', async () => {
    await saveAfterClicking(taxed)
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ tax_rate: '0', version: 3 }),
      ),
    )
  })

  it('shows an item already recorded as untaxed as ticked', async () => {
    api.getInventoryItem.mockResolvedValue(untaxed)
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    expect(
      await screen.findByRole('checkbox', { name: /no sales tax charged/i }),
    ).toBeChecked()
  })

  it('ticking and unticking again leaves the rate as it was', async () => {
    const user = userEvent.setup()
    // Stamped at 6.35% when bought; the setting has since moved to 7%.
    api.getInventoryItem.mockResolvedValue({ ...taxed, default_tax_rate: '0.0700' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const box = await screen.findByRole('checkbox', { name: /no sales tax charged/i })

    await user.click(box)
    await user.click(box)

    // Back to the rate it was bought at, not today's setting -- so nothing
    // changed and there is nothing to save.
    await expectSaveRefused(NOTHING_TO_SAVE)
  })

  it('restores the configured rate when unticked, not a rate of its own', async () => {
    await saveAfterClicking({ ...untaxed, default_tax_rate: '0.0700' })
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ tax_rate: '0.0700' }),
      ),
    )
  })
})

describe('Grading: designation, service and certificate', () => {
  const designation = (code, applies_to) => ({
    code,
    label: code,
    source: 'seeded',
    extra: { applies_to },
  })
  const vocabularies = emptyReference({
    tables: {
      grade_designation: [
        designation('DCAM', 'coin'),
        designation('FBL', 'coin'),
        designation('EPQ', 'currency'),
        designation('PPQ', 'currency'),
      ],
      grading_service: [
        { code: 'PCGS', label: 'PCGS', source: 'seeded', extra: {} },
        { code: 'PMG', label: 'PMG', source: 'seeded', extra: {} },
      ],
      catalog: [
        { code: 'criswell', label: 'Criswell', source: 'seeded', extra: {} },
        { code: 'km', label: 'KM (Krause)', source: 'seeded', extra: {} },
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({ ...item, version: 3, ...overrides })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  const optionsOf = (name) =>
    Array.from(screen.getByRole('combobox', { name }).querySelectorAll('option')).map(
      (o) => o.textContent,
    )

  it("links a PMG note's certificate to PMG's page, with its grade", async () => {
    await open({
      item_kind: 'currency',
      grading_service: 'PMG',
      grade: '66',
      cert_numbers: ['2609646-023'],
    })
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute(
      'href',
      'https://www.pmgnotes.com/certlookup/2609646-023/66/',
    )
  })

  it("links a PCGS note's certificate to PCGS's banknote page", async () => {
    await open({
      item_kind: 'currency',
      grading_service: 'PCGS',
      cert_numbers: ['12345678'],
    })
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute(
      'href',
      'https://www.pcgs.com/banknotes/cert/12345678',
    )
  })

  it("links a PCGS coin's certificate to PCGS's coin page", async () => {
    await open({
      item_kind: 'coin',
      grading_service: 'PCGS',
      cert_numbers: ['12345678'],
    })
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute(
      'href',
      'https://www.pcgs.com/cert/12345678',
    )
  })

  it("links an NGC coin's certificate to NGC's page, the dash put back", async () => {
    await open({
      item_kind: 'coin',
      grading_service: 'NGC',
      grade: '69+',
      cert_numbers: ['8324219138'],
    })
    expect(screen.getByRole('link', { name: 'Review' })).toHaveAttribute(
      'href',
      'https://www.ngccoin.com/certlookup/8324219-138/69/',
    )
  })

  it('offers no lookup for another grader, or a PMG note with no grade', async () => {
    await open({
      item_kind: 'coin',
      grading_service: 'ANACS',
      cert_numbers: ['12345678'],
    })
    expect(screen.queryByRole('link', { name: 'Review' })).toBeNull()
    cleanup()
    await open({
      item_kind: 'currency',
      grading_service: 'PMG',
      grade: null,
      cert_numbers: ['2609646-023'],
    })
    expect(screen.queryByRole('link', { name: 'Review' })).toBeNull()
  })

  it('offers a note only paper designations', async () => {
    await open({ item_kind: 'currency' })
    expect(optionsOf('grade_designation')).toEqual(
      expect.arrayContaining(['EPQ', 'PPQ']),
    )
    expect(optionsOf('grade_designation')).not.toContain('DCAM')
  })

  it('offers a coin only strike designations', async () => {
    await open({ item_kind: 'coin' })
    expect(optionsOf('grade_designation')).toEqual(
      expect.arrayContaining(['DCAM', 'FBL']),
    )
    expect(optionsOf('grade_designation')).not.toContain('EPQ')
  })

  it('saves a designation, a grading service and certificate numbers', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'currency', cert_numbers: ['111'] })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'grade_designation' }),
      'EPQ',
    )
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'grading_service' }),
      'PMG',
    )
    const certs = screen.getByDisplayValue('111')
    await user.type(certs, ', 1234567-005,')
    expect(certs).toHaveValue('111, 1234567-005, ')
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          grade_designation: 'EPQ',
          grading_service: 'PMG',
          // The trailing comma's empty entry is not sent.
          cert_numbers: ['111', '1234567-005'],
          base: expect.objectContaining({ cert_numbers: ['111'] }),
        }),
      ),
    )
  })

  // A bond with a Criswell number: added as a row, saved as the whole set,
  // with the set it replaces as its base. An empty row is not sent.
  it('saves catalog numbers as a set, without an empty row', async () => {
    const user = userEvent.setup()
    const held = [{ catalog: 'km', number: '112' }]
    await open({ item_kind: 'currency', catalog_numbers: held })

    await user.click(screen.getByRole('button', { name: 'Add catalog number' }))
    await user.type(screen.getByLabelText('Catalog number 2'), 'NC-125')
    await user.click(screen.getByRole('button', { name: 'Add catalog number' }))
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          catalog_numbers: [...held, { catalog: 'criswell', number: 'NC-125' }],
          base: expect.objectContaining({ catalog_numbers: held }),
        }),
      ),
    )
  })

  it('shows a new certificate at once, and records its population with Save', async () => {
    const user = userEvent.setup()
    api.setCertPopulation.mockResolvedValue({})
    await open({ item_kind: 'currency', cert_numbers: [] })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'grading_service' }),
      'PMG',
    )
    expect(
      screen.getByText('Enter the certificate number to record its population.'),
    ).toBeInTheDocument()
    const certs = screen.getByRole('textbox', { name: /certificate no/i })
    await user.type(certs, '1234567-005')
    await user.type(screen.getByLabelText('At grade for 1234567-005'), '7')
    await user.type(screen.getByLabelText('Higher for 1234567-005'), '120')
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.setCertPopulation).toHaveBeenCalledWith(
        12,
        '1234567-005',
        expect.objectContaining({ pop_at_grade: 7, pop_higher: 120 }),
      ),
    )
    expect(api.updateInventoryItem.mock.invocationCallOrder[0]).toBeLessThan(
      api.setCertPopulation.mock.invocationCallOrder[0],
    )
  })

  it("records a new certificate's price guide with Save, and no empty population", async () => {
    const user = userEvent.setup()
    api.setCertPriceGuide.mockResolvedValue({})
    await open({ item_kind: 'currency', cert_numbers: [] })

    const certs = screen.getByRole('textbox', { name: /certificate no/i })
    await user.type(certs, '1234567-005')
    await user.type(screen.getByLabelText('Price guide for 1234567-005'), '95')
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.setCertPriceGuide).toHaveBeenCalledWith(
        12,
        '1234567-005',
        expect.objectContaining({ price_guide: '95' }),
      ),
    )
    expect(api.updateInventoryItem.mock.invocationCallOrder[0]).toBeLessThan(
      api.setCertPriceGuide.mock.invocationCallOrder[0],
    )
    expect(api.setCertPopulation).not.toHaveBeenCalled()
  })

  it('clears a coin designation when the item becomes a note', async () => {
    const user = userEvent.setup()
    const kinds = emptyReference({
      tables: {
        ...vocabularies.tables,
        item_kind: [
          { code: 'coin', label: 'Coin', source: 'seeded', extra: {} },
          { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
        ],
      },
    })
    api.getInventoryItem.mockResolvedValue({
      ...item,
      version: 3,
      item_kind: 'coin',
      grade_designation: 'DCAM',
    })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: kinds },
    )
    await screen.findByDisplayValue('Mercury Dime')
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'item_kind' }),
      'currency',
    )
    expect(screen.getByRole('status')).toHaveTextContent('Grade designation (DCAM)')

    // Said, and sent: the save empties it.
    api.updateInventoryItem.mockResolvedValue({})
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1].grade_designation).toBeNull()
  })
})

describe('Mint and variety', () => {
  const vocabularies = emptyReference({
    tables: {
      mint: [
        { code: 'O', label: 'New Orleans', source: 'seeded', extra: {} },
        { code: 'S', label: 'San Francisco', source: 'seeded', extra: {} },
      ],
      item_kind: [
        { code: 'coin', label: 'Coin', source: 'seeded', extra: {} },
        { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
        { code: 'bullion', label: 'Bullion', source: 'seeded', extra: {} },
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({ ...item, version: 3, ...overrides })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  it('lets a bar record its serial number, as typed', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'bullion', serial_number: null })
    await user.type(screen.getByRole('textbox', { name: 'Serial number' }), 'PAMP-0042')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          serial_number: 'PAMP-0042',
          base: expect.objectContaining({ serial_number: null }),
        }),
      ),
    )
  })

  it('asks a coin for no serial number', async () => {
    await open({ item_kind: 'coin', mint: null, variety: null })
    expect(screen.queryByRole('textbox', { name: 'Serial number' })).toBeNull()
  })

  it('lets a coin record its mint and variety', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', mint: null, variety: null })
    await user.selectOptions(screen.getByRole('combobox', { name: 'mint' }), 'O')
    await user.type(screen.getByRole('textbox', { name: 'Variety' }), 'VAM-3')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          mint: 'O',
          variety: 'VAM-3',
          base: expect.objectContaining({ mint: null, variety: null }),
        }),
      ),
    )
  })

  it('shows the rating and saves a correction to it', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'currency', rating: 'Funny Back' })
    const rating = screen.getByRole('textbox', { name: 'Rating' })
    expect(rating).toHaveValue('Funny Back')

    await user.clear(rating)
    await user.type(rating, 'No Motto')
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          rating: 'No Motto',
          base: expect.objectContaining({ rating: 'Funny Back' }),
        }),
      ),
    )
  })

  it('flags a piece for grading, and clears the flag as Not for grading', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', grading_flag: 'send' })
    const grading = screen.getByRole('combobox', { name: 'Grading' })
    expect(grading).toHaveValue('send')

    await user.selectOptions(grading, 'sent')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ grading_flag: 'sent' }),
      ),
    )
  })

  it('clears the grading flag to null, not an empty word', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'currency', grading_flag: 'sent' })
    await user.selectOptions(screen.getByRole('combobox', { name: 'Grading' }), '')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ grading_flag: null }),
      ),
    )
  })

  it('does not offer a note a mint or variety', async () => {
    await open({ item_kind: 'currency' })
    expect(screen.queryByRole('combobox', { name: 'mint' })).toBeNull()
    expect(screen.queryByRole('textbox', { name: 'Variety' })).toBeNull()
  })

  it('clears the mint when a coin becomes a note', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', mint: 'S', variety: 'Micro O' })
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'item_kind' }),
      'currency',
    )
    const said = screen.getByRole('status')
    expect(said).toHaveTextContent('Mint (S)')
    expect(said).toHaveTextContent('Variety (Micro O)')
  })
})

describe('Series and bullion form', () => {
  const vocabularies = emptyReference({
    tables: {
      series: [
        {
          code: 'atb_quarters',
          label: 'America the Beautiful Quarters',
          source: 'seeded',
          extra: { applies_to: 'coin' },
        },
        {
          code: 'state_quarters',
          label: 'State Quarters',
          source: 'seeded',
          extra: { applies_to: 'coin' },
        },
        {
          code: 'small_size',
          label: 'Small Size',
          source: 'seeded',
          extra: { applies_to: 'currency' },
        },
      ],
      bullion_form: [{ code: 'bar', label: 'Bar', source: 'seeded', extra: {} }],
      item_kind: [
        { code: 'coin', label: 'Coin', source: 'seeded', extra: {} },
        { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({ ...item, version: 3, ...overrides })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  it("marks a series added from a note as a note's, so its picker keeps it", async () => {
    const user = userEvent.setup()
    sharedApi.addReferenceValue.mockResolvedValue({})
    await open({ item_kind: 'currency', series: null })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'series' }),
      '__add__',
    )
    await user.type(screen.getByPlaceholderText('label'), 'Horseblanket')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    // Unmarked, the server makes it a coin's series and `fitsKind` then
    // hides it from the very picker that added it.
    expect(sharedApi.addReferenceValue).toHaveBeenCalledWith('series', {
      code: 'horseblanket',
      label: 'Horseblanket',
      extra: { applies_to: 'currency' },
    })
  })

  it('lets a wrong series be corrected', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', series: 'atb_quarters' })
    const series = screen.getByRole('combobox', { name: 'series' })
    expect(series).toHaveValue('atb_quarters')
    // A coin is offered a coin's series, not a note's.
    expect(within(series).queryByRole('option', { name: 'Small Size' })).toBeNull()
    await user.selectOptions(series, 'state_quarters')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          series: 'state_quarters',
          base: expect.objectContaining({ series: 'atb_quarters' }),
        }),
      ),
    )
  })

  it('lets a coin record its bullion form', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', bullion_form: null })
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'bullion_form' }),
      'bar',
    )
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ bullion_form: 'bar' }),
      ),
    )
  })

  it('does not offer a note a bullion form', async () => {
    await open({ item_kind: 'currency' })
    expect(screen.queryByRole('combobox', { name: 'bullion_form' })).toBeNull()
    expect(screen.getByRole('combobox', { name: 'series' })).toBeInTheDocument()
  })
})

describe('Weight', () => {
  const vocabularies = emptyReference({
    tables: {
      item_kind: [
        { code: 'bullion', label: 'Bullion', source: 'seeded', extra: {} },
        { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({ ...item, version: 3, ...overrides })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  const round = { item_kind: 'bullion', gross_weight_ozt: null, fineness: null }

  it('saves a weight typed in grams as troy ounces', async () => {
    const user = userEvent.setup()
    await open(round)
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Gross weight unit' }),
      'g',
    )
    await user.type(screen.getByLabelText('Gross weight'), '31.1034768')
    await user.type(screen.getByLabelText('Fineness'), '0.925')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ gross_weight_ozt: '1.000000', fineness: '0.925' }),
      ),
    )
    // Fine weight was left alone, so the server works it out.
    expect(api.updateInventoryItem.mock.calls[0][1]).not.toHaveProperty(
      'fine_weight_ozt',
    )
  })

  it('shows a stored weight in the unit chosen, and changes nothing by it', async () => {
    const user = userEvent.setup()
    await open({ ...round, gross_weight_ozt: '0.321507' })
    const gross = screen.getByLabelText('Gross weight')
    expect(gross).toHaveValue('0.321507')
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Gross weight unit' }),
      'g',
    )
    expect(gross).toHaveValue('10')
    await expectSaveRefused(NOTHING_TO_SAVE)
  })

  it('clears a weight when its box is emptied', async () => {
    const user = userEvent.setup()
    await open({ ...round, fine_weight_ozt: '1.000000' })
    await user.clear(screen.getByLabelText('Fine weight'))
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ fine_weight_ozt: null }),
      ),
    )
  })

  it('marks a guessed weight as suggested, saying where it came from', async () => {
    await open({
      ...round,
      fine_weight_ozt: '1.000000',
      derived: { fine_weight_ozt: 'weight_peers' },
    })
    expect(screen.getByText('suggested')).toHaveAttribute(
      'title',
      'A guess, from what most items of this form and metal weigh',
    )
  })

  it('does not offer a note a weight', async () => {
    await open({ item_kind: 'currency' })
    expect(screen.queryByLabelText('Gross weight')).toBeNull()
    expect(screen.queryByLabelText('Fineness')).toBeNull()
  })
})

describe('Suggest description', () => {
  beforeEach(() => {
    api.suggestDescriptionFromScreen = vi.fn()
  })

  it('puts the suggestion into the draft for the owner to edit and save', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...item, version: 4 })
    api.suggestDescriptionFromScreen.mockResolvedValue({
      description: 'Series 1999 $1 Federal Reserve Note. Graded PMG 67 EPQ.',
    })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    await user.click(screen.getByRole('button', { name: 'Suggest description' }))
    const box = await screen.findByDisplayValue(/Graded PMG 67 EPQ/)
    expect(api.suggestDescriptionFromScreen).toHaveBeenCalledWith(12, { changes: {} })
    // Nothing is saved until Save.
    expect(api.updateInventoryItem).not.toHaveBeenCalled()
    await user.type(box, ' Radar.')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({
          description: 'Series 1999 $1 Federal Reserve Note. Graded PMG 67 EPQ. Radar.',
        }),
      ),
    )
  })

  it('reads what is on the screen: unsaved edits are sent, not waited for', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({
      ...item,
      version: 4,
      source_title: 'Dime',
    })
    api.suggestDescriptionFromScreen.mockResolvedValue({ description: 'A dime.' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await user.type(await screen.findByDisplayValue('Dime'), '!')

    const suggest = screen.getByRole('button', { name: 'Suggest description' })
    expect(suggest).toBeEnabled()
    await user.click(suggest)
    expect(api.suggestDescriptionFromScreen).toHaveBeenCalledWith(12, {
      changes: { source_title: 'Dime!' },
    })
    expect(await screen.findByDisplayValue('A dime.')).toBeInTheDocument()
    // The edit is still there, waiting for Save.
    expect(screen.getByDisplayValue('Dime!')).toBeInTheDocument()
  })

  it('does not send the description being replaced', async () => {
    const user = userEvent.setup()
    api.suggestDescriptionFromScreen.mockResolvedValue({ description: 'New words.' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const box = await screen.findByDisplayValue('Mercury Dime')
    await user.type(box, ' typed')
    await user.click(screen.getByRole('button', { name: 'Suggest description' }))
    expect(api.suggestDescriptionFromScreen).toHaveBeenCalledWith(12, { changes: {} })
  })

  it('stays offered while only photographs wait to be saved', async () => {
    const user = userEvent.setup()
    api.suggestDescriptionFromScreen.mockResolvedValue({
      description: '1916-D Mercury dime.',
    })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: emptyReference({
          tables: {
            image_role: [
              { code: 'obverse', label: 'Obverse', source: 'seeded', extra: {} },
            ],
          },
        }),
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    await user.upload(
      await screen.findByLabelText('Photo'),
      new File(['a'], 'front.jpg', { type: 'image/jpeg' }),
    )

    const suggest = screen.getByRole('button', { name: 'Suggest description' })
    expect(suggest).toBeEnabled()
    await user.click(suggest)
    expect(await screen.findByDisplayValue('1916-D Mercury dime.')).toBeInTheDocument()
    // The held photograph is still held.
    expect(
      screen.getByRole('combobox', { name: 'What front.jpg shows' }),
    ).toBeInTheDocument()
  })

  it('keeps the description when there is nothing to suggest', async () => {
    const user = userEvent.setup()
    api.suggestDescriptionFromScreen.mockResolvedValue({ description: '' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.click(screen.getByRole('button', { name: 'Suggest description' }))
    expect(await screen.findByText(/Nothing recorded yet/)).toBeInTheDocument()
    expect(screen.getByDisplayValue('Mercury Dime')).toBeInTheDocument()
  })
})

describe('Grade choices', () => {
  // One grade from each scale, as the reference context holds them.
  const vocabularies = emptyReference({
    tables: {
      grade: [
        {
          code: 'MS65',
          label: 'MS-65',
          source: 'seeded',
          extra: { grade_scale: 'sheldon' },
        },
        {
          code: 'UNC',
          label: 'UNC',
          source: 'seeded',
          extra: { grade_scale: 'adjectival' },
        },
        {
          code: 'N64',
          label: 'Choice Uncirculated 64',
          source: 'seeded',
          extra: { grade_scale: 'note' },
        },
      ],
      strike_type: [
        { code: 'business', label: 'Business Strike', source: 'seeded', extra: {} },
        { code: 'proof', label: 'Proof', source: 'seeded', extra: {} },
      ],
      // Present so the metal picker renders as a dropdown: with no values
      // `ReferenceSelect` falls back to a plain input, and a test asking for
      // a combobox would pass for a note whether or not the field was shown.
      metal: [
        { code: 'silver', label: 'Silver', source: 'seeded', extra: {} },
        { code: 'gold', label: 'Gold', source: 'seeded', extra: {} },
      ],
    },
  })

  async function gradeOptions(kind) {
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: kind })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: vocabularies,
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    const select = screen.getByRole('combobox', { name: 'grade' })
    return Array.from(select.querySelectorAll('option')).map((o) => o.textContent)
  }

  it('offers a note only paper-money grades', async () => {
    const options = await gradeOptions('currency')
    // A grade leads with its number in the picker.
    expect(options).toContain('64 Choice Uncirculated')
    expect(options).not.toContain('MS-65')
    expect(options).not.toContain('UNC')
  })

  it('offers a coin only coin grades', async () => {
    const options = await gradeOptions('coin')
    expect(options).toContain('MS-65')
    expect(options).toContain('UNC')
    expect(options).not.toContain('64 Choice Uncirculated')
  })

  // 65 is MS65 or PR65 by its strike type; a note has none to choose.
  it('asks a coin for its strike type', async () => {
    await gradeOptions('coin')
    expect(screen.getByRole('combobox', { name: 'strike_type' })).toBeInTheDocument()
  })

  // PMG's page needs the grade in its address: one picked on the form counts
  // before it is saved, for a note whose grade was never recorded.
  it("puts the form's grade in PMG's address before it is saved", async () => {
    const open = vi.fn(() => ({}))
    vi.stubGlobal('open', open)
    try {
      api.getInventoryItem.mockResolvedValue({
        ...item,
        item_kind: 'currency',
        grading_service: 'PMG',
        grade: null,
        cert_numbers: ['2609646-043'],
      })
      const user = userEvent.setup()
      renderWithProviders(
        <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
        { reference: vocabularies },
      )
      await screen.findByDisplayValue('Mercury Dime')
      await user.selectOptions(screen.getByRole('combobox', { name: 'grade' }), 'N64')
      await user.click(screen.getByRole('button', { name: /pmg cert/i }))
      expect(open).toHaveBeenCalledWith(
        'https://www.pmgnotes.com/certlookup/2609646-043/64/',
        'pmg-cert',
        expect.any(String),
      )
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('does not ask a note for a strike type', async () => {
    await gradeOptions('currency')
    expect(screen.queryByRole('combobox', { name: 'strike_type' })).toBeNull()
  })

  // Paper has no metal. The field belongs to the coin view on the API too:
  // `metal` is a coin-view column and filter, absent from the currency view.
  it('asks a coin for its metal', async () => {
    await gradeOptions('coin')
    expect(screen.getByRole('combobox', { name: 'metal' })).toBeInTheDocument()
  })

  it('does not ask a note for a metal', async () => {
    await gradeOptions('currency')
    expect(screen.queryByRole('combobox', { name: 'metal' })).toBeNull()
  })
})

describe('Denomination choices', () => {
  // One denomination from each side, as the reference context holds them.
  const vocabularies = emptyReference({
    tables: {
      denomination: [
        {
          code: 'usd_note_1_00',
          label: '$1 Bill',
          source: 'seeded',
          extra: { kind: 'note' },
        },
        {
          code: 'usd_coin_0_25',
          label: 'Quarter',
          source: 'seeded',
          extra: { kind: 'coin' },
        },
      ],
    },
  })

  async function denominationOptions(kind) {
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: kind })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: vocabularies,
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    const select = screen.getByRole('combobox', { name: 'denomination' })
    return Array.from(select.querySelectorAll('option')).map((o) => o.textContent)
  }

  it("offers a note's denomination picker $1 Bill and not Quarter", async () => {
    const options = await denominationOptions('currency')
    expect(options).toContain('$1 Bill')
    expect(options).not.toContain('Quarter')
  })

  it("offers a coin's denomination picker Quarter and not $1 Bill", async () => {
    const options = await denominationOptions('coin')
    expect(options).toContain('Quarter')
    expect(options).not.toContain('$1 Bill')
  })
})

describe('Changing the kind', () => {
  const vocabularies = emptyReference({
    tables: {
      item_kind: [
        { code: 'coin', label: 'Coin', source: 'seeded', extra: {} },
        { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
      ],
      metal: [{ code: 'silver', label: 'Silver', source: 'seeded', extra: {} }],
      denomination: [
        {
          code: 'usd_coin_1_00',
          label: 'Dollar',
          source: 'seeded',
          extra: { kind: 'coin' },
        },
        {
          code: 'usd_note_1',
          label: '$1 Bill',
          source: 'seeded',
          extra: { kind: 'note' },
        },
      ],
    },
  })

  function open(fields) {
    api.getInventoryItem.mockResolvedValue({ ...item, ...fields })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    return screen.findByDisplayValue('Mercury Dime')
  }

  const kindBox = () => screen.getByRole('combobox', { name: 'item_kind' })

  it("shows a note's fields at once, and saves the coin's metal cleared", async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', metal: 'silver', denomination: 'usd_coin_1_00' })
    expect(screen.queryByRole('textbox', { name: 'Serial number' })).toBeNull()

    await user.selectOptions(kindBox(), 'currency')

    // Before any save: the note's fields are here, the coin's metal is not,
    // and the notice names what the note cannot keep.
    expect(screen.getByRole('textbox', { name: 'Serial number' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'metal' })).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent('silver')

    await user.type(
      screen.getByRole('textbox', { name: 'Serial number' }),
      'F12344321R',
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    const [, payload] = api.updateInventoryItem.mock.calls[0]
    expect(payload).toMatchObject({
      item_kind: 'currency',
      metal: null,
      denomination: null,
      serial_number: 'F12344321R',
    })
  })

  it('puts everything back when the kind is changed back', async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'coin', metal: 'silver' })

    await user.selectOptions(kindBox(), 'currency')
    await user.selectOptions(kindBox(), 'coin')

    expect(screen.getByRole('combobox', { name: 'metal' })).toHaveValue('silver')
    expect(screen.queryByRole('status')).toBeNull()
    // Nothing left to save: the round trip is no change at all.
    await expectSaveRefused(NOTHING_TO_SAVE)
  })

  it('takes a Friedberg number as soon as the kind is a note, attached after the kind is saved', async () => {
    const user = userEvent.setup()
    api.createFriedbergNumber.mockResolvedValue({ id: 31, fr_number: '1536' })
    api.attachFriedberg.mockResolvedValue({})
    api.suggestDescriptionFromScreen = vi.fn().mockResolvedValue({ description: 'x' })
    await open({ item_kind: 'coin' })
    expect(screen.queryByLabelText(/fr\. number/i)).toBeNull()

    await user.selectOptions(kindBox(), 'currency')
    await user.type(screen.getByLabelText(/fr\. number/i), '1536')
    await user.click(screen.getByRole('button', { name: /use as confirmed/i }))
    await screen.findByText(/not saved yet/i)

    // Before any save, the description already has both to write from.
    await user.click(screen.getByRole('button', { name: 'Suggest description' }))
    const [, body] = api.suggestDescriptionFromScreen.mock.calls[0]
    expect(body.changes).toMatchObject({ item_kind: 'currency' })
    expect(body.friedberg).toEqual({ friedberg_id: 31, status: 'confirmed' })

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.attachFriedberg).toHaveBeenCalledWith(12, {
        friedberg_id: 31,
        status: 'confirmed',
      }),
    )
    // The number hangs on the note's row, which the kind's save creates.
    expect(api.updateInventoryItem.mock.invocationCallOrder[0]).toBeLessThan(
      api.attachFriedberg.mock.invocationCallOrder[0],
    )
  })

  it('drops a Friedberg number held for a note the item will not be', async () => {
    const user = userEvent.setup()
    api.createFriedbergNumber.mockResolvedValue({ id: 31, fr_number: '1536' })
    await open({ item_kind: 'coin' })

    await user.selectOptions(kindBox(), 'currency')
    await user.type(screen.getByLabelText(/fr\. number/i), '1536')
    await user.click(screen.getByRole('button', { name: /use as confirmed/i }))
    await screen.findByText(/not saved yet/i)
    await user.selectOptions(kindBox(), 'coin')

    expect(screen.queryByLabelText(/fr\. number/i)).toBeNull()
    await expectSaveRefused(NOTHING_TO_SAVE)
  })

  it("clears a note's serial number when it stops being a note, and says so", async () => {
    const user = userEvent.setup()
    await open({ item_kind: 'currency', serial_number: 'F12344321R' })

    await user.selectOptions(kindBox(), 'coin')

    expect(screen.getByRole('status')).toHaveTextContent('F12344321R')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    const [, payload] = api.updateInventoryItem.mock.calls[0]
    expect(payload).toMatchObject({ item_kind: 'coin', serial_number: null })
  })
})

describe('ItemEditForm: a year outside the series', () => {
  const withMorgan = emptyReference({
    tables: {
      series: [
        {
          code: 'morgan_dollar',
          label: 'Morgan Dollar',
          source: 'seeded',
          extra: { year_start: 1878, year_end: 1921, applies_to: 'coin' },
        },
      ],
    },
  })

  async function open(fields) {
    api.getInventoryItem.mockResolvedValue({ ...item, ...fields })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: withMorgan,
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    return userEvent.setup()
  }

  it('says so for a saved item dated outside its series', async () => {
    await open({ series: 'morgan_dollar', year_start: 1800, year_end: 1800 })
    expect(
      screen.getByText(/Morgan Dollar runs 1878-1921; 1800 is outside it/),
    ).toBeInTheDocument()
  })

  it('says nothing once the year is corrected on screen', async () => {
    const user = await open({
      series: 'morgan_dollar',
      year_start: 1800,
      year_end: 1800,
    })
    const year = screen.getByRole('spinbutton', { name: 'Year' })
    await user.clear(year)
    await user.type(year, '1880')
    expect(screen.queryByText(/is outside it/)).toBeNull()
  })
})

describe('ItemEditForm years', () => {
  // A single year is stored as start == end; a range is for a multi-year set
  // or a coin dated only to an era. A range is rare, so the form asks for one
  // year unless the item has, or is given, a range.
  async function open(years) {
    api.getInventoryItem.mockResolvedValue({ ...item, ...years })
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    return user
  }

  const rangeBox = () => screen.getByRole('checkbox', { name: 'Range of years' })

  it('marks a piece as having no date, clearing its year in the same save', async () => {
    const user = await open({ year_start: 2020, year_end: 2020 })
    await user.click(screen.getByRole('checkbox', { name: 'No date' }))

    expect(screen.getByRole('spinbutton', { name: 'Year' })).toBeDisabled()
    expect(rangeBox()).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ no_date: true, year_start: null, year_end: null }),
      ),
    )
  })

  it('opens a piece with no date ticked and its year shut', async () => {
    await open({ year_start: null, year_end: null, no_date: true })
    expect(screen.getByRole('checkbox', { name: 'No date' })).toBeChecked()
    expect(screen.getByRole('spinbutton', { name: 'Year' })).toBeDisabled()
  })

  it('asks for one year when the item has one', async () => {
    await open({ year_start: 1878, year_end: 1878 })
    expect(screen.getByRole('spinbutton', { name: 'Year' })).toHaveValue(1878)
    expect(screen.queryByRole('spinbutton', { name: 'Year to' })).toBeNull()
    expect(rangeBox()).not.toBeChecked()
  })

  it('treats a start year with no end as one year', async () => {
    await open({ year_start: 1881, year_end: null })
    expect(screen.getByRole('spinbutton', { name: 'Year' })).toHaveValue(1881)
    expect(rangeBox()).not.toBeChecked()
  })

  it('opens a stored range as a range, so it cannot be collapsed unseen', async () => {
    await open({ year_start: 1999, year_end: 2008 })
    expect(rangeBox()).toBeChecked()
    expect(screen.getByRole('spinbutton', { name: 'Year from' })).toHaveValue(1999)
    expect(screen.getByRole('spinbutton', { name: 'Year to' })).toHaveValue(2008)
  })

  it('opens an end year with no start as a range, so the end is seen', async () => {
    // The server takes it as no single year (`app/years.py`); one Year box
    // would show it empty, and a year typed there would replace the end.
    await open({ year_start: null, year_end: 1900 })
    expect(rangeBox()).toBeChecked()
    expect(screen.getByRole('spinbutton', { name: 'Year to' })).toHaveValue(1900)
  })

  it('saves one year as both ends', async () => {
    const user = await open({ year_start: 1878, year_end: 1878 })
    const year = screen.getByRole('spinbutton', { name: 'Year' })
    await user.clear(year)
    await user.type(year, '1964')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ year_start: '1964', year_end: '1964' }),
      ),
    )
  })

  it('clears both ends when the one year is emptied', async () => {
    const user = await open({ year_start: 1878, year_end: 1878 })
    const year = screen.getByRole('spinbutton', { name: 'Year' })
    await user.clear(year)
    // Empty, not the stored year shown back: a cleared draft is null.
    expect(year).toHaveValue(null)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ year_start: null, year_end: null }),
      ),
    )
  })

  it('reveals the end year when Range of years is ticked', async () => {
    const user = await open({ year_start: 1878, year_end: 1878 })
    await user.click(rangeBox())
    const to = screen.getByRole('spinbutton', { name: 'Year to' })
    expect(to).toHaveValue(1878)
    await user.clear(to)
    await user.type(to, '1885')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ year_end: '1885' }),
      ),
    )
  })

  it('collapses a stored range to its start year when unticked', async () => {
    const user = await open({ year_start: 1999, year_end: 2008 })
    await user.click(rangeBox())
    expect(screen.queryByRole('spinbutton', { name: 'Year to' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ year_end: 1999 }),
      ),
    )
  })

  it('keeps focus on Range of years while the end year comes and goes', async () => {
    // The checkbox must be the same element before and after a tick: were the
    // two layouts separate branches, ticking would replace it and a keyboard
    // user would lose their place.
    const user = await open({ year_start: 1878, year_end: 1878 })
    const box = rangeBox()
    await user.click(box)
    expect(rangeBox()).toBe(box)
    expect(document.activeElement).toBe(box)
    await user.click(box)
    expect(rangeBox()).toBe(box)
  })

  it('ticking and unticking on a single year is no change at all', async () => {
    const user = await open({ year_start: 1878, year_end: 1878 })
    await user.click(rangeBox())
    await user.click(rangeBox())
    await expectSaveRefused(NOTHING_TO_SAVE)
  })
})

describe('ItemEditForm keyboard accelerators', () => {
  it('gives each field and Save an access key, shown in its label', async () => {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      year_start: 1878,
      year_end: 1878,
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    const expected = [
      [screen.getByRole('textbox', { name: /Seller's title/ }), 't'],
      [screen.getByRole('button', { name: 'Suggest description' }), 'c'],
      [screen.getByRole('spinbutton', { name: 'Year' }), 'y'],
      [screen.getByRole('checkbox', { name: 'Range of years' }), 'r'],
    ]
    for (const [element, key] of expected) {
      expect(element).toHaveAttribute('accesskey', key)
      expect(element).toHaveAttribute('aria-keyshortcuts', `Alt+${key.toUpperCase()}`)
    }
    // Alt+C writes the description; the box itself has no letter (owner).
    expect(screen.getByRole('textbox', { name: /Description/ })).not.toHaveAttribute(
      'accesskey',
    )
  })

  it.each([
    ['a coin', { item_kind: 'coin', tax_rate: '0.0635', sales_tax: '1.00' }],
    ['a note', { item_kind: 'currency', tax_rate: '0.0635', sales_tax: '1.00' }],
  ])(
    'gives %s letters used once each, never D, E or F, each underlined in its label',
    async (_what, fields) => {
      const user = userEvent.setup()
      api.getInventoryItem.mockResolvedValue({
        ...item,
        year_start: 1878,
        year_end: 1878,
        ...fields,
      })
      const { container } = renderWithProviders(
        <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
        {
          reference: emptyReference({
            tables: {
              item_kind: [
                { code: 'coin', label: 'Coin', source: 'seeded', extra: {} },
                { code: 'currency', label: 'Currency', source: 'seeded', extra: {} },
              ],
            },
          }),
        },
      )
      await screen.findByDisplayValue('Mercury Dime')
      // The end year has a letter of its own, shown only for a range.
      const range = screen.queryByRole('checkbox', { name: 'Range of years' })
      if (range) await user.click(range)

      const keyed = [...container.querySelectorAll('[accesskey]')]
      const letters = keyed.map((control) => control.getAttribute('accesskey'))
      expect(letters.length).toBeGreaterThan(10)
      expect(new Set(letters).size).toBe(letters.length)
      expect(letters.filter((letter) => 'def'.includes(letter))).toEqual([])
      // The underlined letter in a control's own row is its access key.
      for (const control of keyed) {
        const row = control.closest('.field, label, button')
        const underlined = [...row.querySelectorAll('u')].map((u) =>
          u.textContent.toLowerCase(),
        )
        expect(underlined).toContain(control.getAttribute('accesskey'))
      }
    },
  )

  it('names Ctrl+S on its Save button', async () => {
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    const save = screen.getByRole('button', { name: 'Save' })
    expect(save).toHaveAttribute('aria-keyshortcuts', 'Control+S')
    expect(save).not.toHaveAttribute('accesskey')
  })

  it('saves with Ctrl+S once there is something to save', async () => {
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    // Refused, it says why, as the button does -- never a key swallowed in
    // silence.
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })
    expect(await screen.findByText(NOTHING_TO_SAVE)).toBeInTheDocument()
    expect(api.updateInventoryItem).not.toHaveBeenCalled()

    await user.type(screen.getByRole('textbox', { name: /Description/ }), '!')
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
  })

  it('names a Friedberg number typed and not used when Ctrl+S is pressed', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: 'currency' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    await user.type(screen.getByLabelText(/fr\. number/i), '1536')
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })

    expect(
      await screen.findByText(/^The Fr\. number 1536 is typed but not used/),
    ).toBeInTheDocument()
    expect(writes()).toBe(0)
  })

  it('leaves Ctrl+S to the offer dialog open on top of it', async () => {
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.type(screen.getByRole('textbox', { name: /Description/ }), '!')

    await user.click(await screen.findByRole('button', { name: 'Offer for sale...' }))
    const dialog = await screen.findByRole('dialog', { name: /Offer 1 item/ })
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })

    // The dialog on top took the shortcut: with no platform chosen it says
    // so, and the edit form underneath saved nothing.
    expect(
      await within(dialog).findByText('Choose a platform to offer these on.'),
    ).toBeInTheDocument()
    expect(api.updateInventoryItem).not.toHaveBeenCalled()

    // Closed again, the shortcut is the form's once more.
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    fireEvent.keyDown(document, { key: 's', ctrlKey: true })
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
  })
})

describe('field labels in the grid', () => {
  it('keeps each label whole as one grid item, accelerator letter and all', async () => {
    // `.field` is `display: grid` with three columns, and every direct child
    // is a grid item. A label built from loose text around a `<u>` would put
    // each piece of the word in a different column ("T      i      tle").
    // Asserted here, on the real form, and not only on AccessLabel in
    // isolation: the constraint is in the relationship between the two.
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const title = await screen.findByRole('textbox', { name: /Seller's title/ })
    const field = title.closest('.field')

    // The whole word in the first cell, with the accelerator letter marked
    // inside it rather than beside it.
    expect(field.children[0].textContent).toBe("Seller's title")
    expect(field.children[0].querySelector('u')).toHaveTextContent('t')
    // ...and the input is the next cell, not the last.
    expect(field.children[1]).toBe(title)
  })
})

describe('changing an item status', () => {
  const statuses = emptyReference({
    tables: {
      item_status: [
        { code: 'ordered', label: 'Ordered', source: 'seeded' },
        { code: 'received', label: 'Received', source: 'seeded' },
      ],
    },
  })

  function renderReceived() {
    api.getInventoryItem.mockResolvedValue({ ...item, status: 'received' })
    return renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: statuses },
    )
  }

  it('shows the status of an item that has already arrived', async () => {
    renderReceived()
    expect(await screen.findByRole('combobox', { name: 'item_status' })).toHaveValue(
      'received',
    )
  })

  it('sends the new status, so something received in error can be put back', async () => {
    // Receiving only ever moves an item forward. This field is the way to undo
    // a receipt recorded against the wrong row.
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    renderReceived()

    await user.selectOptions(
      await screen.findByRole('combobox', { name: 'item_status' }),
      'ordered',
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ status: 'ordered' }),
      ),
    )
  })

  it('does not let a new status code be invented from the picker', async () => {
    // Receiving, the outstanding lists and the inventory views all branch on
    // the known status codes; an invented one is a row nothing downstream can
    // reason about. Descriptive vocabularies still grow with use.
    renderReceived()
    const select = await screen.findByRole('combobox', { name: 'item_status' })

    expect(
      within(select).queryByRole('option', { name: /add a new value/i }),
    ).not.toBeInTheDocument()
    // Status is NOT NULL, so there is no blank option to clear it with either.
    expect(within(select).queryByRole('option', { name: '--' })).not.toBeInTheDocument()
  })
})

describe('a banknote in the editor', () => {
  const note = {
    ...item,
    item_kind: 'currency',
    denomination: 'usd_note_1',
    note_type: 'silver_certificate',
    seal_color: 'blue',
    signature_combination: null,
    fed_district: null,
    series_year: 1957,
    series_letter: null,
    serial_number: 'A12345678B',
    derived: { note_type_id: 'note_issue', seal_color_id: 'note_issue' },
  }

  it('shows the note fields, marking what the facts filled in', async () => {
    api.getInventoryItem.mockResolvedValue(note)
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)

    expect(await screen.findByDisplayValue('A12345678B')).toBeInTheDocument()
    expect(screen.getByLabelText('note_type')).toHaveValue('silver_certificate')
    const marks = screen.getAllByText('suggested')
    expect(marks).toHaveLength(2)
    expect(marks[0]).toHaveAttribute(
      'title',
      "Filled from the note's denomination and series",
    )
    // No letter of "Note type" is free in the editor (D/E/F are the browser's).
    expect(screen.getByLabelText('note_type')).not.toHaveAttribute('accesskey')
    expect(screen.getByLabelText('fed_district')).toHaveAttribute('accesskey', 'b')
  })

  it('explains the note field that has focus in the help area', async () => {
    api.getInventoryItem.mockResolvedValue(note)
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)

    await user.click(await screen.findByDisplayValue('1957'))
    expect(screen.getByText(/year the design was adopted/)).toBeInTheDocument()
    await user.click(screen.getByDisplayValue('A12345678B'))
    expect(screen.getByText(/star in place of the last letter/)).toBeInTheDocument()
    await user.click(screen.getByLabelText('fed_district'))
    expect(screen.getByText(/letter in the black seal/)).toBeInTheDocument()
  })

  it('drops the mark once the field is changed, and saves the change', async () => {
    api.getInventoryItem.mockResolvedValue(note)
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('A12345678B')

    await user.clear(screen.getByLabelText('seal_color'))
    await user.type(screen.getByLabelText('seal_color'), 'red')
    expect(screen.getAllByText('suggested')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ seal_color: 'red' }),
      ),
    )
  })

  it('can save twice in a row: it reads the item back, new version and all', async () => {
    // A form that stays open after saving -- the last item of a review, or
    // Receiving's one-item review -- must send the version its save made,
    // or its next save is refused as a conflict with itself.
    api.getInventoryItem
      .mockResolvedValueOnce({ ...note, version: 3 })
      .mockResolvedValue({ ...note, version: 4, seal_color: 'red' })
    api.updateInventoryItem.mockResolvedValue({})
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('A12345678B')

    await user.clear(screen.getByLabelText('seal_color'))
    await user.type(screen.getByLabelText('seal_color'), 'red')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.getInventoryItem).toHaveBeenCalledTimes(2))
    // The draft is spent: nothing left to save until something changes.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    )
    await expectSaveRefused(NOTHING_TO_SAVE)

    await user.clear(screen.getByDisplayValue('A12345678B'))
    await user.type(screen.getByRole('textbox', { name: /serial number/i }), 'B1')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalledTimes(2))
    expect(api.updateInventoryItem.mock.calls[0][1].version).toBe(3)
    expect(api.updateInventoryItem.mock.calls[1][1].version).toBe(4)
  })

  it('keeps the note fields off a coin', async () => {
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: 'coin' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    expect(screen.queryByLabelText('note_type')).toBeNull()
    expect(screen.queryByText('Serial number')).toBeNull()
  })
})

describe('Attributes', () => {
  const attribute = (code, label, applies_to, attribute_group) => ({
    code,
    label,
    source: 'seeded',
    aliases: [],
    extra: { applies_to, attribute_group },
  })
  const vocabularies = emptyReference({
    tables: {
      item_attribute: [
        attribute('star', 'Star Note', 'currency', 'serial'),
        attribute('radar', 'Radar Serial', 'currency', 'serial'),
        attribute('no_motto', 'No Motto', 'any', 'variety'),
        attribute('first_strike', 'First Strike', 'coin', 'release'),
        attribute('cac', 'CAC (green sticker)', 'coin', 'verification'),
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({ ...item, version: 3, ...overrides })
    renderWithProviders(<ItemEditForm itemId={12} />, { reference: vocabularies })
    await screen.findByDisplayValue('Mercury Dime')
  }

  const offered = () =>
    within(screen.getByRole('combobox', { name: 'item_attribute' }))
      .getAllByRole('option')
      .map((o) => o.textContent)

  it('lists what the item carries and marks what a rule read', async () => {
    await open({
      item_kind: 'currency',
      attributes: [
        {
          code: 'star',
          label: 'Star Note',
          group: 'serial',
          source: 'derived',
          derived_by: 'serial_pattern',
        },
      ],
    })
    expect(screen.getByText('Star Note')).toBeVisible()
    expect(screen.getByTitle('Read from the serial number')).toHaveTextContent('read')
  })

  it('offers only attributes for this kind of item, and not the ones it has', async () => {
    await open({
      item_kind: 'coin',
      attributes: [
        {
          code: 'cac',
          label: 'CAC (green sticker)',
          group: 'verification',
          source: 'manual',
        },
      ],
    })
    expect(offered()).toEqual([
      '--',
      '+ Add a new value...',
      'No Motto',
      'First Strike',
    ])
  })

  it('saves the whole set with the item version', async () => {
    const user = userEvent.setup()
    api.updateInventoryItem.mockResolvedValue({})
    await open({
      item_kind: 'coin',
      attributes: [
        {
          code: 'cac',
          label: 'CAC (green sticker)',
          group: 'verification',
          source: 'manual',
        },
      ],
    })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'item_attribute' }),
      'first_strike',
    )
    await user.click(screen.getByRole('button', { name: 'Remove CAC (green sticker)' }))
    expect(screen.getByText('First Strike')).toBeVisible()
    await user.click(screen.getByRole('button', { name: /save/i }))

    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(12, {
        attributes: ['first_strike'],
        version: 3,
        base: { attributes: ['cac'] },
      }),
    )
  })

  describe('read from a serial typed here', () => {
    const RADAR = 'A12344321B'
    const radarHeld = {
      code: 'radar',
      label: 'Radar Serial',
      group: 'serial',
      source: 'derived',
      derived_by: 'serial_pattern',
    }
    const note = { item_kind: 'currency', serial_number: null, attributes: [] }

    // The preview runs Save's rules: a radar serial earns Radar there.
    beforeEach(() => {
      api.updateInventoryItem.mockResolvedValue({})
      api.previewItem.mockImplementation(async (id, { changes }) => ({
        ...item,
        version: 3,
        ...note,
        serial_number: changes.serial_number ?? null,
        attributes: changes.serial_number === RADAR ? [radarHeld] : [],
      }))
    })

    const typeSerial = (user) =>
      user.type(screen.getByRole('textbox', { name: 'Serial number' }), RADAR)
    const save = async (user) => {
      await user.click(screen.getByRole('button', { name: /save/i }))
      await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
      return api.updateInventoryItem.mock.calls[0][1]
    }
    // The chip, not the picker's option of the same name. Waited for: it
    // comes with the preview, asked a moment after the last keystroke.
    const radarChip = () =>
      screen.findByRole('button', { name: 'Remove Radar Serial' }, { timeout: 3000 })

    it('shows the attribute before saving, marked as read, and leaves it to Save', async () => {
      const user = userEvent.setup()
      await open(note)
      await typeSerial(user)

      expect(await radarChip()).toBeVisible()
      expect(screen.getByTitle('Read from the serial number')).toHaveTextContent('read')
      // Untouched, the attributes are not sent: Save reads the same set.
      expect(await save(user)).not.toHaveProperty('attributes')
    })

    it('sends it with an attribute chosen after it was read', async () => {
      const user = userEvent.setup()
      await open(note)
      await typeSerial(user)
      await radarChip()
      await user.selectOptions(
        screen.getByRole('combobox', { name: 'item_attribute' }),
        'no_motto',
      )

      expect((await save(user)).attributes).toEqual(['radar', 'no_motto'])
    })

    it('adds it to attributes chosen before the serial was typed', async () => {
      const user = userEvent.setup()
      await open(note)
      await user.selectOptions(
        screen.getByRole('combobox', { name: 'item_attribute' }),
        'no_motto',
      )
      await typeSerial(user)

      expect(await radarChip()).toBeVisible()
      expect((await save(user)).attributes).toEqual(['no_motto', 'radar'])
    })

    it('keeps it off once the person takes it off', async () => {
      const user = userEvent.setup()
      await open(note)
      await typeSerial(user)
      const remove = await radarChip()
      const asked = api.previewItem.mock.calls.length
      await user.click(remove)
      // The preview asked again, answering the same serial, does not put it back.
      await waitFor(() =>
        expect(api.previewItem.mock.calls.length).toBeGreaterThan(asked),
      )
      await waitFor(() =>
        expect(api.previewItem.mock.results.at(-1).value).resolves.toBeTruthy(),
      )

      expect(screen.queryByRole('button', { name: 'Remove Radar Serial' })).toBeNull()
      expect((await save(user)).attributes).toEqual([])
    })
  })

  it('offers nothing until the vocabulary has loaded', async () => {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      item_kind: 'coin',
      attributes: [],
    })
    renderWithProviders(<ItemEditForm itemId={12} />, { reference: emptyReference() })
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('combobox', { name: 'item_attribute' })).toBeNull()
    expect(screen.queryByRole('textbox', { name: 'item_attribute' })).toBeNull()
  })

  it("adds a value by its label and a chosen group, marked for this item's kind, and keeps it selected", async () => {
    const user = userEvent.setup()
    sharedApi.addReferenceValue.mockResolvedValue({})
    await open({ item_kind: 'coin', attributes: [] })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'item_attribute' }),
      '__add__',
    )
    await user.type(screen.getByPlaceholderText('label'), 'Gold Toned')
    // Add pressed before a group is chosen says so and sends nothing.
    await user.click(screen.getByRole('button', { name: 'Add' }))
    expect(sharedApi.addReferenceValue).not.toHaveBeenCalled()
    expect(screen.getByText('Choose a group first.')).toBeInTheDocument()
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'group' }),
      'verification',
    )
    await user.click(screen.getByRole('button', { name: 'Add' }))

    // extra columns nested under `extra` -- ReferenceValueCreate has no
    // top-level applies_to/attribute_group field (backend/app/schemas.py).
    expect(sharedApi.addReferenceValue).toHaveBeenCalledWith('item_attribute', {
      code: 'gold_toned',
      label: 'Gold Toned',
      extra: { applies_to: 'coin', attribute_group: 'verification' },
    })
    // Selected immediately: the new value does not vanish just because the
    // vocabulary that would otherwise offer it has not refetched yet.
    expect(screen.getByText('gold_toned')).toBeVisible()
    expect(
      screen.getByRole('button', { name: 'Remove gold_toned' }),
    ).toBeInTheDocument()
  })
})

describe('Photographs panel', () => {
  it("mounts in the editor, loading the item's own photographs", async () => {
    // The wiring itself, asserted the same way the errors panel's is: the
    // call `PhotosPanel` makes on mount is what proves the editor still
    // renders it. Without it, deleting the <PhotosPanel .../> line would
    // leave the whole suite green.
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    // The panel's own effect is awaited before the call is asserted.
    // `findByDisplayValue` above only waits for the FORM to load; the panel
    // is a child with its own effect, which may not have run yet.
    expect(
      await screen.findByRole('heading', { name: 'Photographs' }),
    ).toBeInTheDocument()
    expect(api.listItemImages).toHaveBeenCalledWith(12)
  })
})

describe('Errors panel', () => {
  it("mounts beside Attributes, loading the item's own errors", async () => {
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    // Panel first, call second -- see the note in the Photographs test.
    expect(await screen.findByRole('button', { name: 'Add error' })).toBeInTheDocument()
    expect(api.getItemErrors).toHaveBeenCalledWith(12)
  })

  it("passes the item's kind through, so the picker offers only that kind's errors", async () => {
    const vocabularies = emptyReference({
      tables: {
        error_type: [
          {
            code: 'off_center_coin',
            label: 'Off Center',
            source: 'seeded',
            aliases: [],
            extra: { applies_to: 'coin' },
          },
          {
            code: 'inverted_overprint',
            label: 'Inverted Overprint',
            source: 'seeded',
            aliases: [],
            extra: { applies_to: 'currency' },
          },
        ],
      },
    })
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: 'coin' })
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')

    // findBy, not getBy: the item having loaded says nothing about the errors.
    // The form reads them in a request of their own and shows "Loading..." in
    // place of the panel until that one resolves.
    const options = within(
      await screen.findByRole('combobox', { name: 'error_type' }),
    ).getAllByRole('option')
    const labels = options.map((o) => o.textContent)
    expect(labels).toContain('Off Center')
    expect(labels).not.toContain('Inverted Overprint')
  })
})

describe('ItemEditForm: changes to filed photographs wait for Save', () => {
  const roles = emptyReference({
    tables: {
      image_role: [
        { code: 'obverse', label: 'Obverse', source: 'seeded', extra: {} },
        { code: 'reverse', label: 'Reverse', source: 'seeded', extra: {} },
      ],
    },
  })
  const photo = (overrides) => ({
    link_id: 1,
    inventory_item_id: 12,
    item_code: 'C-012',
    image_id: 1,
    image_role: 'obverse',
    is_primary: false,
    sort_order: 0,
    captured_at: null,
    thumbnail_url: '/thumb/1',
    image_url: '/img/1',
    ...overrides,
  })

  async function open(extra = {}) {
    const onSaved = vi.fn()
    api.getInventoryItem.mockResolvedValue({ ...item, ...extra })
    api.listItemImages.mockResolvedValue([
      photo({ link_id: 1, image_id: 10, is_primary: true }),
      photo({ link_id: 2, image_id: 20, image_role: null, sort_order: 1 }),
    ])
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />,
      { reference: roles },
    )
    await screen.findByDisplayValue('Mercury Dime')
    await screen.findByRole('button', { name: 'Remove (photo 10)' })
    return onSaved
  }

  it('holds a new role, a new primary and a removal, then applies them on Save', async () => {
    const user = userEvent.setup()
    api.updateImageLink.mockResolvedValue({})
    api.detachImage.mockResolvedValue(null)
    const onSaved = await open()
    const save = screen.getByRole('button', { name: 'Save' })

    const pickers = screen.getAllByRole('combobox', { name: 'image_role' })
    await user.selectOptions(pickers[1], 'reverse')
    await user.click(screen.getByRole('button', { name: 'Make primary (photo 20)' }))
    await user.click(screen.getByRole('button', { name: 'Remove (photo 10)' }))

    expect(api.updateImageLink).not.toHaveBeenCalled()
    expect(api.detachImage).not.toHaveBeenCalled()
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() => expect(api.detachImage).toHaveBeenCalled())
    expect(api.updateImageLink).toHaveBeenCalledWith(2, {
      imageRole: 'reverse',
      isPrimary: true,
      acknowledgeForSale: false,
    })
    expect(api.detachImage).toHaveBeenCalledWith(1, { acknowledgeForSale: false })
    // The new primary first: removing the old one then leaves nothing to fill.
    expect(api.updateImageLink.mock.invocationCallOrder[0]).toBeLessThan(
      api.detachImage.mock.invocationCallOrder[0],
    )
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
  })

  it('moves a photograph to another item on Save, after the role changes', async () => {
    const user = userEvent.setup()
    api.updateImageLink.mockResolvedValue({})
    api.moveImageLink.mockResolvedValue({})
    api.detachImage.mockResolvedValue(null)
    api.searchInventory.mockImplementation((view) =>
      Promise.resolve({
        rows:
          view === 'currency'
            ? [{ id: 99, item_code: 'CC-000099', description: 'x' }]
            : [],
        total: 1,
      }),
    )
    const onSaved = await open()
    const pickers = screen.getAllByRole('combobox', { name: 'image_role' })
    await user.selectOptions(pickers[1], 'reverse')
    await user.click(screen.getByRole('button', { name: 'Move (photo 10)' }))
    await user.type(screen.getByRole('textbox', { name: 'Item code' }), 'CC-000099')
    await user.click(screen.getByRole('button', { name: 'Find' }))
    await user.click(await screen.findByRole('button', { name: /CC-000099/ }))
    expect(api.moveImageLink).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.moveImageLink).toHaveBeenCalledWith(1, {
        inventoryItemId: 99,
        acknowledgeForSale: false,
      }),
    )
    expect(api.updateImageLink.mock.invocationCallOrder[0]).toBeLessThan(
      api.moveImageLink.mock.invocationCallOrder[0],
    )
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
  })

  it('keeps a change that could not be applied, with its reason', async () => {
    const user = userEvent.setup()
    api.updateImageLink.mockRejectedValue(new Error('Unknown image_role'))
    const onSaved = await open()
    const pickers = screen.getAllByRole('combobox', { name: 'image_role' })
    await user.selectOptions(pickers[1], 'reverse')

    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findAllByText(/Unknown image_role/)).not.toHaveLength(0)
    expect(screen.getByText(/not saved yet/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('keeps a change made while Save runs, for the next Save', async () => {
    const user = userEvent.setup()
    let answer
    api.updateImageLink.mockReturnValue(
      new Promise((resolve) => {
        answer = resolve
      }),
    )
    api.detachImage.mockResolvedValue(null)
    const onSaved = await open()
    const pickers = screen.getAllByRole('combobox', { name: 'image_role' })
    await user.selectOptions(pickers[1], 'reverse')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateImageLink).toHaveBeenCalled())
    expect(screen.getByRole('button', { name: /^Sav/ })).toBeDisabled()

    // While the role change is out, a removal.
    await user.click(screen.getByRole('button', { name: 'Remove (photo 10)' }))
    await act(async () => answer({}))

    // Not closed over the removal, which is still held.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    )
    expect(onSaved).not.toHaveBeenCalled()
    expect(api.detachImage).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.detachImage).toHaveBeenCalledWith(1, { acknowledgeForSale: false }),
    )
    // The role change applied is not sent twice.
    expect(api.updateImageLink).toHaveBeenCalledTimes(1)
  })

  it("applies them for an item for sale under the form's acknowledgement", async () => {
    const user = userEvent.setup()
    api.detachImage.mockResolvedValue(null)
    await open({
      sale_state: [{ kind: 'listing', id: 3, text: 'listing #3 at 189.00' }],
    })
    await user.click(screen.getByRole('button', { name: 'Remove (photo 10)' }))
    await expectSaveRefused(TICK_FIRST)

    await user.click(screen.getByRole('checkbox', { name: 'Change it anyway' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.detachImage).toHaveBeenCalledWith(1, { acknowledgeForSale: true }),
    )
  })
})

describe('ItemEditForm: errors wait for Save', () => {
  const COIN = { ...item, item_kind: 'coin', version: 3 }
  const vocabularies = emptyReference({
    tables: {
      error_type: [
        {
          code: 'off_center_coin',
          label: 'Off Center',
          source: 'seeded',
          aliases: [],
          extra: { applies_to: 'coin' },
        },
        {
          code: 'die_crack',
          label: 'Die Crack',
          source: 'seeded',
          aliases: [],
          extra: { applies_to: 'coin' },
        },
      ],
    },
  })

  async function open(props = {}) {
    const onSaved = vi.fn()
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} {...props} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
    await screen.findByRole('combobox', { name: 'error_type' })
    return onSaved
  }

  it('holds an added error until Save, then records the set', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(COIN)
    api.setItemErrors.mockResolvedValue({})
    const onSaved = await open()
    const save = screen.getByRole('button', { name: 'Save' })
    await expectSaveRefused(NOTHING_TO_SAVE)

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'off_center_coin',
    )
    await user.type(
      screen.getByRole('textbox', { name: 'details for the error being added' }),
      '10%',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))

    expect(api.setItemErrors).not.toHaveBeenCalled()
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() =>
      expect(api.setItemErrors).toHaveBeenCalledWith(
        12,
        [{ error_type: 'off_center_coin', details: '10%' }],
        { acknowledgeForSale: false, base: [] },
      ),
    )
    expect(api.updateInventoryItem).not.toHaveBeenCalled()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
  })

  it('holds a removal and an edited note until Save', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(COIN)
    api.getItemErrors.mockResolvedValue({
      inventory_item_id: 12,
      errors: [
        { error_type: 'off_center_coin', details: '5%' },
        { error_type: 'die_crack', details: null },
      ],
    })
    api.setItemErrors.mockResolvedValue({})
    await open()

    await user.click(screen.getByRole('button', { name: 'Remove Die Crack' }))
    const note = screen.getByRole('textbox', { name: 'Off Center details' })
    await user.clear(note)
    await user.tab()

    expect(api.setItemErrors).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(api.setItemErrors).toHaveBeenCalledWith(
        12,
        [{ error_type: 'off_center_coin', details: null }],
        {
          acknowledgeForSale: false,
          base: [
            { error_type: 'off_center_coin', details: '5%' },
            { error_type: 'die_crack', details: null },
          ],
        },
      ),
    )
  })

  it('has nothing to save when an edit puts the set back as it was', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(COIN)
    await open()
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'die_crack',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))
    await user.click(screen.getByRole('button', { name: 'Remove Die Crack' }))
    await expectSaveRefused(NOTHING_TO_SAVE)
  })

  it('keeps errors that could not be recorded, with the reason', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(COIN)
    api.setItemErrors.mockRejectedValue(new Error('Unknown error_type'))
    const onSaved = await open()
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'die_crack',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))

    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(
      await screen.findByText(/errors were not recorded: Unknown error_type/i),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove Die Crack' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('reads the errors again when someone else changed them, so the next save can be made', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(COIN)
    api.getItemErrors
      .mockResolvedValueOnce({ inventory_item_id: 12, errors: [] })
      .mockResolvedValue({
        inventory_item_id: 12,
        errors: [{ error_type: 'die_crack', details: 'rim' }],
      })
    api.setItemErrors
      .mockRejectedValueOnce(
        Object.assign(new Error('The errors on C-012 were changed by someone else.'), {
          status: 409,
        }),
      )
      .mockResolvedValue({})
    await open()
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'off_center_coin',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText(/changed by someone else/)).toBeInTheDocument()
    // The set as it now stands, to work from.
    expect(await screen.findByDisplayValue('rim')).toBeInTheDocument()
    expect(api.getItemErrors).toHaveBeenCalledTimes(2)

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'off_center_coin',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.setItemErrors).toHaveBeenCalledTimes(2))
    expect(api.setItemErrors.mock.calls[1][2].base).toEqual([
      { error_type: 'die_crack', details: 'rim' },
    ])
  })

  it("records errors for an item for sale under the form's own acknowledgement", async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({
      ...COIN,
      sale_state: [{ kind: 'listing', id: 3, text: 'listing #3 at 189.00' }],
    })
    api.setItemErrors.mockResolvedValue({})
    await open()
    // One notice: the panel does not ask separately.
    expect(
      screen.queryByRole('checkbox', { name: 'Record it anyway' }),
    ).not.toBeInTheDocument()
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'error_type' }),
      'die_crack',
    )
    await user.click(screen.getByRole('button', { name: 'Add error' }))
    await expectSaveRefused(TICK_FIRST)

    await user.click(screen.getByRole('checkbox', { name: 'Change it anyway' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(api.setItemErrors).toHaveBeenCalledWith(
        12,
        [{ error_type: 'die_crack', details: null }],
        { acknowledgeForSale: true, base: [] },
      ),
    )
  })

  it('offers no editing when the errors could not be read', async () => {
    api.getInventoryItem.mockResolvedValue(COIN)
    api.getItemErrors.mockRejectedValue(new Error('Server unavailable'))
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
    // A set edited from nothing would replace, on Save, the one never seen.
    expect(
      await screen.findByText(/errors could not be read: Server unavailable/i),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add error' })).not.toBeInTheDocument()
  })
})

// The form's for-sale notice, found by the action on its checkbox: "Change it
// anyway" is this form's own wording. The errors panel shows no notice of its
// own here -- the form hands it no sale state.
function formForSaleNotice() {
  return screen
    .getAllByRole('alert')
    .find((el) => within(el).queryByRole('checkbox', { name: 'Change it anyway' }))
}

describe('An item for sale', () => {
  const forSale = {
    ...item,
    version: 4,
    sale_state: [{ kind: 'listing', id: 3, text: 'listing #3 at 189.00' }],
  }

  it('says so, and saves only once the change is confirmed', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue(forSale)
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} />)
    await screen.findByDisplayValue('Mercury Dime')

    expect(formForSaleNotice()).toHaveTextContent(
      'This item is for sale: listing #3 at 189.00.',
    )
    const description = screen.getByDisplayValue('Mercury Dime')
    await user.clear(description)
    await user.type(description, 'Winged Liberty dime')
    const save = screen.getByRole('button', { name: /save/i })
    // Live, and pressed without the tick it says what is needed.
    await expectSaveRefused(TICK_FIRST)
    expect(screen.getByText(TICK_FIRST)).toHaveTextContent('"Change it anyway"')

    await user.click(screen.getByRole('checkbox', { name: 'Change it anyway' }))
    await user.click(save)
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(12, {
        description: 'Winged Liberty dime',
        version: 4,
        base: { description: 'Mercury Dime' },
        acknowledge_for_sale: true,
      }),
    )
  })

  it('warns that a new status ends the offer before it is confirmed', async () => {
    // Warn, and end the offer once the change is accepted -- the server does
    // the ending.
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...forSale, status: 'received' })
    render(<ItemEditForm itemId={12} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByText(/saving ends its offer/)).toBeNull()

    await user.clear(screen.getByLabelText('item_status'))
    await user.type(screen.getByLabelText('item_status'), 'missing')
    expect(screen.getByText(/saving ends its offer/)).toBeInTheDocument()
    expect(
      screen.getByRole('checkbox', { name: 'Change the status and end the offer' }),
    ).toBeInTheDocument()
  })

  // Offering the item from the panel makes it for sale, and the server then
  // refuses any save that does not acknowledge that. Nothing on this form
  // could explain such a refusal, so the form reads the item again.
  it('asks for a change to be acknowledged after the panel offers the item', async () => {
    const user = userEvent.setup()
    const notYet = { ...item, version: 4, sale_state: [] }
    api.getInventoryItem.mockResolvedValueOnce(notYet).mockResolvedValue({
      ...forSale,
      version: 5,
      sale_state: [{ kind: 'listing', id: 14, text: 'listing #14 at 19.00' }],
    })
    api.listListings.mockResolvedValue([])
    api.listSalesVenues.mockResolvedValue([
      { code: 'store', name: 'Web store', is_own_store: true, is_active: true },
    ])
    api.createOffers.mockResolvedValue({ listings: [{ id: 14 }] })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} />)

    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('alert')).toBeNull()

    await user.click(await screen.findByRole('button', { name: 'Offer for sale...' }))
    await screen.findByRole('option', { name: 'Web store' })
    await user.selectOptions(screen.getByLabelText('Platform'), 'store')
    await user.type(screen.getByLabelText('Price for C-012'), '19.00')
    await user.click(screen.getByRole('button', { name: 'Offer 1 for sale' }))

    // Read again, so the form knows the item is spoken for now.
    await screen.findByRole('checkbox', { name: 'Change it anyway' })
    expect(formForSaleNotice()).toHaveTextContent(
      'This item is for sale: listing #14 at 19.00.',
    )
    expect(api.getInventoryItem).toHaveBeenCalledTimes(2)

    const description = screen.getByDisplayValue('Mercury Dime')
    await user.clear(description)
    await user.type(description, 'Winged Liberty dime')
    await user.click(screen.getByRole('checkbox', { name: 'Change it anyway' }))
    await user.click(screen.getByRole('button', { name: /save/i }))

    // The version from the fresh read, and the acknowledgement the server
    // requires. Without the reload this save is a refusal the owner cannot
    // account for.
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(12, {
        description: 'Winged Liberty dime',
        version: 5,
        base: { description: 'Mercury Dime' },
        acknowledge_for_sale: true,
      }),
    )
  })

  it('asks nothing for an item that is not for sale', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...item, version: 4, sale_state: [] })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} />)
    const description = await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('alert')).toBeNull()
    await user.type(description, '!')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(12, {
        description: 'Mercury Dime!',
        version: 4,
        base: { description: 'Mercury Dime' },
      }),
    )
  })

  it('lists each sale as it was sold', async () => {
    api.getInventoryItem.mockResolvedValue(item)
    api.getItemSales.mockResolvedValue([
      {
        order_id: 9,
        status: 'shipped',
        placed_at: '2026-09-17T10:00:00Z',
        customer_name: 'Ada',
        quantity: 1,
        unit_price: '189.00',
        snapshot: { item: { source_title: '1881-S Morgan', grade_display: 'MS64' } },
      },
    ])
    render(<ItemEditForm itemId={12} />)
    expect(await screen.findByRole('heading', { name: 'Sales' })).toBeVisible()
    expect(api.getItemSales).toHaveBeenCalledWith(12)
    expect(
      screen.getByText(
        new RegExp(
          `Order #9, ${date('2026-09-17T10:00:00Z')}, shipped: 1 at 189.00 to Ada`,
        ),
      ),
    ).toBeVisible()
    expect(screen.getByText(/sold as 1881-S Morgan, MS64/)).toBeVisible()
  })

  it('shows the item history and reads it again after a save', async () => {
    const user = userEvent.setup()
    const saved = { ...item, version: 5, sale_state: [], description: 'Mercury Dime!' }
    api.getInventoryItem
      .mockResolvedValueOnce({ ...item, version: 4, sale_state: [] })
      .mockResolvedValue(saved)
    api.updateInventoryItem.mockResolvedValue(saved)
    render(<ItemEditForm itemId={12} />)
    expect(await screen.findByRole('heading', { name: 'History' })).toBeVisible()
    // The panel asks in an effect after it renders, so wait for the call.
    await waitFor(() => expect(api.getItemHistory).toHaveBeenCalledWith(12))
    expect(api.getItemHistory).toHaveBeenCalledTimes(1)

    await user.type(screen.getByDisplayValue('Mercury Dime'), '!')
    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() => expect(api.getItemHistory).toHaveBeenCalledTimes(2))
  })

  // A lot line's `quantity` and `unit_price` describe the whole group, so
  // showing them here would credit each coin with the lot's whole price.
  it('shows a sale made inside a lot as this coin’s own share', async () => {
    api.getInventoryItem.mockResolvedValue(item)
    api.getItemSales.mockResolvedValue([
      {
        order_id: 9,
        status: 'shipped',
        placed_at: '2026-09-17T10:00:00Z',
        customer_name: 'Ada',
        quantity: 1,
        unit_price: '1000.00',
        sales_lot_id: 7,
        share_amount: '200.00',
        snapshot: { lot: { title: 'Three Morgans' } },
      },
    ])
    render(<ItemEditForm itemId={12} />)
    expect(await screen.findByRole('heading', { name: 'Sales' })).toBeVisible()
    expect(
      screen.getByText(
        new RegExp(
          `Order #9, ${date('2026-09-17T10:00:00Z')}, shipped: 200.00 of lot #7 to Ada`,
        ),
      ),
    ).toBeVisible()
    // The lot's own price must not appear against one coin.
    expect(screen.queryByText(/1000\.00/)).toBeNull()
  })

  // Beside the sale history: where the item has been offered, and the place
  // an offer is started from without leaving the editor.
  it('shows the item its offers, ended ones included', async () => {
    api.listListings.mockResolvedValue([
      {
        id: 14,
        item_id: 12,
        item_code: 'C-012',
        item_title: 'Mercury Dime',
        venue: 'ebay',
        venue_name: 'eBay',
        format: 'fixed_price',
        status: 'active',
        price: '42.00',
        currency: 'USD',
        quantity_available: 1,
        title: 'Mercury Dime',
        description: '',
        external_id: null,
        external_url: null,
        listed_at: '2026-09-17T12:00:00Z',
        ended_at: null,
        paused_by_listing_id: null,
        cost_basis: '20.00',
        version: 1,
      },
    ])
    render(<ItemEditForm itemId={12} />)

    // Waited for the row, not for the heading: the panel shows its heading
    // while it is still loading, so finding that proves nothing arrived.
    expect(await screen.findByText('42.00 USD')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Offers' })).toBeVisible()
    expect(api.listListings).toHaveBeenCalledWith({ item_id: 12, status: 'all' })
  })
})

describe('ItemEditForm: the listing web address', () => {
  const LISTING = 'https://www.hibid.com/lot/900000001/1898-morgan-dollar'

  it('links the listing it was bought from', async () => {
    api.getInventoryItem.mockResolvedValue({ ...item, listing_url: LISTING })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const link = await screen.findByRole('link', { name: 'Listing' })
    expect(link).toHaveAttribute('href', LISTING)
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByRole('textbox', { name: /listing web address/i })).toHaveValue(
      LISTING,
    )
  })

  it('offers no link for an address that is not a web address', async () => {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      listing_url: 'javascript:alert(1)',
    })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    expect(screen.queryByRole('link', { name: 'Listing' })).toBeNull()
  })

  it('saves a new one', async () => {
    const user = userEvent.setup()
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.type(
      screen.getByRole('textbox', { name: /listing web address/i }),
      LISTING,
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      listing_url: LISTING,
    })
  })
})

describe('ItemEditForm: where it is kept', () => {
  const LOCATIONS = [
    { id: 3, label: 'Bank box 101', kind: 'safe_deposit_box' },
    { id: 4, label: 'Home safe', kind: 'safe' },
  ]

  it('shows where it is, and moves it', async () => {
    const user = userEvent.setup()
    api.listStorageLocations.mockResolvedValue(LOCATIONS)
    api.getInventoryItem.mockResolvedValue({ ...item, storage_location_id: 3 })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const where = await screen.findByRole('combobox', { name: /storage location/i })
    await waitFor(() => expect(where).toHaveValue('3'))

    await user.selectOptions(where, '4')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      storage_location_id: 4,
    })
  })

  it('can say it is no longer recorded', async () => {
    const user = userEvent.setup()
    api.listStorageLocations.mockResolvedValue(LOCATIONS)
    api.getInventoryItem.mockResolvedValue({ ...item, storage_location_id: 3 })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    const where = await screen.findByRole('combobox', { name: /storage location/i })
    await waitFor(() => expect(where).toHaveValue('3'))

    await user.selectOptions(where, '')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      storage_location_id: null,
    })
  })
})

describe('ItemEditForm: a note is identified first', () => {
  it("shows a note's series, serial and plates right after its kind", async () => {
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: 'currency' })
    const { container } = render(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
    )
    await screen.findByDisplayValue('Mercury Dime')
    const order = [...container.querySelectorAll('[data-help]')].map((e) =>
      e.getAttribute('data-help'),
    )
    const at = (key) => order.indexOf(key)
    const facts = [
      'item_kind',
      'series_year',
      'series_letter',
      'serial_number',
      'face_plate_number',
      'back_plate_number',
      'printing_facility',
      'note_type',
    ]
    expect(
      facts.map(at).every((i, n, all) => i >= 0 && (n === 0 || i > all[n - 1])),
    ).toBe(true)
    // Well above the panels, which would otherwise push them off the bottom.
    expect(at('back_plate_number')).toBeLessThan(at('grade'))
    expect(at('back_plate_number')).toBeLessThan(at('errors'))
  })
})

describe("ItemEditForm: a National Bank Note's bank", () => {
  const BANK = ['Charter number', 'Bank name', 'Bank town']

  it('is asked of a National and saved with it', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({
      ...item,
      item_kind: 'currency',
      note_type: 'national_bank_note',
      charter_number: null,
      bank_name: null,
      bank_town: null,
    })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    for (const label of BANK) expect(screen.getByLabelText(label)).toBeInTheDocument()

    await user.type(screen.getByLabelText('Charter number'), '1234')
    await user.type(screen.getByLabelText('Bank name'), 'The First NB')
    await user.type(screen.getByLabelText('Bank town'), 'Adairville, Kentucky')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      bank_name: 'The First NB',
      bank_town: 'Adairville, Kentucky',
    })
    expect(Number(api.updateInventoryItem.mock.calls[0][1].charter_number)).toBe(1234)
  })

  it('is not asked of any other note, nor of a coin', async () => {
    for (const fields of [
      { item_kind: 'currency', note_type: 'frn' },
      { item_kind: 'currency', note_type: null },
      { item_kind: 'coin' },
    ]) {
      api.getInventoryItem.mockResolvedValue({ ...item, ...fields })
      const { unmount } = render(
        <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      )
      await screen.findByDisplayValue('Mercury Dime')
      for (const label of BANK) expect(screen.queryByLabelText(label)).toBeNull()
      unmount()
    }
  })
})

describe('ItemEditForm: the bank appears as the note is retyped', () => {
  const entry = (code, label) => ({ code, label, source: 'seeded', extra: {} })
  const vocabularies = emptyReference({
    tables: {
      note_type: [
        entry('frn', 'Federal Reserve Note'),
        entry('national_bank_note', 'National Bank Note'),
        entry('frbn', 'Federal Reserve Bank Note'),
      ],
      seal_color: [entry('green', 'Green Seal'), entry('brown', 'Brown Seal')],
    },
  })

  async function open(fields) {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      item_kind: 'currency',
      note_type: null,
      seal_color: null,
      charter_number: null,
      bank_name: null,
      bank_town: null,
      ...fields,
    })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: vocabularies,
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  it('asks for the charter, bank and town once the type is changed to National', async () => {
    const user = userEvent.setup()
    await open({ note_type: 'frn' })
    expect(screen.queryByLabelText('Bank name')).toBeNull()

    await user.selectOptions(screen.getByLabelText('note_type'), 'national_bank_note')
    for (const label of ['Charter number', 'Bank name', 'Bank town'])
      expect(screen.getByLabelText(label)).toBeInTheDocument()
  })

  it('asks a Federal Reserve Bank Note its bank and town, with no charter', async () => {
    const user = userEvent.setup()
    await open({ note_type: 'frn' })

    await user.selectOptions(screen.getByLabelText('note_type'), 'frbn')
    expect(screen.getByLabelText('Bank name')).toBeInTheDocument()
    expect(screen.getByLabelText('Bank town')).toBeInTheDocument()
    expect(screen.queryByLabelText('Charter number')).toBeNull()

    await user.type(
      screen.getByLabelText('Bank name'),
      'The Federal Reserve Bank of Chicago',
    )
    await user.type(screen.getByLabelText('Bank town'), 'Chicago, Illinois')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      note_type: 'frbn',
      bank_name: 'The Federal Reserve Bank of Chicago',
      bank_town: 'Chicago, Illinois',
    })
  })

  it('asks for the bank once a note of no type yet is given a brown seal', async () => {
    const user = userEvent.setup()
    await open({})
    expect(screen.queryByLabelText('Bank name')).toBeNull()

    await user.selectOptions(screen.getByLabelText('seal_color'), 'brown')
    for (const label of ['Charter number', 'Bank name', 'Bank town'])
      expect(screen.getByLabelText(label)).toBeInTheDocument()
  })

  it('does not ask a brown-seal Federal Reserve Note (a Hawaii note) for a bank', async () => {
    await open({ note_type: 'frn', seal_color: 'brown' })
    expect(screen.queryByLabelText('Bank name')).toBeNull()
  })
})

describe('ItemEditForm: photographs wait for Save', () => {
  const EBAY = 'https://i.ebayimg.com/images/g/bJgAAeSwrAtp0lb2/s-l1600.webp'

  async function holdAPhoto(user) {
    const address = await screen.findByRole('textbox', { name: /photo web address/i })
    await user.type(address, EBAY)
    await user.click(screen.getByRole('button', { name: /add from web address/i }))
  }

  it('holds an added photograph until Save, then files it', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    api.addImageFromUrl.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    const save = screen.getByRole('button', { name: 'Save' })
    await expectSaveRefused(NOTHING_TO_SAVE)

    await holdAPhoto(user)

    expect(api.addImageFromUrl).not.toHaveBeenCalled()
    expect(screen.getByText(/not saved yet/i)).toBeInTheDocument()
    expect(save).toBeEnabled()

    await user.click(save)

    await waitFor(() =>
      expect(api.addImageFromUrl).toHaveBeenCalledWith(12, EBAY, {
        imageRole: 'obverse',
        acknowledgeForSale: false,
      }),
    )
    // Nothing else changed, so no field save is sent.
    expect(api.updateInventoryItem).not.toHaveBeenCalled()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(screen.queryByText(/not saved yet/i)).toBeNull()
  })

  it('saves the fields first, then the photographs', async () => {
    const user = userEvent.setup()
    api.updateInventoryItem.mockResolvedValue({})
    api.addImageFromUrl.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.type(screen.getByRole('textbox', { name: /Description/ }), '!')
    await holdAPhoto(user)

    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.addImageFromUrl).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.invocationCallOrder[0]).toBeLessThan(
      api.addImageFromUrl.mock.invocationCallOrder[0],
    )
  })

  it('keeps a photograph that could not be added, with its reason', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    api.addImageFromUrl.mockRejectedValue(new Error('the address answered 404'))
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await holdAPhoto(user)

    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findAllByText(/the address answered 404/)).not.toHaveLength(0)
    expect(screen.getByText(/not saved yet/i)).toBeInTheDocument()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('files each held photograph with the role its own picker shows', async () => {
    // The owner's case: two photographs added, then labeled where they
    // are listed. The label beside a photograph is the one it is filed with.
    const user = userEvent.setup()
    api.uploadImage.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: emptyReference({
          tables: {
            image_role: [
              { code: 'obverse', label: 'Obverse', source: 'seeded', extra: {} },
              { code: 'reverse', label: 'Reverse', source: 'seeded', extra: {} },
            ],
          },
        }),
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    const front = new File(['a'], 'front.jpg', { type: 'image/jpeg' })
    const back = new File(['b'], 'back.jpg', { type: 'image/jpeg' })
    await user.upload(await screen.findByLabelText('Photo'), front)
    await user.upload(screen.getByLabelText('Photo'), back)
    expect(screen.getByRole('combobox', { name: 'What front.jpg shows' })).toHaveValue(
      'obverse',
    )
    expect(screen.getByRole('combobox', { name: 'What back.jpg shows' })).toHaveValue(
      'reverse',
    )
    // Swapped by hand, where each is listed.
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'What front.jpg shows' }),
      'reverse',
    )
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'What back.jpg shows' }),
      'obverse',
    )

    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.uploadImage).toHaveBeenCalledTimes(2))
    expect(
      api.uploadImage.mock.calls.map(([, file, opts]) => [file.name, opts.imageRole]),
    ).toEqual([
      ['front.jpg', 'reverse'],
      ['back.jpg', 'obverse'],
    ])
  })

  it('waits for every held photograph to say what it shows', async () => {
    const user = userEvent.setup()
    api.listItemImages.mockResolvedValue([
      {
        link_id: 1,
        inventory_item_id: 12,
        item_code: 'C-012',
        image_id: 10,
        image_role: 'obverse',
        is_primary: true,
        sort_order: 1,
        captured_at: null,
        thumbnail_url: '/t/10',
        image_url: '/i/10',
      },
      {
        link_id: 2,
        inventory_item_id: 12,
        item_code: 'C-012',
        image_id: 20,
        image_role: 'reverse',
        is_primary: false,
        sort_order: 2,
        captured_at: null,
        thumbnail_url: '/t/20',
        image_url: '/i/20',
      },
    ])
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      {
        reference: emptyReference({
          tables: {
            image_role: [
              { code: 'obverse', label: 'Obverse', source: 'seeded', extra: {} },
              { code: 'detail', label: 'Detail', source: 'seeded', extra: {} },
            ],
          },
        }),
      },
    )
    await screen.findByDisplayValue('Mercury Dime')
    await screen.findByRole('button', { name: 'Remove (photo 20)' })
    const file = new File(['c'], 'close-up.jpg', { type: 'image/jpeg' })
    await user.upload(screen.getByLabelText('Photo'), file)

    await expectSaveRefused(ROLES_FIRST)
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'What close-up.jpg shows' }),
      'detail',
    )
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.uploadImage).toHaveBeenCalled())
  })

  it('keeps a photograph added while Save runs, and files it on the next', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    let answer
    api.uploadImage.mockReturnValueOnce(
      new Promise((resolve) => {
        answer = resolve
      }),
    )
    api.uploadImage.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    const front = new File(['a'], 'front.jpg', { type: 'image/jpeg' })
    const back = new File(['b'], 'back.jpg', { type: 'image/jpeg' })
    await user.upload(await screen.findByLabelText('Photo'), front)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.uploadImage).toHaveBeenCalledTimes(1))

    // Added while the first is being filed.
    await user.upload(screen.getByLabelText('Photo'), back)
    await act(async () => answer({}))

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    )
    expect(screen.queryByRole('combobox', { name: 'What front.jpg shows' })).toBeNull()
    expect(screen.getByRole('combobox', { name: 'What back.jpg shows' })).toBeVisible()
    // Not closed: the editor would close over the photograph still held.
    expect(onSaved).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.uploadImage).toHaveBeenCalledTimes(2))
    expect(api.uploadImage.mock.calls[1][1].name).toBe('back.jpg')
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
  })

  it('discards a held photograph without filing it', async () => {
    const user = userEvent.setup()
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await holdAPhoto(user)

    await user.click(screen.getByRole('button', { name: /discard/i }))

    expect(screen.queryByText(/not saved yet/i)).toBeNull()
    await expectSaveRefused(NOTHING_TO_SAVE)
  })
})

describe('ItemEditForm: a Friedberg number waits for Save', () => {
  const NOTE = {
    item_kind: 'currency',
    friedberg_id: 9,
    friedberg_number: '9901',
    friedberg_status: 'proposed',
    friedberg_verified: false,
  }

  it('holds a confirmation until Save, then applies it', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    api.getInventoryItem.mockResolvedValue({ ...item, ...NOTE })
    api.attachFriedberg.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    const save = screen.getByRole('button', { name: 'Save' })
    await expectSaveRefused(NOTHING_TO_SAVE)

    await user.click(screen.getByRole('button', { name: /^confirm$/i }))

    expect(api.attachFriedberg).not.toHaveBeenCalled()
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() =>
      expect(api.attachFriedberg).toHaveBeenCalledWith(12, {
        friedberg_id: 9,
        status: 'confirmed',
      }),
    )
    expect(api.updateInventoryItem).not.toHaveBeenCalled()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
  })

  it('clears a held number before it saves the fields', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...item, ...NOTE })
    api.clearFriedberg.mockResolvedValue(null)
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.click(screen.getByRole('button', { name: /^clear$/i }))
    await user.type(screen.getByRole('textbox', { name: /Description/ }), '!')

    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    // The server refuses a note that stops being one while it has a number.
    expect(api.clearFriedberg.mock.invocationCallOrder[0]).toBeLessThan(
      api.updateInventoryItem.mock.invocationCallOrder[0],
    )
  })

  it('keeps a held number that could not be applied, with its reason', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    api.getInventoryItem.mockResolvedValue({ ...item, ...NOTE })
    api.attachFriedberg.mockRejectedValue(new Error('Unknown friedberg_id: 9'))
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')
    await user.click(screen.getByRole('button', { name: /^confirm$/i }))

    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findAllByText(/Unknown friedberg_id: 9/)).not.toHaveLength(0)
    expect(screen.getByText(/not saved yet/i)).toBeInTheDocument()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('will not save past a number typed and never used', async () => {
    const user = userEvent.setup()
    const onSaved = vi.fn()
    api.getInventoryItem.mockResolvedValue({ ...item, item_kind: 'currency' })
    api.updateInventoryItem.mockResolvedValue({})
    render(<ItemEditForm itemId={12} onSaved={onSaved} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    // Typed alone, and typed beside a field edit: either way Save names it
    // rather than save the rest and lose it.
    await user.type(screen.getByLabelText(/fr\. number/i), ' 1536 ')
    await expectSaveRefused(/^The Fr\. number 1536 is typed but not used/)
    await user.type(screen.getByRole('textbox', { name: /Description/ }), '!')
    await expectSaveRefused(/^The Fr\. number 1536 is typed but not used/)

    await user.clear(screen.getByLabelText(/fr\. number/i))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.attachFriedberg).not.toHaveBeenCalled()
  })

  // Suggest reads the form as it stands: a number confirmed but not yet
  // saved is the note's for the description too.
  it('asks Suggest to describe the note with the number held for Save', async () => {
    const user = userEvent.setup()
    api.getInventoryItem.mockResolvedValue({ ...item, ...NOTE })
    api.suggestDescriptionFromScreen = vi.fn().mockResolvedValue({ description: 'x' })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    await user.click(screen.getByRole('button', { name: /^confirm$/i }))
    await user.click(screen.getByRole('button', { name: 'Suggest description' }))

    expect(api.suggestDescriptionFromScreen).toHaveBeenCalledWith(12, {
      changes: {},
      friedberg: { friedberg_id: 9, status: 'confirmed' },
    })
  })

  // Above the description, with the other numbers it is written from.
  it('shows the Fr# with the catalog numbers, above the description', async () => {
    api.getInventoryItem.mockResolvedValue({ ...item, ...NOTE })
    render(<ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />)
    await screen.findByDisplayValue('Mercury Dime')

    const fr = screen.getByText('9901')
    const catalogs = screen.getByRole('button', { name: 'Add catalog number' })
    const description = screen.getByRole('textbox', { name: /Description/ })
    const follows = (a, b) =>
      Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)
    expect(follows(catalogs, fr)).toBe(true)
    expect(follows(fr, description)).toBe(true)
  })
})

describe('Storage form: Pieces from its usual count', () => {
  const form = (code, label, count) => ({
    code,
    label,
    source: 'seeded',
    extra: count ? { default_quantity: count } : {},
  })
  const vocabularies = emptyReference({
    tables: {
      storage_form: [
        form('single', 'Single', 1),
        form('roll', 'Roll', 50),
        form('tube', 'Tube', 20),
        form('bag', 'Bag', null),
      ],
    },
  })

  async function open(overrides) {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      version: 3,
      storage_form: 'single',
      piece_count: 1,
      ...overrides,
    })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: vocabularies },
    )
    await screen.findByDisplayValue('Mercury Dime')
  }

  const storage = () => screen.getByRole('combobox', { name: 'storage_form' })
  const pieces = () => screen.getByRole('spinbutton', { name: /Pieces/ })

  it('fills Pieces from the form chosen, and follows a change of form', async () => {
    const user = userEvent.setup()
    await open()

    await user.selectOptions(storage(), 'roll')
    expect(pieces()).toHaveValue(50)
    // 50 was the roll's, not typed: a tube replaces it.
    await user.selectOptions(storage(), 'tube')
    expect(pieces()).toHaveValue(20)

    await user.click(screen.getByRole('button', { name: /save/i }))
    await waitFor(() =>
      expect(api.updateInventoryItem).toHaveBeenCalledWith(
        12,
        expect.objectContaining({ storage_form: 'tube', piece_count: '20' }),
      ),
    )
  })

  it('keeps a count of its own', async () => {
    const user = userEvent.setup()
    await open({ piece_count: 40 })
    await user.selectOptions(storage(), 'roll')
    expect(pieces()).toHaveValue(40)
  })

  it('leaves Pieces alone for a form with no usual count', async () => {
    const user = userEvent.setup()
    await open()
    await user.selectOptions(storage(), 'bag')
    expect(pieces()).toHaveValue(1)
  })
})

describe('ItemEditForm: a long list is one box to type in', () => {
  const entry = (code, label) => ({ code, label, source: 'seeded', extra: {} })
  const signers = [
    entry('jones_woods', 'Jones / Woods'),
    entry('woods_mellon', 'Woods / Mellon'),
    ...Array.from({ length: 10 }, (_, n) => entry(`pair_${n}`, `Pair ${n}`)),
  ]

  async function open() {
    api.getInventoryItem.mockResolvedValue({
      ...item,
      item_kind: 'currency',
      signature_combination: null,
    })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
      { reference: emptyReference({ tables: { signature_combination: signers } }) },
    )
    await screen.findByDisplayValue('Mercury Dime')
    return screen.getByRole('combobox', { name: 'signature_combination' })
  }

  it('takes the signers a few letters highlight on Tab, and saves them', async () => {
    const user = userEvent.setup()
    const box = await open()
    expect(box.tagName).toBe('INPUT')

    await user.click(box)
    await user.keyboard('jon')
    await user.tab()
    expect(box).toHaveValue('Jones / Woods')

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      signature_combination: 'jones_woods',
    })
  })

  it('does not save the item on Enter in the box', async () => {
    const user = userEvent.setup()
    const box = await open()
    await user.type(box, 'mel{Enter}')
    expect(box).toHaveValue('Woods / Mellon')
    await user.keyboard('{Enter}')
    expect(api.updateInventoryItem).not.toHaveBeenCalled()
  })
})

describe('ItemEditForm: the Store section', () => {
  async function open(extra = {}) {
    api.getInventoryItem.mockResolvedValue({ ...item, ...extra })
    api.updateInventoryItem.mockResolvedValue({})
    renderWithProviders(
      <ItemEditForm itemId={12} onSaved={vi.fn()} onClose={vi.fn()} />,
    )
    await screen.findByDisplayValue('Mercury Dime')
    return screen.getByRole('textbox', { name: 'Store title' })
  }

  it('shows the description the store title stands for, and copies it to change', async () => {
    const user = userEvent.setup()
    const title = await open()
    expect(title).toHaveValue('')
    expect(title).toHaveAttribute('placeholder', 'Mercury Dime')

    await user.click(title)
    expect(title).toHaveValue('Mercury Dime')
    await user.type(title, ', toned')

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      store_title: 'Mercury Dime, toned',
    })
  })

  it('leaves no change behind when passed through untouched', async () => {
    const user = userEvent.setup()
    const title = await open()
    await user.click(title)
    await user.tab()
    expect(title).toHaveValue('')
  })

  it('leaves no change behind after the preview of the copy has come back', async () => {
    const user = userEvent.setup()
    const title = await open()
    // The preview answers with the item as it would be saved: the copy
    // named as the store title.
    api.previewItem.mockResolvedValue({ ...item, store_title: 'Mercury Dime' })
    await user.click(title)
    await waitFor(() => expect(api.previewItem).toHaveBeenCalled(), { timeout: 3000 })
    await user.tab()
    expect(title).toHaveValue('')
  })

  it('saves a store title changed back to the description as none of its own', async () => {
    const user = userEvent.setup()
    const title = await open({ store_title: 'Old heading' })
    expect(title).toHaveValue('Old heading')

    await user.clear(title)
    await user.type(title, 'Mercury Dime')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({ store_title: '' })
  })

  it('saves the sales description written in its HTML view', async () => {
    const user = userEvent.setup()
    await open({ sales_description: '<p>Old</p>' })

    await user.click(screen.getByRole('button', { name: 'HTML view' }))
    const source = screen.getByRole('textbox', { name: 'Sales description HTML' })
    expect(source).toHaveValue('<p>Old</p>')
    await user.clear(source)
    await user.type(source, '<p>New</p>')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateInventoryItem).toHaveBeenCalled())
    expect(api.updateInventoryItem.mock.calls[0][1]).toMatchObject({
      sales_description: '<p>New</p>',
    })
  })
})
