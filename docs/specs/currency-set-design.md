# Currency sets

Last revised: 2026-12-06.

## Why

Some notes are bought, kept and sold together because of how they relate:
two notes with the same serial number printed for different Federal Reserve
districts or at different facilities (a matched serial set), a run of
consecutive serials, a note and its star replacement. The owner wants such a
group recorded as a set while every note in it stays an ordinary note with its
own facts: serial, district, printing facility, plates, Friedberg number,
price.

An item of kind `set` cannot do this. It is one item built for coins: its set
forms are coin forms, its denomination and series lists are the coin lists,
and it has no note facts, which live in `currency_detail`, one row per item of
kind `currency`.

## Goals

- Notes can be grouped into a **currency set**. The set only groups: every
  note stays a held `currency` item with its own price, label, photographs
  and note facts, and is counted, valued and reported exactly as before.
- A set has a form (Matched Serial Set, Consecutive Run, Currency Set) and an
  optional name and notes.
- Its notes may come from different purchases.
- The set can **share a price** across its notes: the notes' combined cost is
  divided evenly as a starting point, then the owner adjusts each note for its
  quality. The combined cost never changes, so no purchase's total moves.
- The item editor of a note shows its set and the other notes in it, and puts
  a note in a set or takes it out.

## Non-goals

- Coin sets with members. A mint set stays one item of kind `set`; its form
  list offers only coin forms.
- Selling a set as one offer. A sales lot already does that; a set does not
  enforce it.
- A label for the set itself. Each note keeps its own label.

## Design

### Storage

A new table, `item_set`: `id`, `set_form_id` (a currency form, required),
`name`, `notes`, `created_at`. A note belongs to at most one set through
`inventory_item.item_set_id` (nullable, `ON DELETE SET NULL`, indexed).

Because the set holds nothing of its own (no cost, no purchase, no status),
no count, total or report changes: the notes are the held items, as they were.

### Set forms by kind

`set_form` gains `for_kind`, `coin` or `currency`. The five existing forms are
`coin`; three `currency` forms are added:

| Code | Label | Meaning |
|---|---|---|
| `matched_serial_set` | Matched Serial Set | the same serial on notes from different districts or facilities |
| `consecutive_run` | Consecutive Run | serials that follow one another |
| `currency_set` | Currency Set | any other group of notes |

An item of kind Set is offered only the `coin` forms; a currency set only the
`currency` forms. These forms describe facts, not a publisher's arrangement,
so `docs/reference-data.md` allows them.

### API (`/api/item-sets`, admin only)

| Route | Does |
|---|---|
| `GET /api/inventory/{item_id}/item-set` | the note's set with its notes, or null |
| `POST /api/inventory/{item_id}/item-set/join` | put the note in the set of the note with this item code |
| `POST /api/item-sets` | make a set: form, optional name, two or more notes |
| `PATCH /api/item-sets/{id}` | change form, name or notes |
| `POST /api/item-sets/{id}/members` | add notes |
| `DELETE /api/item-sets/{id}/members/{item_id}` | take a note out; a set left empty is deleted |
| `DELETE /api/item-sets/{id}` | take every note out and delete the set |
| `POST /api/item-sets/{id}/prices` | share a price (below) |

Notes are named by id or by item code, as a person types them (any case,
spaces trimmed). A member must be a live `currency` item in no other set;
anything else is refused with a message naming the item. Joining and leaving are logged in
the item's change log as `item_set`.

### Sharing a price

`POST /api/item-sets/{id}/prices` takes the notes to share among and either
`equal` or each note's new item cost. The notes must all be on one purchase,
since cost moves between them and a purchase's total must not change; a set
with notes from two purchases shares within each purchase separately. The new
costs must add up to the notes' current combined item cost, to the cent.
Shipping is re-divided in proportion to the new costs, with the same
allocation the lot split uses (`app.allocation.allocate`), so it too
reconciles to the cent. Each changed cost is logged as an ordinary edit.

### The editor

A saved note's editor shows a **Set** panel:

- Not in a set: **Put in a set**: start a new set (form, optional name, more
  notes by item code) or join the set of another note, by its item code.
- In a set: the form and name, every note in it (item code, serial, district
  or facility, cost) each opening that note, **Share price**, and **Leave
  set**.

**Share price** opens a dialog per purchase: each note's cost, prefilled with
an even share, editable, with the running total against what it must equal.

## Migration

One Alembic revision: `set_form.for_kind` (not null, default `coin`, checked
to `coin` or `currency`), the three new rows, the `item_set` table and
`inventory_item.item_set_id`. Existing data needs nothing.

## Testing

- Making, joining, leaving and deleting a set, and each refusal: a coin, a
  deleted item, a note already in another set, a coin form.
- Sharing a price keeps the notes' combined cost and shipping to the cent,
  refuses notes on different purchases, and logs each change.
- Counts and totals of a purchase are the same before and after its notes are
  grouped.
- An item of kind Set is offered only coin forms.
- Backup and restore keep the set and its links.
