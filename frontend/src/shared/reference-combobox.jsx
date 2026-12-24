// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useId, useRef, useState } from 'react'

import { findEntries, optionText } from './reference-match'

/**
 * One box over a long vocabulary: it shows the value chosen, and typing in it
 * finds one -- by label, code or alias (`findEntries`) -- in a list that opens
 * under it with the first match highlighted. `ReferenceSelect` draws it for
 * every vocabulary of more than `FIND_FROM` values.
 *
 * - Tab, Enter, or leaving the box takes the highlighted value, so a few
 *   letters and Tab are enough. The arrows move the highlight first.
 * - Text that matches nothing, or Escape, puts back the value chosen: what the
 *   box shows is always what is held, never a half-typed word.
 * - An emptied box clears the value, where a blank is allowed.
 * - A click or the down arrow opens the whole list, "--" and "+ Add a new
 *   value..." heading it as they head the select.
 *
 * With `rows` the box is that many lines tall, and taller where the browser
 * can fit it to its text, so a long name is read whole.
 *
 * Enter never submits the form the box is in. The box is an ARIA combobox
 * over a listbox, the highlight its active descendant.
 */
export function ReferenceCombobox({
  table,
  label,
  value,
  //: The values that may be chosen, the one chosen among them.
  entries,
  allowBlank,
  allowAdd,
  placeholder,
  disabled,
  accessKey,
  'aria-keyshortcuts': ariaKeyshortcuts,
  //: Receives the code chosen, '' for none; only when it changes.
  onPick,
  //: Opens the add form, "+ Add a new value..." having been chosen.
  onAdd,
  //: Receives the text typed, for a parent that finds the entries itself.
  onType,
  //: Lines to show, for names too long for one; none is a one-line box.
  rows: lines,
}) {
  const Box = lines ? 'textarea' : 'input'
  const listId = useId()
  // The text typed since the box was last settled; null while it shows the
  // value chosen.
  const [typed, setTyped] = useState(null)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const list = useRef(null)
  const box = useRef(null)
  // Set when the box settles: its new text is selected once drawn, so typing
  // in a box still focused replaces the value rather than adding to it.
  const reselect = useRef(false)
  // A click that focuses the box would otherwise undo the selection focus
  // makes, leaving typing to add to the value shown rather than replace it.
  const focusedByMouse = useRef(false)

  const chosen = entries.find((entry) => entry.code === value)
  const shown = chosen
    ? optionText(table, chosen.label) + (chosen.is_active === false ? ' (retired)' : '')
    : (value ?? '')
  const searching = typed !== null && typed.trim() !== ''
  // With `onType` the parent finds the entries (a server search), so none is
  // filtered out here.
  const find = (text) =>
    onType
      ? entries.map((entry) => ({ entry, match: null }))
      : findEntries(entries, text)
  const matches = find(searching ? typed : '')
  // The rows of the list: blank and Add only while the whole list is shown.
  const rows = [
    ...(allowBlank && !searching ? [{ blank: true }] : []),
    ...(allowAdd && !searching ? [{ add: true }] : []),
    ...matches,
  ]
  const indexOf = (code) => rows.findIndex((row) => row.entry?.code === code)

  useEffect(() => {
    // jsdom has no scrollIntoView; a browser always does.
    list.current
      ?.querySelector('[aria-selected="true"]')
      ?.scrollIntoView?.({ block: 'nearest' })
  }, [active, open])

  useEffect(() => {
    if (!reselect.current) return
    reselect.current = false
    if (document.activeElement === box.current) box.current.select()
  })

  function settle() {
    reselect.current = true
    setTyped(null)
    setOpen(false)
    setActive(-1)
  }

  function pick(code) {
    if (code !== (value ?? '')) onPick(code)
    settle()
  }

  /** Take a row of the list: a value, the blank, or Add. */
  function choose(row) {
    if (row?.add) {
      settle()
      onAdd()
    } else if (row?.blank) pick('')
    else if (row?.entry) pick(row.entry.code)
  }

  /** Leaving the box: the highlighted value, a cleared one, or the one held. */
  function commit() {
    const row = rows[active]
    if (row?.entry || row?.blank) choose(row)
    else if (typed !== null && typed.trim() === '' && allowBlank) pick('')
    else settle()
  }

  function openWhole() {
    setOpen(true)
    if (typed === null) setActive(indexOf(value))
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) {
        openWhole()
        return
      }
      const step = e.key === 'ArrowDown' ? 1 : -1
      setActive((at) => Math.min(Math.max(at + step, 0), rows.length - 1))
    } else if (e.key === 'Enter') {
      // Enter in a form would otherwise submit it.
      e.preventDefault()
      if (open && rows[active]) choose(rows[active])
      else commit()
    } else if (e.key === 'Escape' && (open || typed !== null)) {
      // Escape here puts the value back; it does not close the dialog or
      // form the box sits in.
      e.preventDefault()
      e.stopPropagation()
      settle()
    }
    // Tab needs nothing of its own: leaving the box commits (`onBlur`).
  }

  return (
    <div className="reference-combo">
      <Box
        ref={box}
        rows={lines}
        role="combobox"
        aria-label={label}
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder ?? 'Type to find...'}
        value={typed ?? shown}
        disabled={disabled}
        accessKey={accessKey}
        aria-keyshortcuts={ariaKeyshortcuts}
        onMouseDown={(e) => {
          focusedByMouse.current = document.activeElement !== e.currentTarget
        }}
        onMouseUp={(e) => {
          if (focusedByMouse.current) e.preventDefault()
          focusedByMouse.current = false
        }}
        onFocus={(e) => e.target.select()}
        onClick={openWhole}
        onChange={(e) => {
          // A name is one line of text, however many it is shown on.
          const text = e.target.value.replace(/[\r\n]+/g, ' ')
          setTyped(text)
          setOpen(true)
          const found = find(text)
          onType?.(text)
          // The first match is highlighted, for Tab or Enter to take; with
          // the box emptied, nothing is, and leaving clears the value.
          setActive(text.trim() === '' || found.length === 0 ? -1 : 0)
        }}
        onKeyDown={onKeyDown}
        onBlur={commit}
      />
      {open && (
        <ul
          className="reference-combo-list"
          role="listbox"
          id={listId}
          aria-label={label}
          ref={list}
          // A click on the list keeps the focus in the box, so leaving it is
          // not mistaken for the click.
          onMouseDown={(e) => e.preventDefault()}
        >
          {rows.map((row, index) => (
            <li
              key={row.entry?.code ?? (row.add ? '+add' : '+blank')}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              onMouseMove={() => setActive(index)}
              onClick={(e) => {
                // Inside a <label>, a click would also reach the box and open
                // the list again.
                e.preventDefault()
                choose(row)
              }}
            >
              {row.blank && '--'}
              {row.add && '+ Add a new value...'}
              {row.entry && optionText(table, row.entry.label)}
              {row.match?.alias ? ` (${row.match.alias})` : ''}
              {row.entry?.is_active === false ? ' (retired)' : ''}
            </li>
          ))}
          {searching && matches.length === 0 && (
            <li className="muted" aria-disabled="true">
              nothing matches {typed.trim()}
            </li>
          )}
        </ul>
      )}
    </div>
  )
}
