// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import userEvent from '@testing-library/user-event'
import { cleanup, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import FilterPanel from './FilterPanel'
import { COIN_VIEW, CURRENCY_VIEW, PRESENCE_WORDS, SHARED_KEYS } from './specs'

const config = {
  facetFilters: [['Kind', 'kind', 'item_kind']],
  textFilters: [['Series', 'series', 'e.g. morgan']],
  issueChecks: ['missing_grade', 'missing_cost'],
}

/** Open the tips. Their label is split around the underlined letter, which
 * getByText cannot match, so the summary is found by element. */
async function openTips(user) {
  await user.click(document.querySelector('.search-help summary'))
}

function setup(overrides = {}) {
  const props = {
    config,
    current: {},
    apply: vi.fn(),
    facets: { item_kind: [{ value: 'coin', count: 12 }] },
    issues: { missing_grade: 3 },
    issueDescriptions: { missing_grade: 'No grade recorded' },
    total: 7591,
    busy: false,
    clear: vi.fn(),
    ...overrides,
  }
  return { props, ...render(<FilterPanel {...props} />) }
}

describe('FilterPanel', () => {
  it('renders the search box and the configured filters', () => {
    setup()
    expect(screen.getByRole('textbox', { name: 'Search' })).toBeInTheDocument()
    expect(screen.getByText(/kind/i)).toBeInTheDocument()
  })

  it('shows an issue check with its code spelled out and its count', () => {
    setup()
    // The underscore-separated code is rendered with spaces, so the button
    // reads as words rather than an identifier.
    expect(
      screen.getByRole('button', { name: /missing grade \(3\)/i }),
    ).toBeInTheDocument()
  })

  it('applies a search term when the box loses focus', async () => {
    const user = userEvent.setup()
    const { props } = setup()
    const box = screen.getByRole('textbox', { name: 'Search' })
    await user.type(box, 'morgan')
    await user.tab()
    expect(props.apply).toHaveBeenCalledWith({ q: 'morgan' })
  })

  it('applies nothing when a box is left as it was, so the page stays', async () => {
    const user = userEvent.setup()
    const { props } = setup({
      current: { q: 'morgan', series: 'peace', year_min: '1921', offset: '100' },
    })
    await user.click(screen.getByRole('textbox', { name: 'Search' }))
    await user.click(screen.getByPlaceholderText('e.g. morgan'))
    await user.click(screen.getByRole('spinbutton', { name: 'Year from' }))
    await user.click(screen.getByRole('spinbutton', { name: 'Year to' }))
    await user.tab()
    expect(props.apply).not.toHaveBeenCalled()
  })

  it('empties its boxes when the filters are cleared, so none comes back', async () => {
    const user = userEvent.setup()
    const { props, rerender } = setup()
    const search = screen.getByRole('textbox', { name: 'Search' })
    const series = screen.getByPlaceholderText('e.g. morgan')
    const from = screen.getByRole('spinbutton', { name: 'Year from' })
    await user.type(search, 'morgan')
    await user.type(series, 'peace')
    await user.type(from, '1921')
    await user.tab()
    const typed = { q: 'morgan', series: 'peace', year_min: '1921' }
    rerender(<FilterPanel {...props} current={typed} />)
    expect(search).toHaveValue('morgan')

    // Clear filters: the address holds none, and neither may a box.
    props.apply.mockClear()
    rerender(<FilterPanel {...props} current={{}} />)
    expect(search).toHaveValue('')
    expect(series).toHaveValue('')
    expect(from).toHaveValue(null)

    await user.click(search)
    await user.click(series)
    await user.click(from)
    await user.tab()
    expect(props.apply).not.toHaveBeenCalled()
  })

  it('leaves the box being typed in alone when other filters change', async () => {
    const user = userEvent.setup()
    const { props, rerender } = setup()
    const search = screen.getByRole('textbox', { name: 'Search' })
    await user.type(search, 'mor')
    rerender(<FilterPanel {...props} current={{ kind: 'coin' }} />)
    expect(search).toHaveValue('mor')
  })

  it('toggles an issue filter off when it is already the active one', async () => {
    const user = userEvent.setup()
    const { props } = setup({ current: { issue: 'missing_grade' } })
    await user.click(screen.getByRole('button', { name: /missing grade/i }))
    expect(props.apply).toHaveBeenCalledWith({ issue: '' })
  })

  it('says which issue check is chosen, not only by its color', () => {
    const { rerender, props } = setup()
    const chip = screen.getByRole('button', { name: /missing grade/i })
    expect(chip).toHaveAttribute('aria-pressed', 'false')
    rerender(<FilterPanel {...props} current={{ issue: 'missing_grade' }} />)
    expect(chip).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows no missing-field chip when no field is being looked for', () => {
    setup()
    expect(screen.queryByRole('button', { name: /Missing:/ })).toBeNull()
  })

  it('says when the list is only the items a report named, and removes that on a click', async () => {
    const user = userEvent.setup()
    const { props } = setup({ current: { item_codes: 'CC-000001,CC-000002' } })
    const chip = screen.getByRole('button', {
      name: 'Remove filter Only these 2 items',
    })
    expect(chip.closest('[data-help]').dataset.help).toBe('item_codes_filter')

    await user.click(chip)
    expect(props.apply).toHaveBeenCalledWith({ item_codes: '' })
  })

  it('names an active missing field in words, and removes it on a click', async () => {
    const user = userEvent.setup()
    const { props } = setup({
      current: { kind: 'bullion', missing: 'storage_location' },
    })
    const chip = screen.getByRole('button', {
      name: 'Remove filter Missing: storage location',
    })
    expect(chip).toHaveTextContent('Missing: storage location')
    expect(chip.closest('[data-help]').dataset.help).toBe('missing_filter')

    await user.click(chip)
    expect(props.apply).toHaveBeenCalledWith({ missing: '' })
  })

  it('shows a value by its label but filters by its code', async () => {
    // A denomination's code is `usd_coin_0_01`, which nobody would pick from
    // a list; its label is "Cent". The filter still compares the code.
    const user = userEvent.setup()
    const { props } = setup({
      config: {
        ...config,
        facetFilters: [['Denomination', 'denomination', 'denomination']],
      },
      facets: { denomination: [{ value: 'usd_coin_0_01', label: 'Cent', count: 353 }] },
    })
    const select = screen.getByRole('combobox', { name: /denomination/i })
    expect(screen.getByRole('option', { name: 'Cent (353)' })).toBeInTheDocument()

    await user.selectOptions(select, 'usd_coin_0_01')
    expect(props.apply).toHaveBeenCalledWith({ denomination: 'usd_coin_0_01' })
  })

  it('falls back to the value when a facet has no label', () => {
    setup()
    expect(screen.getByRole('option', { name: 'coin (12)' })).toBeInTheDocument()
  })

  it('offers a denomination choice in both inventories', () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      // The fourth element is the accelerator, checked on its own below.
      expect(
        view.facetFilters.map((f) => f.slice(0, 3)),
        view.view,
      ).toContainEqual(['Denomination', 'denomination', 'denomination'])
    }
  })
})

