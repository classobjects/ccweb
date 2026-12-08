// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { uncovered } from '../../../test/helpCoverage'
import { emptyReference, renderWithProviders } from '../../../test/helpers'
import HelpScope from '../../HelpScope'
import SerialZipCodes from './SerialZipCodes'
import { withWords, zipWords } from './serialZipWords'

const DISTRICTS = [
  { code: 'B', label: 'B - New York' },
  { code: 'C', label: 'C - Philadelphia' },
  { code: 'L', label: 'L - San Francisco' },
]
const NEW_YORK = { code: '10001', place: 'New York County, NY', districts: 'B' }
const PRINCETON = { code: '08540', place: 'Mercer County, NJ', districts: 'BC' }

function show(props) {
  return renderWithProviders(
    <HelpScope>
      <SerialZipCodes
        zips={[]}
        district=""
        description=""
        onDescribe={() => {}}
        {...props}
      />
    </HelpScope>,
    { reference: emptyReference({ tables: { fed_district: DISTRICTS } }) },
  )
}

describe('the ZIP codes a serial carries', () => {
  it('shows nothing for a serial with none', () => {
    show({ zips: [] })
    expect(screen.queryByText('Serial ZIP')).toBeNull()
  })

  it('names where each lies and its districts, and the note’s own', () => {
    show({ zips: [PRINCETON], district: 'C' })
    const line = screen.getByText('08540').closest('li')
    expect(line).toHaveTextContent('Mercer County, NJ')
    expect(line).toHaveTextContent('B - New York and C - Philadelphia')
    expect(line).toHaveTextContent("the note's own district")
  })

  it('does not call another district the note’s own', () => {
    show({ zips: [NEW_YORK], district: 'L' })
    expect(screen.getByText('10001').closest('li')).not.toHaveTextContent(
      "the note's own district",
    )
  })

  it('adds the ZIP code to the description as a sentence of its own', async () => {
    const describe = vi.fn()
    show({ zips: [NEW_YORK], description: 'Gem Unc 65 2017A $1', onDescribe: describe })
    await userEvent.click(screen.getByRole('button', { name: 'Add to description' }))
    expect(describe).toHaveBeenCalledWith(
      'Gem Unc 65 2017A $1. ZIP Code 10001, New York County, NY.',
    )
  })

  it('offers no second copy of one the description already names', () => {
    show({ zips: [NEW_YORK], description: 'ZIP Code 10001, New York County, NY.' })
    expect(screen.getByRole('button', { name: 'Add to description' })).toBeDisabled()
  })

  it('has help', () => {
    const { container } = show({ zips: [NEW_YORK] })
    expect(uncovered(container).filter((line) => /serial_zips/.test(line))).toEqual([])
  })
})

describe('the words it adds', () => {
  it('start a description, or follow one, after its full stop', () => {
    expect(zipWords(NEW_YORK)).toBe('ZIP Code 10001, New York County, NY.')
    expect(withWords('', 'Z.')).toBe('Z.')
    expect(withWords('A note.', 'Z.')).toBe('A note. Z.')
    expect(withWords('A note  ', 'Z.')).toBe('A note. Z.')
  })
})
