// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useEffect, useRef, useState } from 'react'

import { inertSalesHtml } from './sales-html'

/**
 * The toolbar: label, the browser's editing command, and its value. The
 * commands are the ones whose result the server keeps
 * (`app.store_text`): bold, italic, lists, a heading, a quotation, and
 * back to a plain paragraph.
 */
const TOOLS = [
  ['Bold', 'bold'],
  ['Italic', 'italic'],
  ['Bulleted list', 'insertUnorderedList'],
  ['Numbered list', 'insertOrderedList'],
  ['Heading', 'formatBlock', 'h3'],
  ['Quotation', 'formatBlock', 'blockquote'],
  ['Paragraph', 'formatBlock', 'p'],
]

//: The addresses a link may go to; the server keeps no other.
const LINKABLE = /^(https?:\/\/|mailto:)/i

/**
 * Formatted text for the store's page of an item: a box the owner writes in
 * as in a word processor, with a toolbar, and an HTML view to write or paste
 * the markup itself.
 *
 * The box is the browser's own rich-text editing (`contentEditable`), so it
 * adds nothing to the console's download. What it writes is HTML, and the
 * server cleans it on save to the tags the store shows, so whatever a paste
 * brings in -- styles, fonts, pictures -- is dropped there rather than here.
 *
 * The box is left to the browser while it is being typed in: React sets its
 * content only when `value` arrives from outside (the item loading, the HTML
 * view), never back from its own typing, which would move the caret to the
 * start on every keystroke.
 */
export default function SalesDescriptionEditor({ value, onChange }) {
  const box = useRef(null)
  // The HTML the box last reported, so its own typing is not written back.
  const written = useRef(null)
  const [source, setSource] = useState(false)
  // The selection a Link press is about, kept while the address is typed.
  const range = useRef(null)
  const [linking, setLinking] = useState(false)
  const [address, setAddress] = useState('https://')
  const [linkError, setLinkError] = useState('')

  useEffect(() => {
    if (source || !box.current || value === written.current) return
    // Reduced first, in an inert document, to the tags the store keeps:
    // nothing in it can run in the console's own page.
    box.current.innerHTML = inertSalesHtml(value)
    written.current = value
  }, [value, source])

  function report() {
    const html = box.current.innerHTML
    written.current = html
    onChange(html)
  }

  /** Run one editing command on the box's selection. */
  function run(command, argument) {
    box.current.focus()
    // Not every browser (nor the test DOM) has the editing commands; there
    // is nothing to do without them, and the HTML view still works.
    if (typeof document.execCommand !== 'function') return
    document.execCommand(command, false, argument)
    report()
  }

  function startLink() {
    const selection = window.getSelection()
    range.current =
      selection && selection.rangeCount > 0
        ? selection.getRangeAt(0).cloneRange()
        : null
    setLinkError('')
    setAddress('https://')
    setLinking(true)
  }

  function addLink(e) {
    e.preventDefault()
    const href = address.trim()
    if (!LINKABLE.test(href)) {
      setLinkError('A link starts with https://, http:// or mailto:.')
      return
    }
    box.current.focus()
    const selection = window.getSelection()
    if (range.current && selection) {
      selection.removeAllRanges()
      selection.addRange(range.current)
    }
    if (typeof document.execCommand === 'function') {
      // With nothing selected, the address itself becomes the link's text.
      if (selection && selection.isCollapsed) {
        document.execCommand('insertText', false, href)
        const end = selection.getRangeAt(0)
        end.setStart(end.endContainer, Math.max(0, end.endOffset - href.length))
        selection.removeAllRanges()
        selection.addRange(end)
      }
      document.execCommand('createLink', false, href)
    }
    report()
    setLinking(false)
  }

  return (
    <div className="sales-editor">
      <div className="sales-toolbar" role="toolbar" aria-label="Formatting">
        {!source &&
          TOOLS.map(([label, command, argument]) => (
            <button
              key={label}
              type="button"
              className="link"
              // Pressing a button would move the focus, and the selection
              // with it, before the command runs.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => run(command, argument)}
            >
              {label}
            </button>
          ))}
        {!source && (
          <button
            type="button"
            className="link"
            onMouseDown={(e) => e.preventDefault()}
            onClick={startLink}
          >
            Link
          </button>
        )}
        <button
          type="button"
          className="link"
          aria-pressed={source}
          onClick={() => {
            setLinking(false)
            // The formatted box is a new, empty one when it comes back:
            // forget what the old one held, so it is filled.
            written.current = null
            setSource(!source)
          }}
        >
          {source ? 'Formatted view' : 'HTML view'}
        </button>
      </div>
      {linking && (
        <div className="sales-link row">
          <input
            aria-label="Link address"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') addLink(e)
              if (e.key === 'Escape') setLinking(false)
            }}
            autoFocus
          />
          <button type="button" onClick={addLink}>
            Add link
          </button>
          <button type="button" className="link" onClick={() => setLinking(false)}>
            Cancel
          </button>
          {linkError && <span className="error">{linkError}</span>}
        </div>
      )}
      {source ? (
        <textarea
          aria-label="Sales description HTML"
          className="sales-source"
          rows={8}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <div
          ref={box}
          className="sales-box"
          contentEditable
          suppressContentEditableWarning
          role="textbox"
          aria-multiline="true"
          aria-label="Sales description"
          tabIndex={0}
          // Enter starts a paragraph, which the store keeps, rather than the
          // `<div>` some browsers write by default.
          onFocus={() => {
            if (typeof document.execCommand === 'function') {
              document.execCommand('defaultParagraphSeparator', false, 'p')
            }
          }}
          onInput={report}
        />
      )}
    </div>
  )
}
