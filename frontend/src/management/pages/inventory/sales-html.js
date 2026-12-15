// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/**
 * The tags a sales description keeps -- the same list the server's
 * `app.store_text` keeps. Anything else is unwrapped to its text, or
 * dropped with its content when that content is not text for a reader.
 */
const ALLOWED = new Set([
  'P',
  'BR',
  'STRONG',
  'B',
  'EM',
  'I',
  'U',
  'UL',
  'OL',
  'LI',
  'H3',
  'H4',
  'BLOCKQUOTE',
  'A',
])
const DROPPED = new Set([
  'SCRIPT',
  'STYLE',
  'IFRAME',
  'OBJECT',
  'EMBED',
  'TEMPLATE',
  'TEXTAREA',
  'SVG',
  'MATH',
  'NOSCRIPT',
])
const LINKABLE = /^(https?:\/\/|mailto:)/i
// Blocks not kept whose text is a block of its own: each becomes a
// paragraph, as on the server, so a line typed after Enter (a `<div>`)
// does not run into the one before.
const AS_PARAGRAPH = new Set([
  'DIV',
  'H1',
  'H2',
  'H5',
  'H6',
  'PRE',
  'SECTION',
  'ARTICLE',
  'HEADER',
  'FOOTER',
  'ASIDE',
  'MAIN',
  'NAV',
  'ADDRESS',
  'FIGURE',
  'FIGCAPTION',
  'DL',
  'DT',
  'DD',
  'TABLE',
  'TR',
])

function clean(node) {
  for (const child of [...node.childNodes]) {
    if (child.nodeType === Node.TEXT_NODE) continue
    if (child.nodeType !== Node.ELEMENT_NODE) {
      child.remove()
      continue
    }
    const tag = child.tagName.toUpperCase()
    if (DROPPED.has(tag)) {
      child.remove()
      continue
    }
    clean(child)
    if (AS_PARAGRAPH.has(tag)) {
      const paragraph = child.ownerDocument.createElement('p')
      paragraph.append(...child.childNodes)
      child.replaceWith(paragraph)
      continue
    }
    if (!ALLOWED.has(tag)) {
      child.replaceWith(...child.childNodes)
      continue
    }
    const href = tag === 'A' ? (child.getAttribute('href') ?? '').trim() : ''
    for (const name of child.getAttributeNames()) child.removeAttribute(name)
    if (tag === 'A') {
      if (LINKABLE.test(href)) child.setAttribute('href', href)
      else child.replaceWith(...child.childNodes)
    }
  }
}

/**
 * The sales description reduced, in the browser, to what the store keeps,
 * before the editor puts it in its live box.
 *
 * The server cleans it on save, but the editor shows HTML before any save:
 * what the HTML view holds, and an item's text written by a workbook
 * restore without passing through the editor's schema. It is parsed in a
 * separate, inert document, where no script runs and no picture loads, and
 * written out again with every attribute gone but a link's address -- so an
 * `onerror` never reaches the console's own page.
 */
export function inertSalesHtml(html) {
  if (!html) return ''
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  clean(doc.body)
  return doc.body.innerHTML
}
