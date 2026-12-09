# Overview

Last revised: 2026-12-08.

What this software is, the problem it solves, and how it is built, in
short. It is for someone deciding whether to use it, contribute to it, or
learn from it. The detail is in [architecture.md](architecture.md) and the
documents it links to.

## What it is

An inventory and sales system for a coin and paper-money business. It suits
one person or a small shop that holds several thousand items and sells them
in their own web store and on outside platforms (eBay, Whatnot, auction
houses). It has two parts:

- a **management console**, where the owner records purchases, receives
  and attributes items, photographs them, offers them for sale, records
  sales and runs reports; and
- a **shop**, where customers browse what is for sale, register and order.

It was written for a real collection being turned into a business. It is
published so that others in the same position can run it, adapt it, or
borrow its ideas.

## The problem

A collection kept in a spreadsheet answers "what do I have". A business has
to answer three harder questions. Every design decision here serves one of
them:

1. **What exactly is this item?** A numismatic buyer knows MS63 from AU58,
   a 1929 National from a 1929 Federal Reserve Bank Note, a proof from a
   business strike. Items are described in the hobby's standard terms:
   the US Mint's, then the grading services'. The system checks a
   description against the facts it can, such as the series a year allows,
   the signatures a note's series must carry, and the metal a date was
   struck in.
2. **What did it cost?** Cost basis must survive for years, and for tax. An
   item bought as one of twenty in a lot still traces to its share of that
   purchase, to the penny, tax and shipping included.
3. **Is it available?** An item is never sold twice or offered in two
   places at once. The database enforces this however the item is offered:
   alone or in a lot, in the shop, on a platform, or in an auction.

What it does **not** do -- run bidding, take payments, ship a publisher's
numbering -- is equally deliberate
([What this system does not do](project-purpose.md#what-this-system-does-not-do)).

## How it works, in brief

- **Purchases to stock.** A purchase is recorded with its items. Each item
  gets a permanent code (`CC-000123`). When the parcel arrives, the items
  are received into a storage location. A lot can be split into pieces
  whose costs add up exactly.
- **Description.** The item editor holds every change until Save, detects
  concurrent edits, and records each change in the item's History. Passes
  -- corrections run from the command line -- fill blanks from facts
  (series, composition, signatures, weights). They never overwrite anything
  a person typed.
- **Photographs** are stripped of all metadata on the way in and served
  only as generated renditions. This and the other rules every feature
  keeps are in
  [Constraints that apply everywhere](project-purpose.md#constraints-that-apply-everywhere).
- **Selling.** Items are offered in the shop or on a platform, alone or in
  sales lots. Offering an item elsewhere pauses its shop listing. A sale
  records buyer, price and fees. An auction is assembled, consigned and
  settled here, while the platform runs the bidding.
- **Reports** cover the collection, data quality, purchasing, selling and
  money, on screen or as a workbook.
- **Backups** copy the whole database and its photographs every day, and
  prove each copy by restoring it
  ([Backing up and restoring](system-administration.md#backing-up-and-restoring)).

## How it is built

A FastAPI backend and two React applications, the shop and the console,
over one PostgreSQL database, with Caddy in front in production
([the stack](../README.md#stack)). It runs on Windows 11 and Ubuntu LTS,
for development and for hosting. Every operational script exists for both.

The quality gate covers formatting, lint, types, about 4,100 backend and
1,700 frontend tests, and a check that the shop bundle carries none of the
console. It is at zero findings, so any new finding is a real one
([code-quality.md](code-quality.md)).

## Where to go next

- [project-purpose.md](project-purpose.md) -- the rules every design
  follows.
- [architecture.md](architecture.md) -- the components and how a request
  travels through them.
- [README.md](../README.md) -- the developer's entry point: setup, layout,
  API, and the index of every other document.
