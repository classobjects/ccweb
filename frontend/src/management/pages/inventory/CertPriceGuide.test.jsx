// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api', () => ({ api: { setCertPriceGuide: vi.fn() } }))

import { api } from '../../api'
import { todayLocal } from '../../../shared/format'
import CertPriceGuide from './CertPriceGuide'
import { PRICE_GUIDE, readingsToSave } from './readingKinds'

const CERTS = [
  {
    cert_number: '8123456-001',
    grading_service: 'ngc',
    price_guide: '142.50',
    price_guide_as_of: '2026-12-01',
  },
  {
    cert_number: '8123456-002',
    grading_service: 'ngc',
    price_guide: null,
    price_guide_as_of: null,
  },
]

const guide = (number) => screen.getByLabelText(`Price guide for ${number}`)
const asOf = (number) => screen.getByLabelText(`Price guide as of for ${number}`)
const saves = () => screen.getAllByRole('button', { name: 'Save price guide' })

beforeEach(() => {
  vi.resetAllMocks()
  api.setCertPriceGuide.mockResolvedValue({})
})

describe('CertPriceGuide', () => {
  it('shows each saved certificate with what was recorded', () => {
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    expect(guide('8123456-001')).toHaveValue('142.50')
    expect(asOf('8123456-001')).toHaveValue('2026-12-01')
    expect(guide('8123456-002')).toHaveValue('')
    expect(asOf('8123456-002')).toHaveValue('')
  })

  it('shows nothing for an item with no certificate', () => {
    const { container } = render(<CertPriceGuide itemId={12} certifications={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('dates a value typed into an undated row today, and saves the row', async () => {
    const user = userEvent.setup()
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    await user.type(guide('8123456-002'), '80')
    expect(asOf('8123456-002')).toHaveValue(todayLocal())

    await user.click(saves()[1])

    expect(api.setCertPriceGuide).toHaveBeenCalledWith(12, '8123456-002', {
      price_guide: '80',
      price_guide_as_of: todayLocal(),
    })
    expect(await screen.findByText('Saved')).toBeInTheDocument()
  })

  it('takes an amount as the page prints it, with its dollar sign and commas', async () => {
    const user = userEvent.setup()
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    await user.type(guide('8123456-002'), '$1,250.00')
    await user.click(saves()[1])

    expect(api.setCertPriceGuide).toHaveBeenCalledWith(
      12,
      '8123456-002',
      expect.objectContaining({ price_guide: '1250.00' }),
    )
  })

  it('clears both with nulls', async () => {
    const user = userEvent.setup()
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    await user.clear(guide('8123456-001'))
    await user.clear(asOf('8123456-001'))
    await user.click(saves()[0])

    expect(api.setCertPriceGuide).toHaveBeenCalledWith(12, '8123456-001', {
      price_guide: null,
      price_guide_as_of: null,
    })
  })

  it('refuses what is not an amount, and sends nothing', async () => {
    const user = userEvent.setup()
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    await user.type(guide('8123456-002'), '-5')
    await user.click(saves()[1])

    expect(
      screen.getByText('The price guide is an amount in dollars, such as 142.50.'),
    ).toBeInTheDocument()
    expect(api.setCertPriceGuide).not.toHaveBeenCalled()
  })

  it('says why a save was refused', async () => {
    const user = userEvent.setup()
    api.setCertPriceGuide.mockRejectedValue(new Error('No such certificate'))
    render(<CertPriceGuide itemId={12} certifications={CERTS} />)
    await user.click(saves()[0])
    expect(await screen.findByText('No such certificate')).toBeInTheDocument()
  })
})

describe('readingsToSave, for price guides', () => {
  it('names the certificate whose value is not an amount', () => {
    const pending = { '8123456-003': { price_guide: 'x', price_guide_as_of: '' } }
    expect(() => readingsToSave(PRICE_GUIDE, pending, ['8123456-003'])).toThrow(
      '8123456-003: The price guide is an amount in dollars, such as 142.50.',
    )
  })
})