describe('FilterPanel label filter', () => {
  it('offers the label states and sends the one chosen', async () => {
    const { props } = setup()
    const picker = screen.getByRole('combobox', { name: 'Label' })
    const names = [...picker.options].map((o) => o.textContent)
    expect(names).toEqual([
      'Any',
      'Labeled',
      'Printed, not applied',
      'Not labeled',
      'Needs a new label',
    ])
    await userEvent.selectOptions(picker, 'Needs a new label')
    expect(props.apply).toHaveBeenCalledWith({ label: 'stale' })
  })

  it('shows the label state in force', () => {
    setup({ current: { label: 'unlabeled' } })
    expect(screen.getByRole('combobox', { name: 'Label' })).toHaveValue('unlabeled')
  })
})

describe('FilterPanel search tips', () => {
  it('shows no tips for a view that defines none', () => {
    setup()
    expect(document.querySelector('.search-help')).toBeNull()
  })

  it('uses the view placeholder, which points at the tips', () => {
    setup({ config: { ...config, ...COIN_VIEW } })
    expect(screen.getByRole('textbox', { name: 'Search' })).toHaveAttribute(
      'placeholder',
      expect.stringMatching(/tips below/),
    )
  })

  it('explains that several words are one phrase, in order', () => {
    // The behavior nobody guesses: "morgan 1921" does not find what
    // "1921 morgan" does.
    setup({ config: { ...config, ...COIN_VIEW } })
    expect(screen.getByText(/one phrase, in that order/i)).toBeInTheDocument()
    expect(screen.getByText(/% matches anything in between/i)).toBeInTheDocument()
    expect(screen.getByText(/_ matches exactly one character/i)).toBeInTheDocument()
  })

  it('runs an example when it is clicked, and shows it in the box', async () => {
    // The box is uncontrolled; without writing the term into it, the results
    // would change while the box still showed whatever was typed before.
    const user = userEvent.setup()
    const { props } = setup({
      config: { ...config, ...COIN_VIEW },
      current: { q: 'buffalo' },
    })
    await openTips(user)
    await user.click(screen.getByRole('button', { name: /search for morgan%1921/i }))

    expect(props.apply).toHaveBeenCalledWith({ q: 'morgan%1921' })
    expect(screen.getByRole('textbox', { name: 'Search' })).toHaveValue('morgan%1921')
  })

  it('gives the currency view its own examples, without series names', async () => {
    const user = userEvent.setup()
    setup({ config: { ...config, ...CURRENCY_VIEW } })
    await openTips(user)
    expect(
      screen.getByRole('button', { name: /search for silver certificate/i }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /search for mercury/i })).toBeNull()
    expect(screen.getByRole('textbox', { name: 'Search' })).toHaveAttribute(
      'placeholder',
      expect.not.stringMatching(/series/i),
    )
  })
})

