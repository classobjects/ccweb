// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'

import { emptyReference, renderWithProviders } from '../../../test/helpers'
import CatalogNumbers from './CatalogNumbers'
import { catalogNumbersCleaned } from './catalogNumberRows'

const reference = emptyReference({
  tables: {
    catalog: [
      { code: 'criswell', label: 'Criswell', source: 'seeded', extra: {} },
      { code: 'km', label: 'KM (Krause)', source: 'seeded', extra: {} },
    ],
  },
})

/** The rows in a form of their own, reporting each new list. */
function Harness({ start, seen }) {
  const [numbers, setNumbers] = useState(start)
  return (
    <CatalogNumbers
      numbers={numbers}
      onChange={(list) => {
        seen.push(list)
        setNumbers(list)
      }}
    />
  )
}

describe('CatalogNumbers', () => {
  it('adds a row in the first catalog and takes the number typed', async () => {
    const seen = []
    const user = userEvent.setup()
    renderWithProviders(<Harness start={[]} seen={seen} />, { reference })

    await user.click(screen.getByRole('button', { name: 'Add catalog number' }))
    await user.type(screen.getByLabelText('Catalog number 1'), 'NC-125')

    expect(seen.at(-1)).toEqual([{ catalog: 'criswell', number: 'NC-125' }])
  })

  it('changes a row’s catalog and removes a row', async () => {
    const seen = []
    const user = userEvent.setup()
    const start = [
      { catalog: 'criswell', number: 'NC-125' },
      { catalog: 'criswell', number: '112' },
    ]
    renderWithProviders(<Harness start={start} seen={seen} />, { reference })

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Catalog of number 2' }),
      'km',
    )
    expect(seen.at(-1)[1]).toEqual({ catalog: 'km', number: '112' })

    await user.click(screen.getAllByRole('button', { name: 'Remove' })[0])
    expect(seen.at(-1)).toEqual([{ catalog: 'km', number: '112' }])
  })
})

describe('catalogNumbersCleaned', () => {
  it('drops a row with no number and trims the rest', () => {
    const changes = {
      year_start: 1863,
      catalog_numbers: [
        { catalog: 'criswell', number: ' NC-125 ' },
        { catalog: 'km', number: '  ' },
      ],
    }
    expect(catalogNumbersCleaned(changes)).toEqual({
      year_start: 1863,
      catalog_numbers: [{ catalog: 'criswell', number: 'NC-125' }],
    })
  })

  it('leaves changes without catalog numbers as they are', () => {
    const changes = { year_start: 1863 }
    expect(catalogNumbersCleaned(changes)).toBe(changes)
  })
})
