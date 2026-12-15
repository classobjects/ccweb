// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { screen, within } from '@testing-library/react'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./api', () => ({
  api: { addReferenceValue: vi.fn(), getReference: vi.fn() },
}))

import { FIND_FROM, ReferenceSelect } from './reference'
import { emptyReference, renderWithProviders } from '../test/helpers'

beforeEach(() => {
  vi.clearAllMocks()
})

function value(code, label, aliases = []) {
  return { code, label, sort_order: 0, source: 'seeded', aliases, extra: {} }
}

const WALKER = value('walking_liberty_half', 'Walking Liberty Half Dollar', ['Walker'])
const MERCURY = value('winged_liberty_head_dime', 'Winged Liberty Head Dime', [
  'Mercury',
])
// Enough others that the picker counts as long.
const OTHERS = Array.from({ length: FIND_FROM }, (_, n) =>
  value(`series_${n}`, `Series ${n}`),
)
const SERIES = [WALKER, MERCURY, ...OTHERS]

/** The picker as the item editor uses it, in a form, with what it was given. */
function renderBox(props = {}, values = SERIES) {
  const onChange = vi.fn()
  const onSubmit = vi.fn((e) => e.preventDefault())
  renderWithProviders(
    <form onSubmit={onSubmit}>
      <ReferenceSelect
        table="series"
        value=""
        onChange={onChange}
        typeToFind
        {...props}
      />
      <input aria-label="next field" />
    </form>,
    { reference: emptyReference({ tables: { series: values } }) },
  )
  return { onChange, onSubmit, box: screen.getByRole('combobox', { name: 'series' }) }
}

const picked = (code) => ({ target: { value: code } })

function highlighted() {
  return within(screen.getByRole('listbox')).getByRole('option', { selected: true })
}

