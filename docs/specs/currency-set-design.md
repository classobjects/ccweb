# Currency sets

Last revised: 2026-12-06. Status: proposed, awaiting the owner's approval.

## Why

Some notes are bought, kept and sold together because of how they relate:
two notes with the same serial number printed for different Federal Reserve
districts or at different facilities (a matched serial set), a run of
consecutive serials, a note and its star replacement. The owner wants such a
group recorded as one set while every note in it keeps its own facts: serial,
district, printing facility, plates, Friedberg number.

Today a set cannot do this. An item of kind `set` is built for coins:

- its set forms are coin forms only (Mint Set, Proof Set, Silver Proof Set,
  Prestige Set, Coin Set);
- its denomination and series lists are the coin lists;
- it has no note facts. Those live in `currency_detail`, one row per item of
  kind `currency`, and a set item never has one.

So a group of notes is entered now as separate `currency` items on the same
purchase, with the price divided by hand, and nothing records that they
belong together until they are put in a sales lot.

## Goals

- A **currency set** is one held item: one price, one storage location, one
  holder label, sold as one.
- Each note in it is an ordinary `currency` item with its full note facts,
  editable in the usual note editor, with the Friedberg lookup, fancy-serial
  rules and `SerialPair` working as they do for any note.
- A currency set's own lists (set form, denomination, series) are currency
  lists, never coin lists.
- Notes already entered separately (as the owner did for the 2026-12-06 pair)
  can be gathered into a set afterwards, and a set can be broken up into
  separately held notes again.
- Counts, cost and value are never doubled: a set and its notes are counted
  once.

## Non-goals

- Coin sets with members. A mint set stays one item with no per-coin rows. The
  design leaves room for it (members are just child items), but nothing here
  changes coin sets.
- A set of sets.
- Members from different purchases in one set (see Open questions).

## Design

### Storage: a set is a parent, its notes are children

No new table. A currency set is an `inventory_item` of kind `set`. Each note
in it is an `inventory_item` of kind `currency` with its own `currency_detail`
row and `parent_item_id` pointing at the set. That is the link a broken-up lot
already uses.

Three states, told apart by the parent's `split_at`:

| Parent | `split_at` | Children | Who is held, and counted |
|---|---|---|---|
| A lot never split | null | none | the parent |
| A lot broken up | set | the pieces | the children (unchanged rule) |
| **An intact currency set** | null | the notes | **the parent**; its notes are members, not held items |

A child of a parent whose `split_at` is null is a **member**. Today's
`live_item()` (`backend/app/live.py`) already leaves out soft-deleted rows and
split parents. A new predicate beside it, `held_item()`, is `live_item()` and
not a member. Every inventory count, cost,
value, weight and report total uses it. This is the change with the most
reach and the most risk (see Testing).

### Set forms by kind

`set_form` gains a column `for_kind` (`coin` or `currency`), and three
currency forms:

| Code | Label | Meaning |
|---|---|---|
| `matched_serial_set` | Matched Serial Set | the same serial on notes from different districts or facilities |
| `consecutive_run` | Consecutive Run | serials that follow one another |
| `currency_set` | Currency Set | any other group of notes |

The existing five rows become `for_kind = 'coin'`. The editor offers a set's
forms by the kind of its members, and a currency set's denomination and series
pickers use the currency lists. These forms describe facts, not a publisher's
arrangement, so `docs/reference-data.md` allows them.

### Entering a set

On a purchase, the owner enters an item of kind Set and picks a currency set
form. The editor then shows **Notes in this set**: a list of its members, each
a line (serial, district or facility, Friedberg number) that opens the normal
note editor, and **Add a note**. A new member starts from the set's
denomination and series and from the previous member:

- matched serial set: the same serial, district and facility left blank;
- consecutive run: the next serial;
- currency set: nothing copied but denomination and series.

### Gathering and breaking up

- **Make a set from these:** on a purchase, choose two or more of its
  `currency` items. This creates the set parent on the same purchase, makes
  them its members, and moves their prices onto the set as their sum. Each
  member keeps the price it had as its share, recorded for break-up.
- **Break up:** the existing split, applied to a set: the parent gets
  `split_at`, and its members become held items. Their cost is the share
  recorded on each, or the set's price divided equally where none was
  recorded. The owner can correct either before confirming.

Both are recorded in `field_changes`, as detach and split already are.

### Price

The set holds the purchase price, as a lot does until it is split. Members
hold no cost while the set is intact; each may hold a **share**, the part of
the price it would take on break-up. Shares, when given, must add up to the
set's price; the editor says so when they don't.

### Serial attributes

- `consecutive` stays underived on a single note. On a Consecutive Run set it
  is derived when the members' serials do follow one another, and is
  reported as a problem when they don't.
- A Matched Serial Set is checked the same way: all members share a serial,
  and differ in district or facility.

### Labels, descriptions, search, selling

- **Label:** a set already prints on the SL564 currency sheet. Its lines
  become the set form and a line per note (serial, district or facility),
  shortened to fit. Members get no labels of their own while the set is
  intact.
- **Suggest description:** names the set form, denomination and series once,
  then each note's serial and district or facility.
- **Search:** finding a note by serial finds its set too. The Currency view
  shows a member with "in set S-1234" linking to the set.
- **Selling:** the set is offered and sold as one. A member cannot be offered
  or put in a sales lot on its own; the for-sale guards refuse it with a
  message naming the set.

## Migration

One Alembic revision:

- `set_form.for_kind` (not null, default `coin`), and the three new rows;
- no change to `inventory_item`: `parent_item_id` and `split_at` exist.

Existing data needs nothing: no set has members today.

## Testing

- `held_item()` against each of the three states, and every report total
  that counts or adds money run on a collection containing an intact set,
  a broken-up set and a split lot. The counts and money must equal those of
  the same notes held separately.
- Gather, then break up, round-trips the notes' prices exactly.
- The editor offers only currency forms and lists for a currency set.
- A member refused from a sales lot and from an offer.
- Backup and restore keep members linked (`backup.py` already orders parents
  before children for `parent_item_id`).

## Open questions for the owner

1. Price on the set with optional shares (as above), or each note keeps its
   own price and the set is only a grouping?
2. May a set hold notes from different purchases? Gathering is limited to
   one purchase here, because a set has one purchase order.
3. Should members also get their own labels, for notes kept in separate
   holders inside one box?
