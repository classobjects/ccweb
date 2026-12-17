// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({ api: { setCertPopulation: vi.fn() } }))

import { api } from '../../api'
import { todayLocal } from '../../../shared/format'
import CertPopulation from './CertPopulation'
import { POPULATION, readingsToSave } from './readingKinds'

const CERTS = [
  {
    cert_number: '8123456-001',
    grading_service: 'pmg',
    pop_at_grade: 7,
    pop_higher: 1206,
    pop_as_of: '2026-12-01',
  },
  {
    cert_number: '8123456-002',
    grading_service: 'pmg',
    pop_at_grade: null,
    pop_higher: null,
    pop_as_of: null,
  },
]

beforeEach(() => {
  vi.resetAllMocks()
  api.setCertPopulation.mockResolvedValue({})
})

describe('CertPopulation', () => {
  it('shows each saved certificate with what was recorded', () => {
    render(<CertPopulation itemId={12} certifications={CERTS} />)
    expect(screen.getByLabelText('At grade for 8123456-001')).toHaveValue('7')
    expect(screen.getByLabelText('Higher for 8123456-001')).toHaveValue('1206')
    expect(screen.getByLabelText('As of for 8123456-001')).toHaveValue('2026-12-01')
    expect(screen.getByLabelText('At grade for 8123456-002')).toHaveValue('')
  })

  it("links a certificate's front and back images in a new tab, and only where held", () => {
    const host = 'https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/f/'
    const withImages = [
      {
        ...CERTS[0],
        image_front_url: `${host}PMG8123456-001_REV.jpg`,
        image_back_url: `${host}PMG8123456-001_OBV.jpg`,
      },
      CERTS[1],
    ]
    render(<CertPopulation itemId={12} certifications={withImages} />)
    const front = screen.getByRole('link', { name: 'Front' })
    expect(front).toHaveAttribute('href', `${host}PMG8123456-001_REV.jpg`)
    expect(front).toHaveAttribute('target', '_blank')
    expect(front).toHaveAttribute('rel', 'noopener noreferrer')
    const back = screen.getByRole('link', { name: 'Back' })
    expect(back).toHaveAttribute('href', `${host}PMG8123456-001_OBV.jpg`)
    expect(back).toHaveAttribute('target', '_blank')
    // One pair: the second certificate holds no addresses.
    expect(screen.getAllByRole('link')).toHaveLength(2)
    expect(front.closest('tr')).toHaveTextContent('8123456-001')
  })

  it('shows nothing for an item with no certificate', () => {
    const { container } = render(<CertPopulation itemId={12} certifications={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('dates a count typed into an undated row today, and saves the row', async () => {
    const user = userEvent.setup()
    render(<CertPopulation itemId={12} certifications={CERTS} />)
    await user.type(screen.getByLabelText('At grade for 8123456-002'), '3')
    expect(screen.getByLabelText('As of for 8123456-002')).toHaveValue(todayLocal())
    await user.type(screen.getByLabelText('Higher for 8123456-002'), '40')

    await user.click(screen.getAllByRole('button', { name: 'Save population' })[1])

    expect(api.setCertPopulation).toHaveBeenCalledWith(12, '8123456-002', {
      pop_at_grade: 3,
      pop_higher: 40,
      pop_as_of: todayLocal(),
    })
    expect(await screen.findByText('Saved')).toBeInTheDocument()
  })

  it('refuses a count that is not a whole number, and sends nothing', async () => {
    const user = userEvent.setup()
    render(<CertPopulation itemId={12} certifications={CERTS} />)
    await user.type(screen.getByLabelText('Higher for 8123456-002'), '1.5')
    await user.click(screen.getAllByRole('button', { name: 'Save population' })[1])

    expect(screen.getByText('Counts are whole numbers, 0 or more.')).toBeInTheDocument()
    expect(api.setCertPopulation).not.toHaveBeenCalled()
  })

  it("shows a row for a certificate typed but not yet saved, kept for the item's Save", async () => {
    const user = userEvent.setup()
    const pendingRef = { current: {} }
    render(
      <CertPopulation
        itemId={12}
        certifications={[]}
        certNumbers={['8123456-003']}
        pendingRef={pendingRef}
      />,
    )
    expect(screen.getByText('Saved with the item')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save population' })).toBeNull()

    await user.type(screen.getByLabelText('At grade for 8123456-003'), '12')

    expect(pendingRef.current).toEqual({
      '8123456-003': { pop_at_grade: '12', pop_higher: '', pop_as_of: todayLocal() },
    })
    expect(api.setCertPopulation).not.toHaveBeenCalled()
  })

  it("keeps a saved certificate's own Save beside a new one", () => {
    render(
      <CertPopulation
        itemId={12}
        certifications={CERTS.slice(0, 1)}
        certNumbers={['8123456-001', '8123456-003']}
        pendingRef={{ current: {} }}
      />,
    )
    expect(screen.getAllByRole('button', { name: 'Save population' })).toHaveLength(1)
    expect(screen.getByLabelText('At grade for 8123456-001')).toHaveValue('7')
    expect(screen.getByLabelText('At grade for 8123456-003')).toHaveValue('')
  })

  it('asks for the certificate number when a grading service is set without one', () => {
    render(
      <CertPopulation
        itemId={12}
        certifications={[]}
        certNumbers={[]}
        gradingService="pmg"
        pendingRef={{ current: {} }}
      />,
    )
    expect(
      screen.getByText('Enter the certificate number to record its population.'),
    ).toBeInTheDocument()
  })
})

describe('readingsToSave, for populations', () => {
  it('sends the counts typed for certificates the item now has, and keeps the rest', () => {
    const pending = {
      '8123456-003': { pop_at_grade: '12', pop_higher: '', pop_as_of: '2026-12-10' },
      '8123456-004': { pop_at_grade: '', pop_higher: '', pop_as_of: '' },
      '9999999-001': { pop_at_grade: '1', pop_higher: '2', pop_as_of: '2026-12-10' },
    }
    expect(readingsToSave(POPULATION, pending, ['8123456-003', '8123456-004'])).toEqual(
      [
        [
          '8123456-003',
          { pop_at_grade: 12, pop_higher: null, pop_as_of: '2026-12-10' },
        ],
      ],
    )
  })

  it('refuses a count that is not a whole number', () => {
    expect(() =>
      readingsToSave(
        POPULATION,
        { '8123456-003': { pop_at_grade: 'x', pop_higher: '', pop_as_of: '' } },
        ['8123456-003'],
      ),
    ).toThrow('8123456-003: Counts are whole numbers, 0 or more.')
  })
})
