# Holder labels, serial patterns and fancy-serial lookups

*2026-11-12. The labels spec: what the console does.*

Four pieces, and the passes that bring the existing records up to date.
Each piece is useful on its own; each later one uses what the earlier ones
record.

1. **A description written on save** when the item has none.
2. **Serial patterns derived on save**, with Ladder split into three, and
   the Series 2013 and 1995 $1 star duplicates flagged.
3. **Two lookup buttons on a note** for mycurrencycollection.com, and two
   fields for what the owner reads there.
4. **Printed labels** for coin flips, currency holders and sets, with a
   print batch.
5. **Reviewing the existing records**: serial attributes and descriptions
   brought up to date.

## Why

The owner is re-holdering the collection and wants every holder labeled in
print rather than by hand. On hand: about 4,500 coins in flips (at most 29
sheets of SL597), 1,370 notes and 775 sets (at most 21 sheets of SL564);
fewer once items already sold are left out.

A label must say what the piece is at a glance:

- the item's number, so it can be found in the console;
- what makes it worth a look. For notes that includes fancy-serial
  designations and a "coolness" figure, which collectors use. Section 3
  gives the record the fields that hold them.

Success: the whole collection labeled in one run of about 50 sheets. After
that, a sheet at a time as items arrive or change, without:

- labeling anything twice;
- missing anything;
- wasting the unused part of a sheet.

## Goals, non-goals, anti-goals

**Goals**

- Labels on two sheetlabels.com products, printed on the owner's Epson
  inkjet from the console.
- A whole-collection run, and a small batch of items gathered beforehand.
  Each can start at any cell of a part-used sheet.
- The system knows which items carry a current label **on the holder**:
  printed, and then confirmed applied.
- Fancy-serial designations that follow from the serial are recorded
  without anyone typing them.
- An item saved with an empty description gets one.

**Non-goals**

- Barcodes or QR codes: they do not fit the coin label. None on any label.
- The 4" x 6" label printer.
- Fetching anything from mycurrencycollection.com.

**Anti-goals** -- a build that does these has failed even if it works:

- Text that runs onto a neighboring label when the printer drifts a little.
  SL564 labels touch edge to edge.
- Marking items labeled when the sheet did not print correctly.
- Counting an item labeled while its label is still on the sheet. A printed
  label is not an applied one, and *Not labeled* must be a list the owner can
  trust when picking up the next coins.
- The software fetching, parsing or storing a website's results. This is
  forbidden by `docs/reference-data.md`: the owner reads the page and types
  what they choose to record.
- A derived attribute coming back after the owner removed it.

## 1. A description written on save

`app/item_descriptions.py` writes a description from an item's fields
(`suggested_description`). The item editor's **Suggest description** button
uses it.