describe('FilterPanel keyboard accelerators', () => {
  /** Every letter a view puts on screen, with the label it underlines. */
  function lettersOf(view) {
    const shared = [
      ['Search', SHARED_KEYS.search],
      ['Search tips', SHARED_KEYS.tips],
      ['Year from', SHARED_KEYS.yearFrom],
      ['Year to', SHARED_KEYS.yearTo],
      ['Clear filters', SHARED_KEYS.clear],
    ]
    const own = [...view.facetFilters, ...view.textFilters]
      .map((f) => [f[0], f[3]])
      // The fields with no letter, by name, so another cannot slip in.
      .filter(([label, letter]) => !(LETTERLESS.includes(label) && letter === null))
    return [...shared, ...own]
  }

  //: Its label holds no letter the browser leaves free that another field on
  //: one view or the other does not already use.
  const NO_LETTER = "Seller's item id"
  //: Nor do these: every free letter of "Order number", "Seller", "Catalog
  //: number", "Error", "Attribute", "From item" and "To item" is another field's on
  //: one view or the other.
  const LETTERLESS = [
    NO_LETTER,
    'Order number',
    'Seller',
    'Catalog number',
    'Error',
    'Attribute',
    'From item',
    'To item',
  ]

  it('offers an error and an attribute picker on both views, with no letter', () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      expect(view.facetFilters, view.view).toContainEqual([
        'Error',
        'error_type',
        'error_type',
        null,
      ])
      expect(view.facetFilters, view.view).toContainEqual([
        'Attribute',
        'attribute',
        'attribute',
        null,
      ])
    }
  })

  it('narrows to the attribute picked, shown by its label and count', async () => {
    const { props } = setup({
      config: { ...config, ...CURRENCY_VIEW },
      facets: { attribute: [{ value: 'star', label: 'Star Note', count: 199 }] },
    })
    const picker = screen.getByRole('combobox', { name: 'Attribute' })
    expect(picker).not.toHaveAttribute('accesskey')
    await userEvent.selectOptions(picker, 'Star Note (199)')
    expect(props.apply).toHaveBeenCalledWith({ attribute: 'star' })
  })

  it("offers the seller's item id on both views, with no letter", () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      expect(view.textFilters).toContainEqual([
        NO_LETTER,
        'sellers_item_id',
        expect.any(String),
        null,
      ])
    }
  })

  it("searches by the seller's item id typed into its box", async () => {
    const { props } = setup({ config: { ...config, ...COIN_VIEW }, facets: {} })
    const box = screen.getByRole('combobox', { name: NO_LETTER })
    expect(box).not.toHaveAttribute('accesskey')
    await userEvent.type(box, '434343434343{Enter}')
    expect(props.apply).toHaveBeenCalledWith({ sellers_item_id: '434343434343' })
  })

  it('offers the order number on both views, with no letter', () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      expect(view.textFilters, view.view).toContainEqual([
        'Order number',
        'order_number',
        expect.any(String),
        null,
      ])
    }
  })

  it('searches by a catalog number on both views, with no letter', async () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      const { props, unmount } = setup({ config: { ...config, ...view }, facets: {} })
      const box = screen.getByRole('combobox', { name: 'Catalog number' })
      expect(box).not.toHaveAttribute('accesskey')
      expect(box.closest('label')).toHaveAttribute('data-help', 'catalog_filter')
      await userEvent.type(box, 'NC-125{Enter}')
      expect(props.apply, view.view).toHaveBeenCalledWith({ catalog_number: 'NC-125' })
      unmount()
    }
  })

  it('searches by part of a seller name on both views, with no letter', async () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      const { props, unmount } = setup({ config: { ...config, ...view }, facets: {} })
      const box = screen.getByRole('combobox', { name: 'Seller' })
      expect(box).not.toHaveAttribute('accesskey')
      expect(box.closest('label')).toHaveAttribute('data-help', 'seller_filter')
      await userEvent.type(box, 'coinshop{Enter}')
      expect(props.apply, view.view).toHaveBeenCalledWith({ seller: 'coinshop' })
      unmount()
    }
  })

  it('searches by part of an order number typed into its box', async () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      const { props, unmount } = setup({ config: { ...config, ...view }, facets: {} })
      const box = screen.getByRole('combobox', { name: 'Order number' })
      expect(box.closest('label')).toHaveAttribute('data-help', 'order_number')
      await userEvent.type(box, '4452{Enter}')
      expect(props.apply, view.view).toHaveBeenCalledWith({ order_number: '4452' })
      unmount()
    }
  })

  for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
    describe(view.title, () => {
      it('gives every field a letter, with no letter used twice', () => {
        const pairs = lettersOf(view)
        for (const [label, letter] of pairs) {
          expect(letter, `${label} has no accelerator`).toMatch(/^[a-z]$/)
        }
        const letters = pairs.map(([, letter]) => letter)
        const repeated = letters.filter((l, i) => letters.indexOf(l) !== i)
        expect(repeated, `letters used twice: ${repeated}`).toEqual([])
      })

      it('avoids D, E and F, which the browser keeps for itself', () => {
        const letters = lettersOf(view).map(([, letter]) => letter)
        expect(letters.filter((l) => 'def'.includes(l))).toEqual([])
      })

      it('uses a letter that appears in its own label, so it can be underlined', () => {
        for (const [label, letter] of lettersOf(view)) {
          expect(label.toLowerCase(), `${label} / ${letter}`).toContain(letter)
        }
      })
    })
  }

  it('marks each field with its access key and announces it', () => {
    const { container } = setup({ config: { ...config, ...COIN_VIEW }, facets: {} })
    const box = screen.getByRole('textbox', { name: 'Search' })
    expect(box).toHaveAttribute('accesskey', 's')
    expect(box).toHaveAttribute('aria-keyshortcuts', 'Alt+S')

    const series = screen.getByRole('combobox', { name: 'Series' })
    expect(series).toHaveAttribute('accesskey', 'r')

    expect(screen.getByRole('textbox', { name: 'Item code' })).toHaveAttribute(
      'accesskey',
      'i',
    )
    expect(container.querySelector('.search-help summary')).toHaveAttribute(
      'accesskey',
      'h',
    )
    expect(screen.getByRole('button', { name: 'Clear filters' })).toHaveAttribute(
      'accesskey',
      'c',
    )
  })

  it('offers a Certificate box on the currency view only', () => {
    setup({ config: { ...config, ...CURRENCY_VIEW }, facets: {} })
    const box = screen.getByRole('combobox', { name: 'Certificate' })
    expect(box).toHaveAttribute('accesskey', 't')
    expect(box.closest('label')).toHaveAttribute('data-help', 'cert_filter')
    cleanup()
    setup({ config: { ...config, ...COIN_VIEW }, facets: {} })
    expect(screen.queryByRole('combobox', { name: 'Certificate' })).toBeNull()
  })

  it('underlines the letter in the label', () => {
    setup({ config: { ...config, ...CURRENCY_VIEW }, facets: {} })
    const seriesYear = screen.getByRole('combobox', { name: 'Series year' })
    const underlined = seriesYear.closest('label').querySelector('u')
    expect(underlined).toHaveTextContent('a')
  })

  it('leaves a filter without a letter plain rather than failing', () => {
    // The panel is also used with hand-built configs, as in these tests.
    setup()
    const kind = screen.getByRole('combobox', { name: 'Kind' })
    expect(kind).not.toHaveAttribute('accesskey')
  })
})

