// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'

import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import LabelSheets from './LabelSheets'
import { SL564, SL597 } from './sheets.fixture'

function coins(count) {
  return Array.from({ length: count }, (_, i) => ({
    item_id: i + 1,
    item_code: `CC-${String(9900 + i).padStart(6, '0')}`,
    lines: [String(9900 + i).padStart(6, '0'), '1921-S', 'Silver'],
  }))
}

const inches = (value) => Number.parseFloat(value)

/**
 * The real labels.css in the document, where the sizes are set. Read from
 * disk: Vitest replaces CSS imports with empty strings.
 */
function withStylesheet() {
  const here = dirname(expect.getState().testPath)
  const style = document.createElement('style')
  style.textContent = readFileSync(resolve(here, 'labels.css'), 'utf8')
  document.head.append(style)
}

afterEach(() => {
  vi.restoreAllMocks()
  document.head.innerHTML = ''
})

describe('LabelSheets', () => {
  it('puts 23 labels from cell 37 on one page, the first in cell 37', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(23)} start={37} />,
    )
    expect(container.querySelectorAll('.label-page')).toHaveLength(1)
    const labels = container.querySelectorAll('.label')
    expect(labels).toHaveLength(23)
    const first = labels[0]
    expect(first.style.left).toMatch(/in$/)
    expect(inches(first.style.left)).toBeCloseTo(0.333 + 6 * (0.625 + 0.176), 4)
    expect(inches(first.style.top)).toBeCloseTo(0.3345 + 3 * (0.5 + 0.1556), 4)
    expect(inches(first.style.width)).toBeCloseTo(0.625, 4)
    expect(inches(first.style.height)).toBeCloseTo(0.5, 4)
  })

  it('sets every line in a line of its own that never wraps', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(2)} start={1} />,
    )
    const lines = [...container.querySelectorAll('.label > *')]
    expect(lines).toHaveLength(6)
    for (const line of lines) expect(line).toHaveClass('label-line')
    expect(lines.slice(0, 3).map((line) => line.textContent)).toEqual([
      '009900',
      '1921-S',
      'Silver',
    ])
  })

  it('starts a new page, from cell 1, when the sheet is full', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(3)} start={159} />,
    )
    const pages = container.querySelectorAll('.label-page')
    expect(pages).toHaveLength(2)
    const onSecond = pages[1].querySelector('.label')
    expect(inches(onSecond.style.left)).toBeCloseTo(0.333, 4)
    expect(inches(onSecond.style.top)).toBeCloseTo(0.3345, 4)
  })

  it('marks each sheet for its product, so the type sets its sizes', () => {
    const { container } = render(
      <LabelSheets sheet={SL564} labels={coins(1)} start={1} />,
    )
    expect(container.querySelector('.label-page')).toHaveClass('label-sheet-SL564')
  })

  it('draws no outlines on labels', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(2)} start={1} />,
    )
    expect(container.querySelectorAll('.label-cell')).toHaveLength(0)
    expect(container.querySelector('.label-page')).not.toHaveClass('outlined')
  })

  it('outlines every cell of every page for the test page', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(3)} start={159} outline />,
    )
    expect(container.querySelectorAll('.label-cell')).toHaveLength(320)
    expect(container.querySelector('.label-page')).toHaveClass('outlined')
  })

  it('outlines one blank page when there is nothing to print', () => {
    const { container } = render(
      <LabelSheets sheet={SL564} labels={[]} start={1} outline />,
    )
    expect(container.querySelectorAll('.label-page')).toHaveLength(1)
    expect(container.querySelectorAll('.label-cell')).toHaveLength(102)
    expect(container.querySelectorAll('.label')).toHaveLength(0)
  })

  it('lays every cell out larger about the page center for a printer correction', () => {
    const { container } = render(
      <LabelSheets
        sheet={SL564}
        labels={coins(1)}
        start={1}
        outline
        correction={{ across: 97, down: 97.5 }}
      />,
    )
    const label = container.querySelector('.label')
    // Cell 1 at (0.25, 0.188), 1.333 x 0.625, moved out from (4.25, 5.5).
    expect(inches(label.style.left)).toBeCloseTo(4.25 - 4 / 0.97, 4)
    expect(inches(label.style.top)).toBeCloseTo(5.5 - 5.312 / 0.975, 4)
    expect(inches(label.style.width)).toBeCloseTo(1.333 / 0.97, 4)
    expect(inches(label.style.height)).toBeCloseTo(0.625 / 0.975, 4)
    const outline = container.querySelector('.label-cell')
    expect(outline.style.top).toBe(label.style.top)
  })

  it('lays out no page when there is nothing to print and no outline', () => {
    const { container } = render(<LabelSheets sheet={SL564} labels={[]} start={1} />)
    expect(container.querySelectorAll('.label-page')).toHaveLength(0)
  })

  it('sets a line too long for the label smaller, down to the minimum', () => {
    withStylesheet()
    // jsdom does no layout: every line reports more width than it has.
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(110)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(100)
    const { container } = render(
      <LabelSheets sheet={SL564} labels={coins(1)} start={1} />,
    )
    const line = container.querySelector('.label-line')
    // 10% too wide: 7.5pt * 100/110 = 6.82pt, to the quarter below.
    expect(line.style.fontSize).toBe('6.75pt')
  })

  it('stops at the minimum size, leaving the rest to the ellipsis', () => {
    withStylesheet()
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(400)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(100)
    const { container } = render(
      <LabelSheets sheet={SL564} labels={coins(1)} start={1} />,
    )
    expect(container.querySelector('.label-line').style.fontSize).toBe('5pt')
  })

  it('leaves a line that fits at the size its sheet sets', () => {
    const { container } = render(
      <LabelSheets sheet={SL597} labels={coins(1)} start={1} />,
    )
    expect(container.querySelector('.label-line').style.fontSize).toBe('')
  })

  const tube = {
    item_id: 1,
    item_code: 'CC-005441',
    lines: ['design: F-15 Eagle Air Force', '005441  20 x 1 oz Copper'],
  }

  it("prints a tube's design over its number and contents", () => {
    const { container } = render(
      <LabelSheets sheet={SL564} labels={[tube]} start={1} />,
    )
    const design = container.querySelector('.label-design')
    expect(design.textContent).toBe('F-15 Eagle Air Force')
    const contents = container.querySelector('.label-line')
    expect(contents.textContent).toBe('005441  20 x 1 oz Copper')
    expect(contents.querySelector('strong').textContent).toBe('005441')
  })

  it('leaves the space blank to write in when no design is recorded', () => {
    const lines = ['design: ', '006030  20 x 1 oz Copper']
    const { container } = render(
      <LabelSheets sheet={SL564} labels={[{ ...tube, lines }]} start={1} />,
    )
    expect(container.querySelector('.label-design')).toBeNull()
    expect(container.querySelector('.label-write-in').textContent).toBe('')
    expect(container.querySelector('.label').textContent).toBe(lines[1])
  })

  it('sets a design too tall for its box smaller until it fits', () => {
    withStylesheet()
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(100)
    // Fits once it is at 9pt.
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(
      function () {
        return Number.parseFloat(this.style.fontSize || '12') > 9 ? 120 : 100
      },
    )
    const { container } = render(
      <LabelSheets sheet={SL564} labels={[tube]} start={1} />,
    )
    expect(container.querySelector('.label-design').style.fontSize).toBe('9pt')
  })

  it('stops a design at its minimum size', () => {
    withStylesheet()
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(100)
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(900)
    const { container } = render(
      <LabelSheets sheet={SL564} labels={[tube]} start={1} />,
    )
    expect(container.querySelector('.label-design').style.fontSize).toBe('5pt')
  })
})