**The rule.** On the item editor's saves -- `POST /api/inventory` and `PATCH
/api/inventory/{id}` -- the description the item would be left with may be
empty or only whitespace. Then the save stores `suggested_description` of the
item as saved, in the same transaction (`_fill_blank_description`, called
after `refresh_items`).

- It applies to every item kind.
- A description the owner typed is never touched.
- The field change is recorded like any other (`app.field_changes`), under
  the person saving.
- It is done on the server, in those two endpoints only. Bulk edit, receiving
  and splitting do not write descriptions, so a bulk move of 500 older items
  does not write 500 of them. The review in section 5 handles the items
  already saved without one.
- The description is written after the save's derived links (section 2), so
  it names the designations the same save derived.

## 2. Serial patterns derived on save

`app/serial_patterns.py` derives Star, Solid, Binary, Trinary, Radar,
Super Radar, Repeater, Super Repeater, Bookends, Flipper, Rotator, Double
Quad, Ladder, Scattered and Partial Ladder, Quad, 5 to 7 in a row, 5 and 6
of a Kind, Birthday, Low Serial, High Serial and Fancy Serial from a note's
serial, and Duplicate Serial (below). Each is a derived link (`derived_by`
`serial_pattern`), which a person may remove and which then stays removed.
The same module derives ZIP Code and District ZIP.

Every save of an item derives them in the save's own transaction, taking
back what the note no longer earns, and a batch pass runs the same rules
over the records already stored (section 5). How and when they are derived,
and the eight-digit rule, are in
[Item attributes](item-attributes-design.md#2-item-attributes), under
*Derived links*. The definitions below are those the labels print.

**Ladder is three attributes.** The owner's definitions, checked against the
Banknote Serial Checker guide
(https://banknoteserialchecker.com/us/guides/collectable-fancy-and-special-serial-numbers/;
the owner also points to its index, https://banknoteserialchecker.com/sitemap/,
as a reference for these terms):

| Attribute | Rule | Earns it | Does not |
|---|---|---|---|
| Ladder (`ladder`) | All eight digits step by one, up or down; running past 9 to 0 or past 0 to 9 counts ("run through" ladder) | 12345678, 87654321, 67890123, 32109876 | |
| Scattered Ladder (`scattered_ladder`) | Eight distinct digits that would form a ladder (run through included), in any other order. Alias: Broken Ladder | 31452786 | 12345678 (a Ladder) |
| Partial Ladder (`partial_ladder`) | Not a Ladder, and either (a) a stretch of five or more consecutive positions whose digits step by one in **one direction** throughout, up or down, running past 9 to 0 or past 0 to 9 allowed, or (b) the serial is four pairs of the same digit -- `aabbccdd` -- whose four digits are consecutive, running past 9 to 0 allowed, in any order | (a) 00001234, 81234567, 12345567, 12345679, 89012xxx; (b) 00112233, 33112200, 99001122 | 10203040, 11111112, 12321xxx (changes direction) |

- A note may earn Scattered and Partial both; both are recorded.
- Both are digit patterns, so each adds Fancy Serial, as the others do.
- Both are seeded in `backend/data/reference/attribute.json` in the `serial`
  group, `applies_to` currency, beside Ladder.
- Broken Ladder is a `reference_alias` of Scattered Ladder.
- They are terms in common use, so they may ship (`docs/reference-data.md`).

**Runs of one digit are four attributes** (the owner's rule): one digit
repeated in a row, named by the length of the serial's longest run.

| Attribute | Longest run is exactly | Earns it | Does not |
|---|---|---|---|
| Quad (`quad`) | 4 | 12555578, 00001234 | 11112222 (a Double Quad) |
| 5 in a row (`5_in_a_row`) | 5 | 12222256 | |
| 6 in a row (`6_in_a_row`) | 6 | 37777771 | |
| 7 in a row (`7_in_a_row`) | 7 | 11111112 | 55555555 (a Solid Serial) |

- A note earns one of them at most: a run of 6 is not also 5 in a row.
- A Double Quad is not also a Quad: its two runs of 4 are what it is named
  for.

**One digit five or six times is 5 of a Kind or 6 of a Kind** (the owner's
rule): the digit appears exactly that many times, and not all of them in a
row -- five in a row is 5 in a row, not 5 of a Kind.

| Attribute | One digit appears exactly | Earns it | Does not |
|---|---|---|---|
| 5 of a Kind (`5_of_a_kind`) | 5 times, not all in a row | 31323334, 24744441 | 12222256 (5 in a row) |
| 6 of a Kind (`6_of_a_kind`) | 6 times, not all in a row | 77077717, 22222132 | 37777771 (6 in a row) |

- They stack with the runs: 24744441 is a Quad and 5 of a Kind, 22222132 is
  5 in a row and 6 of a Kind.

**Five more by shape** (the owner's rules):

| Attribute | Rule | Earns it | Does not |
|---|---|---|---|
| Super Radar (`super_radar`) | A Radar whose six middle digits are one digit, not the ends' | 27777772 | 27733772 (a Radar), 88888888 (a Solid) |
| Super Repeater (`super_repeater`) | Two different digits, the pair four times | 45454545 | 45544554 (a Repeater), 88888888 (a Solid) |
| Bookends (`bookends`) | The first three digits again as the last three, and not a Repeater | 12358123 | 83549483 (two digits only), 12341234 (a Repeater) |
| Flipper (`flipper`) | Every digit is 0, 1, 6, 8 or 9, so the number reads as a number upside down | 10110100, 99999999 | 16080897 |
| Rotator (`rotator`) | A Flipper that reads the same number upside down (6 and 9 trade places) | 69811869, 88888888 | 99999999 (reads 66666666) |

- The super forms stack with the plain ones: a Super Radar is a Radar too.
- A Rotator is always a Flipper too; both are recorded.

Flipper and Bookends are seeded under the codes and labels of rows the
owner made by hand in the console; a seed load leaves those rows as they
are.

All eleven are digit patterns, so each adds Fancy Serial. They are seeded in
`backend/data/reference/attribute.json` in the `serial` group, `applies_to`
currency.

**Duplicate Serial** (`duplicate_serial`; the owner's request). In 2014-2016
the Bureau of Engraving and Printing (BEP) printed the same 6,650,000 serials
of the Series 2013 $1 New York (B) star notes at both Washington and Fort
Worth.

A note is a Duplicate Serial when it is a Federal Reserve Note, face $1,
Series 2013, and its serial is `B` + eight digits + `*`, with the digits in

- 00000001 to 00250000, or
- 03200001 to 09600000.

The two ranges hold 250,000 and 6,400,000 serials, matching the BEP's count
of 6,650,000. Sources, which agree on both ranges:

- https://www.2013b.com/2021/10/welcome.html;
- https://project2013b2.com/ (a registry matching Washington and Fort Worth
  halves);
- https://www.numismaticnews.net/paper-money/duplicated-frn-serial-numbers
  (for the BEP's count).

One site, serialworth.com, gives 06400000 as the second range's end. That
does not match the count, so it is not followed.

How the attribute behaves:

- **Both halves of a pair are duplicates**, so the rule does not depend on
  where the note was printed. Which half it is, is already recorded:
  `currency_detail.printing_facility` (`dc` or `fw`, read from the face
  plate).
- **Group.** It is seeded in the `variety` group, `applies_to` currency, so
  it prints on the label's attributes line.
- **A derived link**, like the serial patterns: added on save, taken back if
  the serial or series is corrected out of the range, never re-added once a
  person removes it.
- **It may ship.** The ranges are a fact about a printing error, not a
  publisher's arrangement (`docs/reference-data.md`). They are kept as data
  with their sources beside them.

**Series 1995 too.** The same Numismatic News article's Table 1
(https://www.numismaticnews.net/uploads/MTc4MTgxMjk1MDk5MDk0NjMy/table1.jpg,
found by the owner) lists the Series 1995 $1 star printings whose serials
repeated an earlier run's. All were printed at Washington.

| District | Duplicated serials | How |
|---|---|---|
| New York (B) | `B00000001*` to `B00640000*` | four press runs (Sep 1995, May 1996, May 1997, Sep 1997) each began at B00000001*; their overlaps cover these 640,000 serials, the first 320,000 printed four times |
| Atlanta (F) | `F09856001*` to `F10240000*` | two Aug 1996 runs overlapped: 384,000 serials |

A Federal Reserve Note, face $1, Series 1995, whose serial falls in one of
these is a Duplicate Serial as well. Since all were printed at Washington,
the printing facility does not tell the copies apart.

**Existing notes** get Scattered Ladder, Partial Ladder and Duplicate Serial
from the review in section 5. The save rule keeps them current after.

## 3. Lookups on mycurrencycollection.com

Two buttons on a note's editor, beside the serial number. Each opens a new
browser tab. The site fills its results in with JavaScript; the software
never reads them.

| Button | Shown | Opens |
|---|---|---|
| **Check serial** | the serial has eight digits | `https://www.mycurrencycollection.com/reference/fancy-serial-number-checker/{the eight digits}` |
| **Star note lookup** | the serial has a `*`, and the face value and series year are known | `https://www.mycurrencycollection.com/reference/star-notes/lookup/{face value}/{series year}/{serial}` |

