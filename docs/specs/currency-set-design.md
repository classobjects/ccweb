# Currency sets

Last revised: 2026-12-18.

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
- A set has a form (Matched Serial Set, Sequential Currency, Currency Set) and an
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

Table `item_set` (`ItemSet` in `app/models/core.py`): `id`, `set_form_id` (a
currency form, required), `name`, `notes`, `created_at`, `updated_at`. A note
belongs to at most one set through `inventory_item.item_set_id` (nullable,
`ON DELETE SET NULL`, indexed).

Because the set holds nothing of its own (no cost, no purchase, no status),
no count, total or report reads it: the notes are the held items.

### Set forms by kind

`set_form.for_kind` is `coin` or `currency` (checked by
`ck_set_form_for_kind`). The five coin forms (mint set, proof set, silver
proof set, prestige set, coin set) are `coin`; three are `currency`
(`backend/data/reference/classification.json`):

| Code | Label | Meaning |
|---|---|---|
| `matched_serial_set` | Matched Serial Set | the same serial on notes from different districts or facilities |
| `consecutive_run` | Sequential Currency | serials that follow one another |
| `currency_set` | Currency Set | any other group of notes |

An item of kind Set is offered only the `coin` forms; a currency set only the
`currency` forms. These forms describe facts, not a publisher's arrangement,
so `docs/reference-data.md` allows them.

### API (`app/routers/item_sets.py`, admin only)

| Route | Does |
|---|---|
| `GET /api/inventory/{item_id}/item-set` | the note's set with its notes, or null |
| `POST /api/inventory/{item_id}/item-set/join` | put the note in the set of the note with this item code |
| `GET /api/item-sets/{id}` | one set with its notes |
| `POST /api/item-sets` | make a set: form, optional name, two or more notes |
| `PATCH /api/item-sets/{id}` | change form, name or notes |
| `POST /api/item-sets/{id}/members` | add notes |
| `DELETE /api/item-sets/{id}/members/{item_id}` | take a note out; a set left empty is deleted |
| `DELETE /api/item-sets/{id}` | take every note out and delete the set |
| `POST /api/item-sets/{id}/prices` | share a price (below) |

Notes are named by id or by item code, as a person types them (any case,
spaces trimmed). A member must be a live `currency` item in no other set;
anything else is refused with a message naming the item. Joining and leaving
are logged in the item's change log as `item_set`.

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

A saved note's editor shows a **Set** panel (`ItemSetPanel.jsx`). Its changes
save at once through the set API, not with the editor's Save. It offers the
currency forms from the server's `set_form` list, so a form renamed or added
in the console appears there by its current name.

- Not in a set: **Start a** *form* **with notes** *item codes* (**Start
  set**), or **join the set of** another note by its item code (**Join**).
- In a set: the form and name, and every note in it (item code, serial,
  district or facility, cost, order), each opening that note; **Add notes**
  by item code; **Leave set**; and one **Share price** button for each
  purchase holding two or more of its notes.

**Share price** shows that purchase's notes, each cost prefilled with an
even share and editable, and refuses to save until the shares add up to
what the notes cost together. The editor re-reads the note afterwards,
since its own cost may have moved.

Tests: `backend/tests/test_item_sets.py` and `ItemSetPanel.test.jsx`.
