# The shop's item page

**Date:** 2026-12-15

## Intent

The shop's page of an item reads like a catalog entry. The item's own
description is its heading, and a formatted sales description under it says
what makes the piece worth buying. The page offers everything a buyer may do
with it: buy it now, add it to the cart, make an offer, ask a question, and
copy the page's address to come back to. A sold item stays visible, marked
SOLD, and the catalog can hide sold items. A **Contact us** page gives the
shop's email address and phone number.

Non-goals: questions by email (the on-site Messages thread is the one way to
ask, and the Contact page's email address is a plain mail link), a rich-text
editor library.

## The item: two new fields

- `inventory_item.store_title` (up to 500 characters, empty by default): the
  page's heading when the owner wants other wording than the description.
- `inventory_item.sales_description` (HTML, empty by default): the text
  under the heading. Up to 20,000 characters once cleaned; up to 400,000
  are accepted before cleaning, so a paste heavy with styles is measured
  by what is kept.

**The heading** of an item's page is the listing's own title, else the
item's store title, else its description, else the seller's title
(`app.store_text.item_heading` after `listing.title`). Messages name a
listing the same way. The Offer dialog's suggested title is the store title,
else the description, else the title composed from the item's facts
(`app.offer_titles`).

**In the item editor**, a **Store** group holds both:

- Store title, empty while it has no wording of its own, with the
  description shown greyed in it. Going into it fills in a copy of the
  description to change; passing through untouched leaves no change, and a
  copy saved unchanged is saved empty, so the store keeps following the
  description.
- Sales description: the browser's own rich-text editing (`contentEditable`)
  with buttons for bold, italic, bulleted and numbered lists, a heading, a
  quotation, a plain paragraph and a link (web or mail addresses only), and
  an HTML view to write or paste markup.

## Safety of the sales description

It is HTML on a public page, so it is cleaned by
`app.store_text.clean_sales_html` whenever it is saved
(`InventoryItemUpdate`) and again whenever the catalog serves it, since a
workbook restore writes the column without passing the schema. Cleaning
rebuilds the text from a parse rather than filtering it: only `p`, `br`,
`strong`, `b`, `em`, `i`, `u`, `ul`, `ol`, `li`, `h3`, `h4`, `blockquote`
and `a` are written, every text is escaped, a link keeps only an `http`,
`https` or `mailto` address (and is written with `rel="nofollow noopener"`
and `target="_blank"`), and `script`, `style`, `iframe` and the like are
dropped with their content. A block that is not kept -- `div`, which a
browser writes for each Enter, `h1`, `pre`, a table row and the like -- is
written as a paragraph, so its text does not run into the next; the editor
also asks the browser for paragraphs on Enter. Text that is only empty tags
is saved as empty.

The console's editor reduces the HTML the same way in the browser before it
puts it in its live box (`sales-html.js`, parsed in an inert document), so
nothing in a restored or pasted description runs in the console either.

## The shop

- **The item page:** the heading; the picture, with a SOLD band across it
  once sold (an empty frame carries the band where there is no picture);
  price and stock; the listing's own description, where it is not the
  heading again; the sales description; the details. A lot's page shows
  the listing's description, and each coin with its own heading and sales
  description.
- **Buttons:** **Buy now** adds the item unless it is in the cart already
  and opens the cart, where checkout is. **Add to cart** adds one. **Make an
  offer** and **Ask a question** are as before. **Copy URL** copies the
  page's address and says "Copied", or shows the address to copy by hand
  where the browser refuses the clipboard. A sold item offers no Buy now,
  Add to cart or Make an offer.
- **The catalog:** a sold card has the SOLD band over its picture and no Add
  to cart. The filter that was "In stock only" is **Hide sold items**, off
  by default, so sold items show with their band.
- **Sold** is the entry's `is_sold`: no stock left, or the listing ended
  sold. A single item's listing stays active at zero stock after a sale in
  the shop; a sale on a marketplace, and the sale of a lot, end the listing
  with `end_reason = sold`.
- **Sold pages stay public.** The shop serves a store listing that is active
  or ended sold, to anyone, so a buyer's link keeps working; it shows the
  item, Sold and the price, never the buyer, the platform or the date. A
  withdrawn or paused listing is a 410 to everyone but an administrator, and
  another platform's listing is a 404. Ids are sequential, so every sold
  page can be walked; the owner accepted that, since each was public while
  for sale (`marketplace-listings-design.md`, Decisions). **Hide sold
  items** hides both kinds.
- **Contact us**, in the menu: the email address as a `mailto:` link and the
  phone number as a `tel:` link, from the build settings `VITE_SHOP_EMAIL`
  and `VITE_SHOP_PHONE`. A North American number written `+18605550100` is
  shown `+1 860-555-0100`. Either line is left out when unset.

## Schema

Revision `b8e3d5a1c7f4` adds the two columns and rebuilds `public_catalog`:
its `title` follows the heading rule above, and it carries
`sales_description` in place of `description`.
