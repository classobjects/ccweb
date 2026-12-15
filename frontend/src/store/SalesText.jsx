// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/**
 * An item's sales description: the formatted text the owner writes in the
 * item editor, shown under the item's heading.
 *
 * It is HTML and is put on the page as HTML. That is safe only because the
 * API never serves it uncleaned: `app.store_text.clean_sales_html` rebuilds
 * it from a short list of tags (paragraphs, emphasis, lists, two heading
 * sizes, quotations and web or mail links) both when it is saved and when
 * the catalog sends it. Nothing else is put on a store page this way.
 */
export default function SalesText({ html }) {
  if (!html) return null
  return <div className="sales-text" dangerouslySetInnerHTML={{ __html: html }} />
}
