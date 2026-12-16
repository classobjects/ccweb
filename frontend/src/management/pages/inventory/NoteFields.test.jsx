// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { uncovered } from '../../../test/helpCoverage'
import { emptyReference, renderWithProviders } from '../../../test/helpers'
import HelpScope from '../../HelpScope'
import NoteFields from './NoteFields'

// Made-up note values.
const BASE = { denomination: 'usd_note_1', series_year: '2017A', serial_number: '' }

function show(fields, setNumber = () => () => {}) {
  return renderWithProviders(
    <HelpScope>
      <NoteFields
        value={(key) => ({ ...BASE, ...fields })[key] ?? ''}
        set={() => () => {}}
        setNumber={setNumber}
        setField={() => {}}
        side={() => <span />}
      />
    </HelpScope>,
    { reference: emptyReference({ tables: {} }) },
  )
}

describe('the lookups beside the serial number', () => {
  it('opens Check serial in a new tab for a serial with eight digits', () => {
    show({ serial_number: 'F 0000 3333 A' })
    const link = screen.getByRole('link', { name: 'Check serial' })
    expect(link).toHaveAttribute(
      'href',
      'https://www.mycurrencycollection.com/reference/fancy-serial-number-checker/00003333',
    )
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link.getAttribute('title')).toContain('mycurrencycollection.com')
    expect(screen.queryByRole('link', { name: 'Star note lookup' })).toBeNull()
  })

  it('shows Star note lookup only for a star serial, with the year digits', () => {
    show({ serial_number: 'F01011010*' })
    const link = screen.getByRole('link', { name: 'Star note lookup' })
    expect(link).toHaveAttribute(
      'href',
      'https://www.mycurrencycollection.com/reference/star-notes/lookup/1/2017/F01011010*',
    )
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link.getAttribute('title')).toContain('mycurrencycollection.com')
  })

  it('shows no star lookup for a fractional note', () => {
    show({ denomination: 'usd_note_0_50', serial_number: 'F01011010*' })
    expect(screen.queryByRole('link', { name: 'Star note lookup' })).toBeNull()
  })

  it('shows neither for a serial that is not eight digits and has no star', () => {
    show({ serial_number: 'F1234A' })
    expect(screen.queryByRole('link')).toBeNull()
  })
})

describe("a National Bank Note's bank", () => {
  const BANK = ['Charter number', 'Bank name', 'Bank town']

  it('is asked of a National, each box with help', () => {
    const { container } = show({
      note_type: 'national_bank_note',
      charter_number: '1234',
      bank_name: 'The First NB',
      bank_town: 'Adairville, Kentucky',
    })
    expect(screen.getByLabelText('Charter number')).toHaveValue(1234)
    expect(screen.getByLabelText('Bank name')).toHaveValue('The First NB')
    expect(screen.getByLabelText('Bank town')).toHaveValue('Adairville, Kentucky')
    expect(uncovered(container).filter((line) => /charter|bank_/.test(line))).toEqual(
      [],
    )
  })

  it('is not asked of any other note', () => {
    for (const noteType of ['frn', 'silver_certificate', '']) {
      const { unmount } = show({ note_type: noteType })
      for (const label of BANK) expect(screen.queryByLabelText(label)).toBeNull()
      unmount()
    }
  })

  it('stays on a note of another type that still holds one, to be cleared', () => {
    show({ note_type: 'frn', bank_town: 'Adairville, Kentucky' })
    expect(screen.getByLabelText('Bank town')).toHaveValue('Adairville, Kentucky')
    // Only the box that holds something: the type asks for none of them.
    expect(screen.queryByLabelText('Charter number')).toBeNull()
  })

  it('passes the charter as a number and the bank as text', async () => {
    const change = vi.fn()
    const setNumber = (key) => (e) => change(key, e.target.value)
    const set = (key) => (e) => change(key, e.target.value)
    renderWithProviders(
      <HelpScope>
        <NoteFields
          value={(key) => ({ ...BASE, note_type: 'national_bank_note' })[key] ?? ''}
          set={set}
          setNumber={setNumber}
          setField={() => {}}
          side={() => <span />}
        />
      </HelpScope>,
      { reference: emptyReference({ tables: {} }) },
    )
    expect(screen.getByLabelText('Charter number')).toHaveAttribute('type', 'number')
    await userEvent.type(screen.getByLabelText('Charter number'), '7')
    expect(change).toHaveBeenCalledWith('charter_number', '7')
    await userEvent.type(screen.getByLabelText('Bank town'), 'A')
    expect(change).toHaveBeenCalledWith('bank_town', 'A')
  })
})

describe('a bearer bond', () => {
  //: What a federal note has and a bond does not.
  const FEDERAL = [
    'Series letter',
    'Face plate',
    'Back plate',
    'Printed at',
    'Seal color',
    'Signatures',
    'Reserve Bank',
  ]

  it("is asked its year and number, not a federal note's seal or plates", () => {
    show({ note_type: 'bearer_bond', series_year: '1863', serial_number: '59' })
    expect(screen.getByLabelText('Series year')).toHaveValue(1863)
    expect(screen.getByLabelText('Serial number')).toHaveValue('59')
    expect(screen.getByLabelText('Note type')).toBeInTheDocument()
    for (const label of FEDERAL)
      expect(screen.queryByLabelText(label), label).toBeNull()
    expect(screen.queryByLabelText('Coolness index')).toBeNull()
  })

  it('still shows a field it holds, to be cleared', () => {
    show({ note_type: 'bearer_bond', seal_color: 'red' })
    expect(screen.getByLabelText('Seal color')).toBeInTheDocument()
    expect(screen.queryByLabelText('Reserve Bank')).toBeNull()
  })

  it('leaves every field on any other note', () => {
    show({ note_type: 'frn' })
    for (const label of FEDERAL)
      expect(screen.getByLabelText(label), label).toBeInTheDocument()
  })
})

describe('the Coolness index and the star run size', () => {
  it('puts the Coolness index in the row with Check serial', () => {
    show({ serial_number: 'F 0000 3333 A', coolness_index: '96.9' })
    const row = screen.getByRole('link', { name: 'Check serial' }).parentElement
    expect(row).toContainElement(screen.getByLabelText('Coolness index'))
  })

  it('puts the Star run size in the row with Star note lookup', () => {
    show({ serial_number: 'F01011010*' })
    const row = screen.getByRole('link', { name: 'Star note lookup' }).parentElement
    expect(row).toContainElement(screen.getByLabelText('Star run size'))
    const order = [...row.children].map((el) => el.textContent.trim())
    expect(order.indexOf('Star note lookup')).toBe(order.indexOf('Star run size') - 1)
  })

  it('keeps the Coolness index box when there is nothing to look up', () => {
    show({ serial_number: '' })
    expect(screen.queryByRole('link')).toBeNull()
    expect(screen.getByLabelText('Coolness index')).toBeInTheDocument()
  })

  it('are boxes, each with help', () => {
    const { container } = show({ coolness_index: '96.9', star_run_size: '320000' })
    expect(screen.getByLabelText('Coolness index')).toHaveValue(96.9)
    expect(screen.getByLabelText('Star run size')).toHaveValue(320000)
    expect(
      uncovered(container).filter((line) => /coolness|star_run/.test(line)),
    ).toEqual([])
  })

  it('pass what is typed to the form', async () => {
    const change = vi.fn()
    const setNumber = (key) => (e) => change(key, e.target.value)
    show({}, setNumber)
    await userEvent.type(screen.getByLabelText('Star run size'), '5')
    expect(change).toHaveBeenCalledWith('star_run_size', '5')
  })
})
