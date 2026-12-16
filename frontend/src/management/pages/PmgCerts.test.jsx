// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: { previewPmgCerts: vi.fn(), applyPmgCerts: vi.fn() },
}))

import { api } from '../api'
import { renderWithProviders } from '../../test/helpers'
import { uncovered } from '../../test/helpCoverage'
import PmgCerts from './PmgCerts'

const row = (overrides) => ({
  item_id: 7,
  item_code: 'CC-000007',
  description: '1929 $10 National',
  matched_by: 'cert',
  serial: 'A12345678A',
  grading_service: 'PMG',
  cert_number: '9900001-001',
  cert: '9900001-001',
  grade: '30 EPQ',
  for_sale: false,
  pop_at_grade: null,
  pop_higher: null,
  pop_as_of: null,
  new_pop_at_grade: 531,
  new_pop_higher: 6012,
  bank_name: null,
  bank_town: null,
  new_bank_name: 'The First NB',
  new_bank_town: 'Testville, Kentucky',
  new_grade: null,
  new_grade_label: null,
  new_grade_designation: null,
  ...overrides,
})

const PREVIEW = {
  pages: 4,
  rows: [
    row(),
    row({
      item_id: 8,
      item_code: 'CC-000008',
      cert_number: '9900001002',
      cert: '9900001-002',
      bank_name: 'The Old NB',
      bank_town: 'Oldtown, Ohio',
      for_sale: true,
    }),
    row({
      item_id: 9,
      item_code: 'CC-000009',
      cert_number: '9900001-003',
      cert: '9900001-003',
      bank_name: 'The First NB',
      bank_town: 'Testville, Kentucky',
    }),
  ],
  unmatched: [{ cert: '9900001-004', reason: 'No note has serial A00000004A.' }],
}

//: A note no certificate matched, found by its serial.
const BY_SERIAL = row({
  item_id: 10,
  item_code: 'CC-000010',
  matched_by: 'serial',
  serial: 'B175109',
  grading_service: null,
  cert_number: '9900001-005',
  cert: '9900001-005',
  new_grade: 'N30',
  new_grade_label: 'Very Fine 30',
  new_grade_designation: 'EPQ',
})

//: The file as the browser hands it over, saved at 03:30 UTC on 5 December:
//: the 4th in Eastern time.
const FILE = new File(['[]'], 'pmg-9900001-certs.json', {
  type: 'application/json',
  lastModified: Date.UTC(2026, 11, 5, 3, 30),
})

async function preview(user) {
  const view = renderWithProviders(<PmgCerts />)
  await user.upload(screen.getByLabelText('Saved cert pages'), FILE)
  await screen.findByRole('table', { name: 'Notes the pages match' })
  return view
}

function rowOf(code) {
  return screen.getByRole('cell', { name: new RegExp(`^${code}`) }).closest('tr')
}

beforeEach(() => {
  vi.clearAllMocks()
  api.previewPmgCerts.mockResolvedValue(PREVIEW)
})