describe('FilterPanel field order', () => {
  /** Every field a view's grid draws, by filter parameter. */
  function paramsOf(view) {
    return [
      ...view.facetFilters.map(([, param]) => param),
      ...view.textFilters.map(([, param]) => param),
      'label',
      'year_min',
      'year_max',
    ]
  }

  /** The grid's field captions, in the order drawn. */
  function captions() {
    return [...document.querySelectorAll('.filter-grid > label')].map((label) =>
      // A select's options are text too: the caption is what comes before.
      label.firstChild.textContent.trim(),
    )
  }

  it('lists every field of each view once, item code and serial first', () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      expect(view.fieldOrder.slice(0, 2), view.view).toEqual([
        'item_code',
        'serial_number',
      ])
      expect([...view.fieldOrder].sort(), view.view).toEqual(paramsOf(view).sort())
    }
  })

  it('draws item code, then serial number, first on both views', () => {
    for (const view of [COIN_VIEW, CURRENCY_VIEW]) {
      setup({ config: view, facets: {} })
      expect(captions().slice(0, 2), view.view).toEqual(['Item code', 'Serial number'])
      cleanup()
    }
  })

  it('keeps the same order when the filters and their counts change', () => {
    const { props, rerender } = setup({ config: CURRENCY_VIEW, facets: {} })
    const before = captions()
    expect(before).toHaveLength(CURRENCY_VIEW.fieldOrder.length)
    rerender(
      <FilterPanel
        {...props}
        current={{ serial_number: 'B1', status: 'in_stock' }}
        facets={{ status: [{ value: 'in_stock', count: 3 }] }}
      />,
    )
    expect(captions()).toEqual(before)
  })
})

