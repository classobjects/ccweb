# Catalog numbers

Last revised: 2026-12-14.

## Why

Most notes in the collection carry a Friedberg number, and the Fr# field is
built around it. But some items are described by other catalogs: an 1863
North Carolina bond by its Criswell number (NC-125), an obsolete bank note
by Haxby, a world note by Pick, a world coin by KM. The owner wants those
recorded, found and shown as readily as a Fr#.

The Fr# field cannot hold them. It is not text: it links the note to a row of
the note catalog (`friedberg_number`), which carries the note's type, series,
seal and signatures. Its form is checked (`app/fr_format.py`), and the
district, star and 1929 National type are read out of it. A Criswell number
would be refused there, or would put a row in the note catalog that
describes no note.

## What an item holds

Any item, of any kind, holds any number of catalog numbers. Each is:

- a **catalog**, from the `catalog` vocabulary: Criswell, Haxby, Pick,
  KM (Krause), Red Book, Sheldon, Overton and Ball to start with. The owner
  adds others on the Lists page, or from the editor's picker;
- a **number**, text as the catalog prints it, trimmed, up to 64
  characters. Nothing reads a meaning out of it.

The same number appears once per catalog on one item
(`uq_item_catalog_number`). They are kept in the order they were recorded.

A note's Friedberg number is not one of these. It stays its own field, with
everything built on it. Friedberg is not in the `catalog` vocabulary.

Only catalog names are shipped. Each number is typed by the owner for their
own item, a fact about that item, so the reference-data rule allows it
(`docs/reference-data.md`); no catalog's numbering is loaded.

## Storage

- `catalog`: a reference table (code, label, sort order, active, source),
  seeded from `backend/data/reference/classification.json` and by the
  migration that adds it.
- `item_catalog_number`: item, catalog, number. Deleted with its item; a
  catalog in use cannot be deleted.

## Editing

`PATCH /api/inventory/{id}` takes `catalog_numbers`, the item's whole set
as `[{catalog, number}]`; `[]` clears it, null is refused. A number already
held keeps its row. An unknown catalog is refused, and so is a retired one
unless the item already holds a number in it. Only a single-item edit sets
them; a bulk edit refuses the field by name. The item detail returns
`catalog_numbers` in the same shape.

The change is logged like any field. The field-by-field merge and the
change log compare the set by content, each entry with its keys in any
order (`same_value` in `app/field_changes.py`, `sameValue` in the editor's
`fieldMerge.js`). The history shows each entry by its catalog's name:
Criswell NC-125.

The editor shows one row per number, a catalog picker and a number box,
with Remove on each and Add catalog number below. A new row starts in the
first catalog of the list. A row left with no number is not sent.

## In the description

**Suggest description** (`app/item_descriptions.py`) says an item's catalog
numbers as a sentence of their own, by catalog name, after a note's
Friedberg number and before its certificates: "Fr 1921-L. Criswell
NC-125, Pick 123a. Cert #8012345-001." It reads the numbers the form
shows, saved or not, and a Friedberg number chosen or cleared but held for
Save (`friedberg` in the suggest request). In the editor the
certificate, catalog and Fr# fields come before the description.

## Finding and showing

- **Catalog number** filter, on both inventory views: all or part of any
  catalog number, with the catalog's code or name or without either.
  Dashes and spaces are ignored, so NC125, Criswell NC-125 and Krause 112
  all find theirs. It has no keyboard letter: every free letter of its
  label is taken on one view or the other.
- The Currency list's **Fr# / catalog** column shows the Friedberg number,
  or for a note with none its first catalog number (Criswell NC-125). It
  sorts as the Fr# does; a note with only another catalog's number sorts
  after those with one.
