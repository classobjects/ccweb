// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import LabelBar from './LabelBar'
import { keyedLines, splitBar, splitDesign } from './layout'

/** A color as the swatch's tooltip names it. */
const colorName = (color) => color ?? 'blank'

/** What a list shows for a tube's label whose design area prints blank. */
const NO_DESIGN = '(no design: blank to write in)'

/**
 * A label's lines as a list on the screen shows them -- the print batch, To
 * apply: its color bar as a small swatch beside the lines, the bar line
 * itself not shown as text. Each line scrolls in its cell when too long.
 */
export default function LabelLines({ lines }) {
  const { text, bar } = splitBar(lines)
  const { design, rest } = splitDesign(text)
  const shown = design === null ? text : [design || NO_DESIGN, ...rest]
  return (
    <div className="label-lines">
      {bar && (
        <LabelBar
          bar={bar}
          className="label-bar-inline"
          title={`Color bar: metal ${colorName(bar.metal)}${bar.metalPattern ? ` ${bar.metalPattern}` : ''}, cost ${colorName(bar.cost)}`}
        />
      )}
      <div className="label-lines-text">
        {keyedLines(shown).map(({ line, key }) => (
          <div key={key} className="cell-scroll">
            {line}
          </div>
        ))}
      </div>
    </div>
  )
}
