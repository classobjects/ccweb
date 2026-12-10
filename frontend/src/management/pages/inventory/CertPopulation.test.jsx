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
})