The owner's examples: `.../fancy-serial-number-checker/00003333`,
`.../star-notes/lookup/1/2021/F01011010*`.

How the address is built (`frontend/src/management/mcc-links.js`):

- **Face value** is the denomination's whole-dollar amount (`1`); a
  fractional note has none.
- **Series** is passed as its year digits alone (`2017` for 2017A, `1935`
  for 1935-D).
- **Serial** is as recorded, letters and star included, spaces removed.

Where the site cannot answer -- possibly a lettered series given as its
year, or a star at the start of the serial (`*12345678A`, older notes) --
the button is still shown and the site says so.

**Two fields on the note** (`currency_detail`). Each is typed by the owner,
and each has help text:

| Field | Type | Meaning |
|---|---|---|
| Coolness index | a percentage, 0 to 100, two decimal places, optional | the "Coolness Index" the checker shows |
| Star run size | a whole number above 0, optional | the size of the star note's print run, from the star lookup |

The help text, on each button's tooltip and each field, says:

- where the value comes from: mycurrencycollection.com. The Coolness Index
  is CoolNumbers.com's for-fun score, which the site says does not measure
  value.
- whom to ask about the site's data: dave@mycurrencycollection.com. This is
  the address the site publishes under *Anything else* on
  https://www.mycurrencycollection.com/contact. The owner checked it there;
  the page hides it from programs.