describe('PMG certs', () => {
  it('previews the file with each change ticked as it should start', async () => {
    const user = userEvent.setup()
    const { container } = await preview(user)
    expect(api.previewPmgCerts).toHaveBeenCalledWith(FILE)
    expect(screen.getByLabelText('Population as of')).toHaveValue('2026-12-04')
    expect(screen.getByText(/9900001-004/)).toBeInTheDocument()
    expect(screen.getByText(/No note has serial A00000004A/)).toBeInTheDocument()

    const first = rowOf('CC-000007')
    expect(within(first).getByRole('checkbox', { name: /Population/ })).toBeChecked()
    expect(within(first).getByRole('checkbox', { name: /Bank and town/ })).toBeChecked()

    // A different bank: unticked, both shown.
    const second = rowOf('CC-000008')
    expect(
      within(second).getByRole('checkbox', { name: /Bank and town/ }),
    ).not.toBeChecked()
    expect(within(second).getByText(/The Old NB/)).toBeInTheDocument()
    expect(within(second).getByText(/For sale/)).toBeInTheDocument()

    // The same bank: not offered.
    const third = rowOf('CC-000009')
    expect(within(third).queryByRole('checkbox', { name: /Bank and town/ })).toBeNull()

    expect(uncovered(container)).toEqual([])
  })

  it('applies the ticked changes and says what was written', async () => {
    const user = userEvent.setup()
    api.applyPmgCerts.mockResolvedValue({
      populations: 3,
      banks: 1,
      images: 0,
      certs: 0,
      grades: 0,
      items: ['CC-000007', 'CC-000008', 'CC-000009'],
      refused: [],
    })
    await preview(user)
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    const sent = api.applyPmgCerts.mock.calls[0][0]
    expect(sent.pop_as_of).toBe('2026-12-04')
    expect(sent.acknowledge_for_sale).toBe(false)
    expect(
      sent.changes.map((change) => [change.item_id, Boolean(change.bank)]),
    ).toEqual([
      [7, true],
      [8, false],
      [9, false],
    ])
    expect(await screen.findByText(/population of 3 notes/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()

    // The same file chosen again is read again.
    await user.upload(screen.getByLabelText('Saved cert pages'), FILE)
    await screen.findByRole('table', { name: 'Notes the pages match' })
    expect(api.previewPmgCerts).toHaveBeenCalledTimes(2)
  })

  it('asks before changing the bank of a note for sale', async () => {
    const user = userEvent.setup()
    const refusal = new Error('For sale -- CC-000008: listing #3 at 189.00.')
    refusal.status = 409
    api.applyPmgCerts.mockRejectedValueOnce(refusal).mockResolvedValueOnce({
      populations: 3,
      banks: 2,
      images: 0,
      certs: 0,
      grades: 0,
      items: ['CC-000008'],
      refused: [],
    })
    await preview(user)
    await user.click(
      within(rowOf('CC-000008')).getByRole('checkbox', { name: /Bank and town/ }),
    )
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('listing #3')
    await user.click(screen.getByRole('button', { name: 'Apply anyway' }))
    expect(api.applyPmgCerts.mock.calls[1][0].acknowledge_for_sale).toBe(true)
    expect(await screen.findByText(/bank of 2 notes/)).toBeInTheDocument()
  })

  it('offers a note matched by serial its cert, and its grade unticked', async () => {
    const user = userEvent.setup()
    api.previewPmgCerts.mockResolvedValue({
      pages: 1,
      rows: [BY_SERIAL],
      unmatched: [],
    })
    const { container } = await preview(user)
    const found = rowOf('CC-000010')
    expect(within(found).getByText(/Matched by serial B175109/)).toBeInTheDocument()
    const record = within(found).getByRole('checkbox', { name: /Record PMG cert/ })
    expect(record).toBeChecked()
    expect(within(found).getByText(/grading service PMG/)).toBeInTheDocument()
    const grade = within(found).getByRole('checkbox', { name: /Grade/ })
    expect(grade).not.toBeChecked()
    expect(within(found).getByText(/Very Fine 30 EPQ/)).toBeInTheDocument()
    expect(uncovered(container)).toEqual([])

    // Without its certificate, nothing else of the note can be written.
    await user.click(record)
    expect(within(found).getByRole('checkbox', { name: /Population/ })).toBeDisabled()
    expect(within(found).getByRole('checkbox', { name: /Grade/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Apply/ })).toBeDisabled()
  })

  it('keeps each cell to one block, so a stacked card wraps its lines', async () => {
    // On a phone a cell is a flex row of its label and its content; content
    // in several pieces would sit on one line and be cut off.
    const user = userEvent.setup()
    api.previewPmgCerts.mockResolvedValue({
      pages: 1,
      rows: [BY_SERIAL],
      unmatched: [],
    })
    await preview(user)
    for (const cell of rowOf('CC-000010').querySelectorAll('td')) {
      expect([...cell.children].map((child) => child.className)).toEqual(['cell-stack'])
      expect(cell.childNodes).toHaveLength(1)
    }
  })

  it('says which notes matched by serial were left alone, and why', async () => {
    const user = userEvent.setup()
    api.previewPmgCerts.mockResolvedValue({
      pages: 1,
      rows: [BY_SERIAL],
      unmatched: [],
    })
    api.applyPmgCerts.mockResolvedValue({
      populations: 0,
      banks: 0,
      images: 0,
      certs: 0,
      grades: 0,
      items: [],
      refused: [
        {
          item_code: 'CC-000010',
          cert: '9900001-005',
          reason: 'Serial B175109 is no longer CC-000010.',
        },
      ],
    })
    await preview(user)
    await user.click(screen.getByRole('checkbox', { name: /Grade/ }))
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    expect(api.applyPmgCerts.mock.calls[0][0].changes[0].record_cert).toEqual({
      serial: 'B175109',
      grade: 'N30',
      grade_designation: 'EPQ',
    })
    expect(await screen.findByText(/Serial B175109 is no longer/)).toBeInTheDocument()
  })

  it('shows the server refusing a file that is not the saved pages', async () => {
    const user = userEvent.setup()
    api.previewPmgCerts.mockRejectedValue(new Error('The file is not JSON.'))
    renderWithProviders(<PmgCerts />)
    await user.upload(screen.getByLabelText('Saved cert pages'), FILE)
    expect(await screen.findByText('The file is not JSON.')).toBeInTheDocument()
  })

  it("offers a certificate's image addresses as links, ticked when it holds none", async () => {
    const user = userEvent.setup()
    const host = 'https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/f/'
    api.previewPmgCerts.mockResolvedValue({
      pages: 1,
      rows: [
        row({
          new_bank_name: null,
          new_bank_town: null,
          image_front_url: null,
          image_back_url: null,
          new_image_front_url: `${host}PMG9900001-001_REV.jpg`,
          new_image_back_url: `${host}PMG9900001-001_OBV.jpg`,
        }),
      ],
      unmatched: [],
    })
    api.applyPmgCerts.mockResolvedValue({
      populations: 1,
      banks: 0,
      images: 1,
      certs: 0,
      grades: 0,
      items: ['CC-000007'],
      refused: [],
    })
    const { container } = await preview(user)
    expect(
      screen.getByRole('checkbox', { name: 'Image addresses for CC-000007' }),
    ).toBeChecked()
    const front = screen.getByRole('link', { name: 'Front' })
    expect(front).toHaveAttribute('href', `${host}PMG9900001-001_REV.jpg`)
    expect(front).toHaveAttribute('target', '_blank')
    expect(front).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByRole('link', { name: 'Back' })).toHaveAttribute(
      'href',
      `${host}PMG9900001-001_OBV.jpg`,
    )
    expect(uncovered(container)).toEqual([])

    await user.click(screen.getByRole('button', { name: /Apply/ }))
    expect(api.applyPmgCerts.mock.calls[0][0].changes[0].images).toEqual({
      front_url: `${host}PMG9900001-001_REV.jpg`,
      back_url: `${host}PMG9900001-001_OBV.jpg`,
      was_front_url: null,
      was_back_url: null,
    })
    expect(await screen.findByText(/image addresses of 1 note:/)).toBeInTheDocument()
  })
})