describe('ReferenceCombobox: one box to type in', () => {
  it('is a single box in place of a find box and a select', () => {
    const { box } = renderBox()
    expect(box.tagName).toBe('INPUT')
    expect(screen.queryByRole('searchbox')).toBeNull()
  })

  it('keeps a short vocabulary a select', () => {
    const { box } = renderBox({}, [WALKER, MERCURY])
    expect(box.tagName).toBe('SELECT')
  })

  it('takes the highlighted value on Tab after a few letters', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox()
    await user.click(box)
    await user.keyboard('walk')
    expect(highlighted()).toHaveTextContent('Walking Liberty Half Dollar')
    await user.tab()
    expect(onChange).toHaveBeenCalledWith(picked('walking_liberty_half'))
    expect(screen.getByRole('textbox', { name: 'next field' })).toHaveFocus()
  })

  it('finds a value by its alias, and says which alias matched', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox()
    await user.type(box, 'merc')
    expect(highlighted()).toHaveTextContent('Winged Liberty Head Dime (Mercury)')
    await user.keyboard('{Enter}')
    expect(onChange).toHaveBeenCalledWith(picked('winged_liberty_head_dime'))
  })

  it('moves the highlight with the arrows before Tab takes it', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox()
    await user.type(box, 'series')
    expect(highlighted()).toHaveTextContent('Series 0')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    await user.tab()
    expect(onChange).toHaveBeenCalledWith(picked('series_2'))
  })

  it('never submits the form on Enter', async () => {
    const user = userEvent.setup()
    const { onSubmit, box } = renderBox()
    await user.type(box, 'walk{Enter}')
    await user.keyboard('{Enter}')
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('puts back the value held when the text matches nothing', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox({ value: 'walking_liberty_half' })
    expect(box).toHaveValue('Walking Liberty Half Dollar')
    await user.clear(box)
    await user.type(box, 'zzz')
    expect(screen.getByRole('listbox')).toHaveTextContent('nothing matches zzz')
    await user.tab()
    expect(onChange).not.toHaveBeenCalled()
    expect(box).toHaveValue('Walking Liberty Half Dollar')
  })

  it('puts back the value held on Escape', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox({ value: 'walking_liberty_half' })
    await user.clear(box)
    await user.type(box, 'merc{Escape}')
    expect(box).toHaveValue('Walking Liberty Half Dollar')
    expect(screen.queryByRole('listbox')).toBeNull()
    await user.tab()
    expect(onChange).not.toHaveBeenCalled()
  })

  it('clears the value when the box is emptied, where a blank is allowed', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox({ value: 'walking_liberty_half' })
    await user.clear(box)
    await user.tab()
    expect(onChange).toHaveBeenCalledWith(picked(''))
  })

  it('keeps the value when the box is emptied and a blank is not allowed', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox({
      value: 'walking_liberty_half',
      allowBlank: false,
    })
    await user.clear(box)
    await user.tab()
    expect(onChange).not.toHaveBeenCalled()
    expect(box).toHaveValue('Walking Liberty Half Dollar')
  })

  it('replaces the value shown when typing starts, rather than adding to it', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox({ value: 'walking_liberty_half' })
    await user.click(box)
    await user.keyboard('merc')
    expect(box).toHaveValue('merc')
    await user.tab()
    expect(onChange).toHaveBeenCalledWith(picked('winged_liberty_head_dime'))
  })

  it('selects a value just picked, so typing on in the box replaces it', async () => {
    const user = userEvent.setup()
    function Holder() {
      const [held, setHeld] = useState('')
      return (
        <ReferenceSelect
          table="series"
          value={held}
          onChange={(e) => setHeld(e.target.value)}
          typeToFind
        />
      )
    }
    renderWithProviders(<Holder />, {
      reference: emptyReference({ tables: { series: SERIES } }),
    })
    const box = screen.getByRole('combobox', { name: 'series' })
    const allSelected = () => [box.selectionStart, box.selectionEnd]

    await user.type(box, 'walk{Enter}')
    expect(box).toHaveValue('Walking Liberty Half Dollar')
    expect(allSelected()).toEqual([0, box.value.length])

    await user.keyboard('{ArrowDown}')
    await user.click(screen.getByRole('option', { name: 'Series 3' }))
    expect(box).toHaveFocus()
    expect(box).toHaveValue('Series 3')
    expect(allSelected()).toEqual([0, 'Series 3'.length])
  })

  it('opens the whole list on a click, with the blank and Add heading it', async () => {
    const user = userEvent.setup()
    const { box } = renderBox({ value: 'winged_liberty_head_dime' })
    await user.click(box)
    const rows = within(screen.getByRole('listbox'))
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(rows.slice(0, 3)).toEqual([
      '--',
      '+ Add a new value...',
      'Walking Liberty Half Dollar',
    ])
    expect(rows).toHaveLength(2 + SERIES.length)
    expect(highlighted()).toHaveTextContent('Winged Liberty Head Dime')
  })

  it('takes a value clicked in the list', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox()
    await user.click(box)
    await user.click(screen.getByRole('option', { name: 'Series 4' }))
    expect(onChange).toHaveBeenCalledWith(picked('series_4'))
    expect(screen.queryByRole('listbox')).toBeNull()
  })

  it('opens the add form from Add', async () => {
    const user = userEvent.setup()
    const { onChange, box } = renderBox()
    await user.click(box)
    await user.click(screen.getByRole('option', { name: '+ Add a new value...' }))
    expect(screen.getByPlaceholderText('label')).toBeInTheDocument()
    expect(onChange).not.toHaveBeenCalled()
  })

  it('opens the list on the down arrow and takes the next value', async () => {
    const user = userEvent.setup()
    const { onChange } = renderBox({ value: 'walking_liberty_half' })
    await user.tab()
    await user.keyboard('{ArrowDown}')
    expect(highlighted()).toHaveTextContent('Walking Liberty Half Dollar')
    await user.keyboard('{ArrowDown}{Enter}')
    expect(onChange).toHaveBeenCalledWith(picked('winged_liberty_head_dime'))
  })
})