A typed value is a fact the owner recorded about their note, like a
certification number. It is stored per note, never seeded or shipped.

## 4. Printed labels

### The sheets

Both are US Letter, 8.5" x 11", from sheetlabels.com. The inkjet material
("Spectacle White Matte Inkjet") suits the Epson. Measured from the products'
pages (https://www.sheetlabels.com/labels/SL597,
https://www.sheetlabels.com/labels/SL564):

| | SL597 | SL564 |
|---|---|---|
| Label | 0.625" x 0.5", square (the owner's sheets) | 1.333" x 0.625", square |
| Grid | 10 across, 16 down: 160 | 6 across, 17 down: 102 |
| Top / bottom margin | 0.3345" | 0.188" |
| Left / right margin | 0.333" | 0.25" |
| Gap across / down | 0.176" / 0.1556" | 0 / 0 |
| Used for | coins | notes, sets, tubes and rolls |

The published figures do not sum to the sheet exactly. SL597's rows come to
11.003" down; SL564's columns come to 8.498" across (and its rows to
11.001"). Each cell's place is computed from the margins, label size and gaps
for that cell alone, so the difference does not accumulate across the sheet.

Cells are numbered left to right, top to bottom, from 1. The layouts are data
in one place (`app.labels`, and the `GET /api/labels/sheets` the page reads).
So a third product is a new entry, not new code.

### What each label says

Lines with nothing to say are left out, not printed blank.

The item's number prints without the prefix: `004521` for `CC-004521`,
`000412_02` for a piece of a split lot. `ITEM_CODE_PREFIX` and its dash are
removed and the zeros kept, so typing the printed number into the inventory
search finds exactly that item.

**Coin** (SL597), three lines -- the owner's list, without the series name:

```
004521
1921-S
Silver
```

- Line 2: the year, with the mint mark after a dash; a range of years as
  recorded; nothing for an item marked No date.
- Line 3: the metal's label name (`metal.label_name`: Clad for
  Copper-Nickel Clad and Manganese Brass, 24K Plate, ...), else its
  label. Set in Vocabulary; a name of about 9 characters fits.
- All three lines are bold.

**Note** (SL564):

```
000412  Fr 1613*  Cool 96.9%
Series 1935-D $1 Silver Certificate
Star Note · Wide · Partial Ladder
Cut error · Ink smear
```

- **Line 1:** number, Friedberg number, Coolness index. The Coolness index
  prints with one decimal place, or two when the second is not 0 (96.9,
  96.95). The Friedberg number
  prints when its status is `confirmed` or `proposed` (the owner's ruling),
  not `unknown` or `conflicting`.
- **Line 2:** what the note is (`offer_titles.name_of`).
- **Line 3:** the note's attributes in force from the `serial` and `variety`
  groups only, in vocabulary order, under their vocabulary labels. Left out:
  - Fancy Serial, where a named digit pattern is shown, as
    `item_descriptions` already does;
  - Error Note, since line 4 is the errors;
  - Gift (the owner's ruling): it is how the note was acquired, a purchasing
    matter, not something about the note;
  - ZIP Code: more than half of all notes carry one, and it would push a
    rarer attribute off the line's end.
- **Line 4:** its errors.

**Set** (SL564), the owner's list:

```
000775
1999 Silver Proof Set
San Francisco · 9 pieces
```

- The year and what the set is (`name_of`, else the set form's label). A Coin
  Set says which coin it holds: `1971 Kennedy Half Dollar Coin Set`.
- The mint, where the record holds one.
- The piece count.

**Tube or roll** (SL564): any item but a note or set whose storage form is
Tube or Roll.

```
F-15 Eagle Air Force
005441  20 x 1 oz Copper
```

- **The design**, bold and as large as it fits: 12pt, wrapped, and set
  smaller half a point at a time (to 5pt) until it fits the 28pt above the
  last line. For bullion it is the variety, else the series; for coins, what
  the item is (`name_of`): "1957-D Lincoln Cent". The words that tell a tube
  apart go first in Variety.
- **No design recorded:** bullion with neither, whose name says only its form
  ("Copper Round"), prints nothing there. The 28pt stay blank above the last
  line, about 1.1in by 0.4in, to write the design in by hand. Entering the
  design later marks the label as needing a new one.
- **The number, bold, and the contents**, 7pt: the pieces, one piece's weight
  for bullion that records it, and the metal's label name. A roll of coins
  reads `005902  50 Copper`.
- In the label's text the design is a line `design: ...`; the page prints it
  without the prefix.

**Fitting.**

- **Safe border.** Text keeps 0.06" inside each label's edge on every side,
  so a small drift stays on the label.
- **Centered.** Each line is centered across the label, and the lines
  together are centered down it, so the room left over is shared on every
  side and a drift either way has the same to spare.
- **Long lines.** A line too long for the width is set smaller, down to 5pt,
  and then cut with an ellipsis. It is never wrapped onto a line the label
  does not have.
- **Overflow.** A label with more lines than fit starts at the top instead,
  so it loses its bottom line, never the item number.
- **Type size.** 7.5pt on both sheets
  (`frontend/src/management/pages/labels/labels.css`), provisional until the
  owner's test print on the Epson sets them.
- The pages are HTML and CSS laid out in inches.

### The color bar

Every label -- coin, note and set -- carries a thin vertical bar at its left
edge, so a box of holders can be sorted by eye before a line is read. The
labels are read only by the owner (the owner's ruling, 2026-11-24), so the
bar's meaning is theirs alone; nothing on the label explains it.

The bar is two blocks, one above the other, with a thin white gap between
them. Each block's place says what it is, so a color is never read as the
other block's.

| Block | Shows | Empty when |
|---|---|---|
| Top | the item's metal | no metal is recorded, or its metal has no color (notes) |
| Bottom | the cost bracket of one piece | no cost is recorded (0.00: a gift, a cost not known) |

**Metal.** `metal.label_color`, a color set in Vocabulary beside the
label name; empty is no color. Metals are rows on the database, some added
by hand on live, so the migration sets a color on the common codes where
they exist and leaves every other row empty:

| Metal | Color |
|---|---|
| Silver | gray |
| Gold | yellow |
| Copper, bronze | orange |
| Clad, nickel | white, with the block's outline |
| Platinum | blue |
| Colorized Silver | gray, striped |
| Colorized Copper | orange, striped |

**A pattern.** `metal.label_pattern`, beside the color: empty is solid,
`striped` lays white diagonal lines about 0.022" apart over the color, so a
metal can share another's color and still be told from it (the owner's
ruling: a colorized metal takes its base metal's color, striped). The bar
line writes a striped metal as `#8c8c8c/striped` and a solid one as its
color alone. The cost brackets are solid.

**Cost per piece.** The item's `total_cost` (item, shipping and sales tax)
divided by its `piece_count`, the owner's ruling: a lot is priced per coin,
since lots are split in time, and a roll, which is never split, by its coins
too. A $600 roll of 20 is $30 a coin. The brackets follow the resistor color
code, so their order is the order of the colors, and an uncertain shade is
off by one bracket at most:

| Per piece | Color |
|---|---|
| under $10 | black |
| $10 to under $25 | brown |
| $25 to under $50 | red |
| $50 to under $100 | orange |
| $100 to under $200 | yellow |
| $200 to under $500 | green |
| $500 to under $1,000 | blue |
| $1,000 and over | violet |

The scale starts at black, not white, so an empty block (no cost) is never
taken for a cheap coin. The brackets are rows in Vocabulary (a lower bound
and a color each), seeded with these; the owner may move a bound or a color.

**Placing it.** The bar sits inside the safe border, 0.06" from the left
edge and from the top and bottom, and is 0.07" wide. The text's area starts
0.03" to its right, so text and bar never touch. On SL597 that leaves the
lines 0.415" of width, enough for `004521` and `Silver` at 7.5pt; a longer
line is set smaller as before. The two blocks share the height the border
leaves, about 0.18" each on SL597.

**Printing color.** Browsers leave out backgrounds when printing unless told
otherwise, so the bar is drawn with `print-color-adjust: exact`. The color
values are plain hexadecimal, chosen to stay apart on the Epson: the
*Test pages* section has **Color swatches** for either sheet product: one
outlined label per metal color (metals sharing a color named together) and
per cost bracket, from cell 1, each naming its color with only its own block
filled. It is printed before the colors are relied on. The test pages'
sample labels carry a bar too, taking the costs cell by cell and the metals
-- a blank one among them -- a turn of the costs at a time, so a test page
shows every pairing as real labels print it. Both take the colors from the
vocabularies, retired values and uncolored ones left out.

**A changed color is a changed label.** What a label prints, and what
*Applied* records, includes the bar: the label's text gains a last line that
names the two colors (`bar: <metal color> <cost color>`), which the page draws
as the bar and does not print as text; the print batch and *To apply* show
it as a small swatch beside the lines. So a corrected metal, a corrected cost
or a bracket moved in Vocabulary marks the label *Needs a new label*, by the
same comparison of texts (*Knowing what is labeled*).

### Printing

A **Labels** page in the console, in the Inventory menu (`/management/labels`). A run
takes four steps:

1. **What to print**, one of:
   - *The print batch* (below);
   - *Not yet labeled*: every **labelable** item of the chosen label type
     that carries no label;
   - *Needs a new label*: labelable items whose label no longer matches
     (below).

   The label type is Coin (SL597) or Note, set and tube (SL564). A batch holding
   both kinds prints as two runs. Items print in item-number order.
2. **Start at cell**: the sheet drawn to scale, every cell clickable, and the
   cells this run fills shaded. A line says where the run ends, including
   onto further sheets, which always start at cell 1. Default: cell 1.
3. **Print**: opens the browser's print dialog on pages laid out in inches,
   one page per sheet. The page tells the owner to print at 100% ("Actual
   size", not "Fit to page"), with no headers or footers.
4. **Did these labels print correctly?** is asked when the dialog closes.
   - *Yes* records every item in the run as printed, waiting to be applied
     (below).
   - *No* records nothing. The run can be printed again from any cell.

**Labelable** (the owner's ruling) means every item with disposition `held`
or `listed` that is neither deleted nor split. A label is how an item's record
is found from the item in hand, and it prints no grade, so nothing else rules
one out: a piece in a grading service's holder (PCGS, NGC, PMG) takes one, as
do bullion, medals, tokens, items of unknown kind, rolls and tubes, and items
not yet received. An item sold or otherwise gone is never offered a label and
never counted as needing one.

Notes print on SL564 with the note lines, sets with the set lines, and tubes
and rolls with the tube lines; everything else prints on SL597 with the coin
lines (`sheet_for`).

**The print batch** is a short list of items the owner builds up for the next
small run. It is kept in the database until it prints, so it survives closing
the browser. An item is added to it from:

- a lookup on the Labels page: type an item number, as in the inventory's
  search, and *Add to batch*;
- the inventory's search, whose ticked rows gain an *Add to label batch*
  action;
- the inventory's search as a whole: *Add all N matching to label batch*
  adds every item the Coins or Currency screen's filters match, on every
  page, so those filters choose what to label -- an item-number range
  (*From item*, *To item*), a series, the Label state. Unlike the other
  ways, which are all or none, it passes over the matches that take no
  label and counts them, since a search of the collection holds sold
  pieces. Past 200 matches it asks first
  (`POST /api/inventory/{view}/label-batch`, the search's own query
  string; it answers `matched`, `added`, `already`, `not_labelable`);
- the item editor, with an *Add to label batch* button.

The rules of the batch:

- The Labels page lists the batch with a *Remove* beside each item.
- *Clear the batch* empties it, after asking, those no longer labelable
  included, and records nothing as printed (`DELETE /api/labels/batch`).
- Only labelable items are added.
- A *Yes* after printing the batch empties it; a *No* keeps it.
- The batch is separate from the other two choices. Printing everything not
  yet labeled neither reads nor empties it.

**The API.** The page reads a run from
`GET /api/labels/run?source=batch|unlabeled|stale`. It returns:

- one list of labels per sheet product (`runs`, each a `sheet` code and its
  labels' lines in item-number order);
- for the batch, the item codes no longer labelable (`skipped`). These are
  not printed, and stay in the batch.

*Yes* posts the lines each label printed to `POST /api/labels/printed`, with
the run's source.

A **test page** prints the same layout on plain paper, with every label's
outline. It is held against a sheet to check alignment before using labels.
Each run has one, carrying its labels; the page's *Test pages* section
prints an outlined sheet of either product with nothing chosen to print,
every cell holding a made-up label in that sheet's real layout
(`labels/sampleLabels.js`): a coin's number, year and mint, metal; a note's
number with Fr and Coolness, what it is, attributes, an error; every third
on SL564 a tube's. The samples
are numbered from 900001, far above any item, so a test page shows the
text's size and gives a label to scan without naming a real item. Neither
asks anything afterwards.

**Printer correction.** A printer that fits the Letter page into its
printable area prints it a few percent small, centered: a test page then
shows the first row low and the last high by the same amount. *Test pages*
takes how large the printer prints, a percent across and a percent down
(90 to 110; 100 is none). Every cell, label and outline, is laid out
larger by the inverse about the page's center (`correctedBox` in
`labels/layout.js`): a cell at x is placed at 4.25 + (x - 4.25) / s and
its width at w / s, and likewise down about 5.5, so the printer's shrink
lands it on its label. Text keeps its size; the printer's shrink takes it
a few percent smaller. A printer that prints large takes more than 100,
and every cell is laid out smaller the same way.

The correction is one for the installation, in the one-row table
`label_printer_correction` (no row is 100% both ways), read with `GET
/api/labels/correction` and set with `PUT` (90 to 110, one decimal place;
100 both ways deletes the row). One is enough: the labels are printed on
one printer. The boxes save as they are typed, through `correctionSaver`
(`labels/printerCorrection.js`), which sends one request at a time and only
the newest value typed meanwhile, so the stored value is the last one
typed whatever order answers come back in. Until it has loaded, the boxes
wait; if it cannot be read, labels print at 100% and the page says so.

### Applying

A printed label is on a sheet, not on a holder. The owner confirms each one
once it is stuck on, in either of two places.

**To apply**, on the Labels page:

- It lists every run answered *Yes* and not yet fully applied, newest first.
- Each label is listed in the order it printed (the order on the sheet), with
  its item number and lines, and a tick box.
- The boxes start unticked. Finding the coins can take days, and a label is
  marked applied only when the owner ticks it.
- *Select all* and *Deselect all* tick or clear the whole list, and each run
  has the same pair.
- The owner ticks the labels stuck on and presses *Applied*.
- *Not used* instead returns the ticked ones -- a label spoiled, lost or set
  aside. Each goes back to what its holder carries, so the next run prints it
  again.
- Unticked labels stay in the list.

**The inventory**: with the label filter on *Printed, not applied*, the
ticked rows' *Mark label applied* action. Only items with a printed label
waiting are marked. Any other ticked row is named and left alone.

*Applied* records **when** the label went on, and **its text** as the label
the holder carries. Until then the holder carries whatever it carried before:
nothing, or its earlier label.

### Knowing what is labeled

Each labelable item is in exactly one label state, the first that fits:

1. **Printed, not applied** -- a label answered *Yes* and not yet applied
   or returned.
2. **Not labeled** -- nothing on the holder.
3. **Needs a new label** -- the text the holder's label would have now
   differs from the text applied: a corrected mint mark, an added error, a
   new Coolness index. Comparing the text, rather than watching fields,
   means anything that changes the label is noticed and nothing else is.
   Every save of an item, and a save of its errors, rechecks its flag.
4. **Labeled** -- applied, with the text it would print now.

The inventory's label filter offers all four
(`label=printed|unlabeled|stale|labeled`), each among labelable items only.

- The *Not yet labeled* and *Needs a new label* runs print items in those
  states, so a label waiting to be applied is never printed twice.
- The *Needs a new label* run first rechecks every labeled item. So a change
  no save saw -- a vocabulary label renamed -- is caught too.

**Bookkeeping, not edits.** These do not count as edits of the item: printing,
applying or returning a label, joining or leaving the batch, and the
needs-a-new-label flag. None of them moves the item's version or
last-changed time, so a form open on an item still saves.

- The text recorded is what the page printed, sent back with *Yes*. So an
  item edited between printing and applying is recorded as needing a new
  label once applied.
- *Yes* on a run already recorded records nothing new.

## 5. Reviewing the existing records

Three passes bring stored records up to the rules above. They are run with
the owner's word and under the live-write procedure (dump, rehearsal, live,
verify), in this order. The commands are in
`docs/system-administration.md` (*Bringing records up to date*).

1. **Serial attributes:** `python -m app.serial_patterns --commit` over every
   note. It adds Scattered and Partial Ladder, Duplicate Serial, and any
   designation the existing notes earn but lack. Its dry-run report is shown
   to the owner before the commit.
2. **Descriptions, where there is none:** `python -m app.description_review
   fill` gives every item with an empty description `suggested_description`,
   recorded as a field change.
3. **Descriptions already written** are never replaced without the owner
   seeing them.
   - `description_review export` writes a workbook listing each item whose
     description differs from what would be suggested now, the two side by
     side.
   - The owner marks `x` on the ones to replace.
   - `description_review apply` replaces those with the suggestion as
     computed then. It skips and names a row edited since the export.

## Constraints

- Every change follows the project's rules in `CLAUDE.md` and
  `docs/code-quality.md`; the gate (`scripts\ccweb_check.cmd`) passes.
- The schema ships as Alembic migrations `a4d7c2e9b1f6_holder_labels`,
  `b7e1d4a9c3f2_label_applied` (the waiting label),
  `c3e8f1a5d7b9_coolness_two_places`, `d5a8c2e6f1b3_metal_label_name`,
  `e6b9d3f2a8c4_label_printer_correction`, `f4a8c1d6e2b7_label_color_bar`
  (the metal colors and cost brackets) and
  `a7d3e9b2c5f1_label_bar_pattern` (a metal's pattern). Each is applied to
  live by the release procedure in `docs/system-administration.md`.
- Serial-rule tests use the synthetic serials already used in tests.
- Help texts are in `frontend/src/management/fieldHelp.js`.
