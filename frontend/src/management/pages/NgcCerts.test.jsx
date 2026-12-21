// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api', () => ({
  api: { previewNgcCerts: vi.fn(), applyNgcCerts: vi.fn() },
}))

import { api } from '../api'
import { renderWithProviders } from '../../test/helpers'
import { uncovered } from '../../test/helpCoverage'
import NgcCerts from './NgcCerts'

const HOST = 'https://ccg-imaging-ngc-coins-production.s3.amazonaws.com/f/'

const row = (overrides) => ({
  item_id: 7,
  item_code: 'CC-000007',
  description: '1992-D Columbus dollar',
  cert_number: '9900001-001',
  cert: '9900001-001',
  found: true,
  read: '2026-12-21',
  file: 'ngc-2.json',
  ngc_description: '1992 D Columbus S$1',
  grade: 'MS 69',
  recorded_grade: 'MS69',
  grade_agrees: true,
  pop_at_grade: null,
  pop_higher: null,
  pop_as_of: null,
  new_pop_at_grade: 1634,
  new_pop_higher: 517,
  price_guide: null,
  price_guide_as_of: null,
  new_price_guide: '40.00',
  new_price_guide_text: '$40.00*',
  image_front_url: null,
  image_back_url: null,
  new_image_front_url: `${HOST}NGC9900001-001_OBV.JPG`,
  new_image_back_url: `${HOST}NGC9900001-001_REV.JPG`,
  ...overrides,
})

const PREVIEW = {
  records: 5,
  pages: 4,
  rows: [
    row(),
    row({
      item_id: 8,
      item_code: 'CC-000008',
      cert_number: '9900001002',
      cert: '9900001-002',
      grade: 'MS 68',
      grade_agrees: false,
      read: null,
      file: 'ngc-old.json',
      holders: 2,
    }),
    row({
      item_id: 9,
      item_code: 'CC-000009',
      cert_number: '9900001-003',
      cert: '9900001-003',
      found: false,
      grade: '',
      grade_agrees: null,
      new_pop_at_grade: null,
      new_pop_higher: null,
      new_price_guide: null,
      new_price_guide_text: '',
      new_image_front_url: null,
      new_image_back_url: null,
    }),
  ],
  not_in_collection: [{ cert: '9900001-004', item_code: null }],
  not_in_files: [{ cert: '9900001-005', item_code: 'CC-000010' }],
  skipped: [
    { file: 'ngc-old.json', record: 2, reason: 'the page holds no certificate' },
  ],
}

//: Saved at 03:30 UTC on 5 December: the 4th in Eastern time.
const OLD = new File(['[]'], 'ngc-old.json', {
  type: 'application/json',
  lastModified: Date.UTC(2026, 11, 5, 3, 30),
})
const NEW = new File(['[]'], 'ngc-2.json', {
  type: 'application/json',
  lastModified: Date.UTC(2026, 11, 21, 15, 0),
})

async function preview(user) {
  const view = renderWithProviders(<NgcCerts />)
  await user.upload(screen.getByLabelText('Saved cert pages'), [NEW, OLD])
  await screen.findByRole('table', { name: 'Certificates the pages match' })
  return view
}

function rowOf(code) {
  return screen.getByRole('cell', { name: new RegExp(`^${code}`) }).closest('tr')
}

beforeEach(() => {
  vi.clearAllMocks()
  api.previewNgcCerts.mockResolvedValue(PREVIEW)
})

describe('NGC certs', () => {
  it('previews the files with each reading ticked as it should start', async () => {
    const user = userEvent.setup()
    const { container } = await preview(user)
    expect(api.previewNgcCerts).toHaveBeenCalledWith([NEW, OLD])
    // The undated page's day starts on the day its file was saved.
    expect(screen.getByLabelText('Undated pages read on')).toHaveValue('2026-12-04')

    const first = rowOf('CC-000007')
    expect(within(first).getByText(/1992 D Columbus S\$1/)).toBeInTheDocument()
    expect(within(first).getByRole('checkbox', { name: /Population/ })).toBeChecked()
    expect(within(first).getByRole('checkbox', { name: /Price guide/ })).toBeChecked()
    expect(within(first).getByText('$40.00*')).toBeInTheDocument()
    expect(within(first).queryByText('Grades differ')).toBeNull()

    expect(within(rowOf('CC-000008')).getByText('Grades differ')).toBeInTheDocument()
    expect(
      within(rowOf('CC-000008')).getByText('2 items hold this certificate'),
    ).toBeInTheDocument()
    expect(within(first).queryByText(/items hold this certificate/)).toBeNull()
    const missing = rowOf('CC-000009')
    expect(within(missing).getByText('Not found at NGC')).toBeInTheDocument()
    expect(within(missing).queryByRole('checkbox')).toBeNull()

    expect(screen.getByText(/1 certificate in the files are not/)).toBeInTheDocument()
    expect(screen.getByText(/CC-000010/)).toBeInTheDocument()
    expect(screen.getByText(/1 records held no certificate/)).toBeInTheDocument()
    expect(uncovered(container)).toEqual([])
  })

  it('applies the ticked readings, an undated one on the day given', async () => {
    const user = userEvent.setup()
    api.applyNgcCerts.mockResolvedValue({
      populations: 2,
      price_guides: 2,
      images: 1,
      items: ['CC-000007', 'CC-000008'],
    })
    await preview(user)
    await user.click(
      within(rowOf('CC-000008')).getByRole('checkbox', { name: /Image addresses/ }),
    )
    const undated = screen.getByLabelText('Undated pages read on')
    await user.clear(undated)
    await user.type(undated, '2026-12-03')
    await user.click(screen.getByRole('button', { name: 'Apply 2 certificates' }))
    const sent = api.applyNgcCerts.mock.calls[0][0]
    expect(sent.changes.map((change) => [change.cert_number, change.read])).toEqual([
      ['9900001-001', '2026-12-21'],
      ['9900001002', '2026-12-03'],
    ])
    expect(sent.changes[1].images).toBeUndefined()
    expect(sent.changes[0].price_guide.price_guide).toBe('40.00')
    expect(await screen.findByText(/CC-000007, CC-000008/)).toBeInTheDocument()
  })

  it('shows the reason a file is refused', async () => {
    const user = userEvent.setup()
    api.previewNgcCerts.mockRejectedValue(new Error('ngc.json is not JSON.'))
    renderWithProviders(<NgcCerts />)
    await user.upload(screen.getByLabelText('Saved cert pages'), NEW)
    expect(await screen.findByText('ngc.json is not JSON.')).toBeInTheDocument()
  })
})