describe('FilterPanel has a value / is empty', () => {
  const box = (param) => document.querySelector(`input[data-param="${param}"]`)

  it('offers the two words on the certificate box, and applies a pick at once', async () => {
    const user = userEvent.setup()
    const { props } = setup({ config: CURRENCY_VIEW, facets: {} })
    const options = [
      ...document.querySelectorAll(
        `#${box('cert_number').getAttribute('list')} option`,
      ),
    ]
    expect(options.map((o) => [o.value, o.textContent])).toEqual(PRESENCE_WORDS)
    await user.type(box('cert_number'), '(any)')
    expect(props.apply).toHaveBeenCalledWith({ cert_number: '(any)' })
  })

  it('does not offer them where every item has a value or the box takes a number', () => {
    setup({ config: CURRENCY_VIEW, facets: {} })
    for (const param of ['item_code', 'item_from', 'item_to', 'grade']) {
      expect(box(param).getAttribute('list'), param).toBeNull()
    }
    expect(box('serial_number').getAttribute('list')).not.toBeNull()
  })

  it('does not apply ordinary typing before Enter', async () => {
    const user = userEvent.setup()
    const { props } = setup({ config: CURRENCY_VIEW, facets: {} })
    await user.type(box('serial_number'), '(an')
    expect(props.apply).not.toHaveBeenCalled()
  })
})
