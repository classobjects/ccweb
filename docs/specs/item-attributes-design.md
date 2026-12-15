# Item attributes, classifier aliases and the grade vocabulary

How an item is described decides whether it can be found and what it sells
for. A star note, a First Strike or a CAC sticker carries a premium, and a
buyer searches in the words collectors and grading services use. Three
related pieces make that description precise without making staff learn the
catalog's codes:

1. **Aliases for every classifier.** "Legal Tender" is a United States Note,
   "Ultra Cameo" is UCAM, "No God" is No Motto, "Walker" is a Walking Liberty
   Half. Search and every picker recognize them.
2. **Many attributes per item, coins as well as notes.** A coin can be First
   Strike *and* CAC-approved; a note a star note *and* a fancy serial *and*
   No Motto.
3. **A grade vocabulary aligned with PCGS, NGC, PMG and CAC.**

(A *classifier* is any coded vocabulary value an item is described by:
series, mint, note class, strike type, grade and the like.)

Staff meet these in the management console:

- aliases on the Vocabularies page (`/management/vocabularies`) and in every
  picker's Find box;
- attributes and grades in the item editor;
- all three in the inventory search.

**Standard terms are the labels; the owner's words are aliases.** UCAM, not
Ultra Cameo; No Motto, not No God; United States Note, not Legal Tender.

## 1. Aliases

Two tables hold them. Both carry `is_active` and a `source`.

- `series_alias` for design series, keyed by the series itself, in its own
  shape;
- `reference_alias` (table, row, alias) for every other vocabulary.

`app/aliases.py` hides the split from its callers:

- **`resolve`** names the row a word means. It tries, in order: an exact
  code; a code or label, ignoring case and extra spaces; an active alias. An
  alias shared by two rows resolves to neither, because a guess between them
  would be silent.
- **Sharing is allowed.** "Cartwheel" is any large silver dollar; "National
  Currency" is on two note classes. Search finds both. `resolve`, which
  cannot choose, names neither.
- **`add_alias`** refuses:
  - empty or over-long text;
  - a name that is already any value's label or code (`resolve` would never
    reach it);
  - an alias the row already has.

  A retired alias added again is brought back.
- **`remove_alias`** deletes an alias an administrator added (`manual`), and
  retires a shipped one (`is_active` false). Seed loads count a retired row
  as present, so a removal survives the next load.
- **`ids_named`** is the search lookup. Text of three letters or more
  matches part of a label, code or alias. Shorter text must match one whole,
  so `s` does not name the strike aliased `MS`.

Where aliases are read:

| Where | Behavior |
|---|---|
| **Search** | Each inventory view names the vocabularies it searches by name (`Named` in `inventory_search`): series, strike type, grade designation and attribute in both; mint for coins; note class for currency. A value on a detail or link table is matched with `i.id IN (subquery)`, which PostgreSQL hashes once. |
| **Pickers** | `ReferenceSelect` shows a Find box on a vocabulary of more than ten values (`FIND_FROM`), matching label, code or alias and showing the alias that matched; Enter picks the first. With `typeToFind`, which the item editor's pickers pass, the Find box and select are one box instead (`ReferenceCombobox`): typing opens the matches with the first highlighted, Tab, Enter or leaving takes it, text matching nothing puts back the value held. |
| **Console** | The Vocabularies page lists each value's aliases, adds and removes them, shows a retired shipped alias struck through with a Restore, and marks a shared one. |

**API.**

- Every reference value carries `aliases`. With `include_inactive`, the
  retired values come too, and each value carries its `retired_aliases`.
- `POST /api/reference/{table}/{code}/aliases` adds one. It answers 409 with
  the reason when `add_alias` refuses.
- `DELETE /api/reference/{table}/{code}/aliases?alias=` removes one. It
  answers 404 for a name that is not a current alias.
- Both are managers only, and both return the value.
- Merging a value into another (`vocabulary-and-errors-design.md`) makes its
  names the survivor's aliases.

## 2. Item attributes

Two tables:

- `item_attribute`: code, label, sort order, `applies_to` (coin / currency /
  any), `attribute_group`;
- the link table `item_attribute_link`: item, attribute, `source`,
  `derived_by`, `noted_by_id`, `noted_at`, `removed_at`.

The vocabulary is seeded from `backend/data/reference/attribute.json`:

| Group | Attributes | For |
|---|---|---|
| `serial` | Star, Fancy Serial, Consecutive, Low / High Serial, Solid, Radar, Repeater, Binary, Trinary, Birthday, Ladder, 7 Digit Ladder, Scattered / Partial Ladder, 7 Digit Scattered Ladder, Double Quad, Quad, 5 to 7 in a row, 5 and 6 of a Kind, Super Radar, Super Repeater, Bookends, Flipper, Rotator, District ZIP, ZIP Code | notes |
| `variety` | Error, Web Press, Duplicate Serial, Specimen, Proof; No Motto, Motto, Mule, Gift (any); Wide / Narrow, Type 1 / Type 2, R / S Experimental | mostly notes |
| `release` | First Strike (PCGS), Early Releases / First Releases (NGC), First Day of Issue, First Delivery (CACG) | coins |
| `release` | First Print (PCGS Banknote) | notes |
| `verification` | CAC (green sticker), CAC Gold | coins |
| `qualifier` | Details, Genuine, Star (NGC/PMG eye appeal -- not a star note) | any |
| `qualifier` | NET (PMG) | notes |

Aliases: Broken Ladder (Scattered Ladder), Godless and No God (No Motto),
Early Release, First Release, FDI, First Day of Delivery, CAC Green, Gold
CAC.

Each attribute keeps the service's own term. The release pedigrees are kept
apart rather than merged into one "early release", because each service
defines its own window.

### The order of serial attributes: rarest first

An item's attributes are listed by sort order: in the item detail, the
suggested description and line 3 of a note's holder label, where a line too
long is cut at its end. The serial attributes come first (sort order 10 to
74, before every variety at 100 and up), and among them the most unique
pattern is listed first -- the owner's rule.

How unique a pattern is was measured, not judged: every eight-digit serial,
00000000 to 99999999, was put through the rules of `app.serial_patterns`
(`_pattern_designations` and `_positional_designations`, and ZIP Code's
test), counting the serials that earn each designation. Patterns equally
rare keep their earlier relative order.

District ZIP depends on the note's district as well as its serial. It is
counted for each of the twelve districts, from one serial in 11.5 (San
Francisco, L) to one in 33.9 (Philadelphia, C), and placed by the mean of
the twelve.

| Sort | Attribute | Serials of 10^8 | One in |
|---|---|---:|---:|
| 10 | Ladder Serial | 6 | 16,666,667 |
| 12 | Solid Serial Number | 10 | 10,000,000 |
| 14 | Double Quad Serial | 90 | 1,111,111 |
| 16 | Super Radar Serial | 90 | 1,111,111 |
| 18 | Super Repeater Serial | 90 | 1,111,111 |
| 20 | 7 Digit Ladder | 148 | 675,676 |
| 21 | 7 in a row | 180 | 555,556 |
| 22 | Rotator Serial | 625 | 160,000 |
| 24 | 6 in a row | 2,610 | 38,314 |
| 26 | Low Serial Number | 10,000 | 10,000 |
| 28 | Radar Serial | 10,000 | 10,000 |
| 30 | Repeater Serial | 10,000 | 10,000 |
| 32 | Binary Serial | 11,430 | 8,749 |
| 34 | 6 of a Kind | 20,250 | 4,938 |
| 36 | 5 in a row | 34,200 | 2,924 |
| 38 | Partial Ladder | 45,014 | 2,222 |
| 40 | Birthday Serial | 67,332 | 1,485 |
| 42 | Bookends | 99,990 | 1,000 |
| 44 | Scattered Ladder | 120,954 | 827 |
| 46 | 5 of a Kind | 379,080 | 264 |
| 48 | Flipper | 390,625 | 256 |
| 50 | Quad | 422,820 | 237 |
| 52 | Trinary Serial | 695,520 | 144 |
| 53 | 7 Digit Scattered Ladder | 806,264 | 124 |
| 54 | Fancy Serial | 2,731,942 | 37 |
| 55 | District ZIP Serial | 5,594,104 (mean of 12) | 17.9 |
| 56 | High Serial Number | 10,000,000 | 10 |
| 57 | ZIP Code Serial | 55,899,675 | 1.8 |

The counts check where they can be worked by hand: a Solid is one of 10, a
Flipper uses only the five digits that turn (5^8), a Rotator is fixed by its
first four (5^4), a Radar by its first four (10^4).

**Not measured by the serial,** and listed after those:

| Sort | Attribute | Why it is not measured |
|---|---|---|
| 58 | Star Note | how many replacement notes were printed, not the digits |
| 60 | Consecutive | a run of notes, not one serial |

Attributes a person adds on the live database, with no rule here, go after
these too (62 and up). On the owner's installation those are Centennial,
Doubles (all pairs), Gas Pump, Matched Pair, Over-Inked Digit, Pairs and
Rollover, in that order.

A new serial pattern takes its place in this order by the same count, and
the numbers after it move up.

**Derived links.** Three rules add links. Each link is recorded `derived`,
with its rule in `derived_by`:

- **Serial patterns** (`app.serial_patterns`, `serial_pattern`).
  - Star, radar, repeater, binary, solid, ladder, low serial and the rest
    are properties of the serial. Duplicate Serial is a property of the
    serial within the note's type, face and series.
  - **The ladders short of a Ladder** come in two families, and a note
    may earn one of each. By the digits' places: **7 Digit Ladder** (seven
    positions in a row step one way), else **Partial
    Ladder** (five do, or four consecutive pairs). By the digits present,
    in any order: **Scattered Ladder** (all eight distinct and
    consecutive), else **7 Digit Scattered Ladder** (seven consecutive).
    No ladder runs past 9 to 0 (the owner's ruling): 5 6 7 8 9 0 1 is
    two runs, not seven in sequence, and 0 1 2 3 4 5 6 7 is a Ladder.
    A 7 Digit Ladder is not also a 7 Digit Scattered Ladder: its seven
    say that already (the owner's rule, as for District ZIP and ZIP
    Code).
  - **ZIP Code:** five digits at either end of the serial that are a US ZIP
    code -- one of the Census Bureau's 2020 ZIP Code Tabulation Areas, in
    `backend/data/us_zip_codes.txt` (`app.zip_codes`; see
    `docs/reference-data.md`). A ZCTA is a ZIP where people live, so a
    PO-box-only or single-business ZIP is missed rather than a number that
    is no place named. More than half of all serials earn it, so it is no
    digit pattern and does not make a serial Fancy. It is named in no
    description and printed on no label.
  - **District ZIP:** a ZIP code at either end that lies in the note's own
    Federal Reserve district -- the Reserve Bank the note records. Any ZIP
    code inside the district counts, not only one near the Bank's city (the
    owner's ruling). A ZIP code crossing a district line lies in both. The
    same file gives each ZIP code's districts, from its counties. About one
    serial in 18 earns it: it is described and printed, and does not make a
    serial Fancy. It says all that ZIP Code says, so a note that earns it
    no longer earns ZIP Code too (the owner's ruling); a ZIP Code the rule
    added is taken back on the next save or derivation run. A note recording no Reserve Bank -- a Silver Certificate,
    a United States Note -- never earns it.
  - The item editor lists the ZIP codes a serial carries under its
    attributes (**Serial ZIP**): each one's county, its districts and
    whether one is the note's own, with **Add to description**, which adds
    "ZIP Code 10001, New York County, NY." as a sentence of its own. The
    list follows the serial and Reserve Bank as typed, through the preview.
  - Every save derives them for the items saved: the editor, bulk edit and
    item creation. The call is `serial_patterns.derive`, made last in
    `classifier_defaults.refresh_items`, in the save's transaction. It runs
    after the note's class is filled, so Duplicate Serial reads a note type
    the same save set.
  - A batch pass applies the same rules to every note
    (`python -m app.serial_patterns`, `--commit` to write).
  - Patterns need a full eight-digit serial. A shorter one is reported as
    incomplete.
  - Consecutive is never derived. It describes a run of notes, which no
    single serial shows.
  - Both the save and the batch pass take back a link this rule added, still
    in force, that the note no longer earns (its serial or series
    corrected).
- **Attributes from facts** (`attribute_rule`), below.
- **Gift** (`no_cost`), below.

**Removal is recorded for every link** (`app.item_attributes`), not only
derived ones. Deleting a link a person added would let the serial pass add it
straight back.

- Setting a removed attribute again clears the mark and makes the link the
  person's (`manual`, no `derived_by`). So no rule takes it back as its own.
- Every reader skips a removed link: the item detail, search, the
  `attribute=` filter, the star check.
- Every pass that adds links skips an item holding *any* link for that
  attribute, removed ones included.

**API.**

- The item detail lists `attributes` (code, label, group, source,
  derived_by).
- `POST /api/inventory` and `PATCH /api/inventory/{id}` take `attributes` as
  the whole set. The set is checked against the item's kind after any kind
  change in the same request. An unknown code, or one of the other kind, is a
  422 naming it.
- A change moves the item's version, so a stale form is a 409.
- Bulk edit refuses `attributes`.
- Search matches attribute names and aliases, and filters on
  `attribute=<code>`. The Coins and Currency filter panels have an
  **Attribute** picker for it. It lists the attributes the matching items
  carry, with a count of items each (the `attribute` facet).

**Console.** `AttributesField`, in the item editor, shows chips and a picker
of the attributes that fit the item's kind. A chip a rule made is marked
*read*, with the rule in the tooltip. Changing an item across note and coin
drops the attributes that no longer fit (`kindChange.js`). An attribute not
yet in the vocabulary is added from the picker by its label and group
([Adding a value while entering](vocabulary-and-errors-design.md#adding-a-value-while-entering)).

**The chips follow the editor's preview** (`POST
/api/inventory/{id}/preview`), which runs Save's rules on the unsaved edit
(how the preview and **Suggest description** work:
[Console](entry-panels-design.md#console) in the entry panels).

- A serial typed as a radar shows Radar Serial (and Fancy Serial), marked
  *read*, before it is saved. A serial corrected away from it drops the chip.
- The suggested description reads the same set.
- Until the person touches the chips, Save sends no `attributes` and derives
  the same set itself.
- Once they have, Save sends the set shown (`ruleAttributes.js`): their
  choice, with what the rules have read or taken back since they made it. A
  chip they took off stays off.
- The PATCH applies a sent set *after* the rules have run on the edit. So a
  code the rules have just derived is met as the rule's own link and stays
  derived, to be taken back if the serial is corrected later. A code left out
  of the set is marked removed and is not derived back.

### Attributes from facts: No Motto

"In God We Trust" first appeared on paper money on some Series 1935G $1
Silver Certificates (BEP FAQ). So for a $1 Silver Certificate:

| Series | No Motto |
|---|---|
| 1928 through 1935F | always -- derived, no evidence needed |
| 1935G | by serial: before D 48960001 J, always; from it on, never; a star note or unreadable serial needs evidence |
| every other series (before 1928, 1935H, 1957 on) | never |

`app/attribute_rules.py` holds the rule as data:

- the attribute, class and face value;
- the series that always have it;
- the series that need evidence (every other series of that class never
  does);
- the serial from which a series that needs evidence no longer has it.
  1935G was printed without the motto through the B-J and C-J blocks and D-J
  below D 48960001 J, and with it from there.

`app.classifier_defaults` applies it alongside the note's class, using the
class it has just decided. So an edit that changes a note's series or class
updates No Motto at once, and a class taken back takes the rule's link with
it.

- The rule adds a derived link (`derived_by` `attribute_rule`) only where the
  note has no link for the attribute at all, and takes back only its own.
- A 1935G without the attribute is reported as *needs evidence*; a later note
  with it as *disagrees*.
- "Godless" is used only for this $1 run, which is where collectors use the
  word.

### Attributes from facts: Mule

A mule is printed from a face plate and a back plate made for different
series. Where that shows in what is printed on the note, `app/mule_rules.py`
reads it from the class, face value, series and back plate number. Its
docstring holds the tables and their sources: Huntoon's articles in *Paper
Money*, built on the BEP's plate records, and the collector references that
corroborate them.

The rule covers two cases:

- **Micro and macro plate numbers, 1938 to 1953.** The series says whether a
  face is micro or macro. The back plate number, against the last micro back
  of its face value, says the same of the back. One size on each side is a
  mule, in the series where such mules exist: $1 Silver Certificates 1935 and
  1935A; $2 United States Notes 1928C and 1928D; $5 in three classes; $10,
  $20, $50 and $100. $20 back 204 counts as macro. $1 back 470, of neither
  size, needs evidence.
- **$1 Federal Reserve Notes 1963, 1977A and 1981A.** A back from another
  series' run of numbers: 447 and below in 1963, 3 to 6 in 1977A, a listed
  set in 1981A.

Every other series says nothing. From 1981 the BEP restarted back plate
numbers within a series, and from 1996 with every series, so a number alone
no longer says whose run a back belongs to. Not in the rule:

- the 1981 four-digit backs and 1985 back 129, which are reported as mules by
  single, hobbyist sources;
- the $500 and higher values.

**How it is applied.** `app.classifier_defaults` applies it with the other
rules.

- A mule gets the Mule attribute as a derived link (`derived_by`
  `attribute_rule`). A changed back plate or series takes it back. Removed,
  it stays removed.
- A note marked Mule by hand whose back the rule says is no mule's is
  reported as *disagrees* ("1935A with back plate 3367 is never Mule"). Back
  470 is reported as *needs evidence*.
- **A confirmed mule's Friedberg number wins.** A note whose attached
  Friedberg number is a mule's (`9907-Em`) and confirmed is a mule whatever
  its plates say: the number was read off the note or its holder. A proposed
  number does not count. Attaching or clearing a number runs the rules again
  at once.
- The note's detail carries the plates' verdict as `mule_by_plates` (true,
  false, or null where no rule speaks). So the Friedberg lookup offers only
  mules' numbers, or none of them.

**The Fr. number box** -- in the item editor, in Receiving, and in the lookup
once Look up is pressed -- says whether the note is a mule as it is entered,
from facts typed and not yet saved.

- `GET /api/friedberg/mule` runs the same rules on them, and answers one of:
  `mule`, `not_mule`, `undecided` (back 470), `needs_back_plate` (a covered
  series, no back plate number in digits) or `no_rule`.
- The line puts first a mule's number (typed in the box, else attached), then
  the Mule attribute already on the note, then the plates.
- A conflict is said as a warning and left to the owner, since one of the two
  was misread: a mule's number meeting plates that are no mule's, or plates
  that make a mule meeting a number without its `m`.
- Confirming a mule's number says it marks the note a Mule: at once in
  Receiving, on Save in the editor.

### Attributes from facts: Gift

Anything can be given, so an item whose cost is $0 is a gift, coin or note.

**When it runs.** `app/gift_rule.py` applies the rule when an item is saved
in the item editor (`PATCH /api/inventory/{id}`), after the save's other
writes.

- No batch pass and no bulk edit runs it.
- Making the row (`POST /api/inventory`) does not run it either. A new item
  is made before its cost is typed and opens in the editor, whose first save
  decides.

**What it reaches.** Every kind of item Gift's `applies_to` admits, shipped
as `any`. Changing that on the Vocabularies page (**Edit details...**)
changes what the rule reaches: kept to `currency`, a coin at $0 is left
alone.

| The item, as the save leaves it | What the save does |
|---|---|
| Costs $0, has no Gift link at all | adds Gift, derived (`derived_by` `no_cost`) |
| Costs $0, a person removed Gift | nothing: it stays removed |
| Has a cost, or is no longer a kind Gift applies to, and holds the rule's own Gift | takes it back |
| Has a cost, holds a Gift a person set | nothing |

The change log records `attributes` and `source_title` where the rule moved
them, though the edit sent neither, and the item's version moves.

**The description never names Gift** (the owner's ruling). How an item was
acquired is a purchasing fact, and a description is what customers read, on
a listing and on the holder's label. `suggested_description` leaves it out
however the item holds it (`item_descriptions.UNDESCRIBED_ATTRIBUTES`), so
the rule does not touch the description at all.

**The title.** An item at $0 that holds Gift, however it came by it, has the
word taken out of its title on every such save, since the attribute now says
it. "Gift $1 Bill Green Seal" becomes "$1 Bill Green Seal".

- Only the whole word goes ("Gifted" stays), with the dashes and commas that
  set it apart.
- A title that is nothing but the word is left.

## 3. The grade vocabulary

**A grade is a strike type plus a Sheldon number, optionally with a plus.**
(The Sheldon scale grades a coin from 1 to 70.) MS65 is business strike +
65; SP68 is specimen + 68; PR69+ is proof + 69+.

- **`strike_type`**: Business Strike (aliases MS, Mint State, Business), Proof
  (PR, PF), Specimen (SP), Reverse Proof, Enhanced Reverse Proof, Special Mint
  Set. Each has the prefix and suffix it is displayed with.
- **`grade`** rows are numbers. `grade.is_plus` marks a plus, and the
  generated `grade.grade_rank` is the number plus a half for a plus. So **a
  plus ranks above its number**: 64+ sorts and filters between 64 and 65.
  Plus is allowed wherever it occurs, including where no service would give
  one (69+).
- **Adjectival grades take a fixed number** (`grades.ADJECTIVAL`): the bottom
  of the standard range, for all but AU and PROOF.
  - UNC and BU are MS60, Choice MS63, Gem MS65.
  - PROOF and Choice Proof are PR63, Gem Proof PR65.
  - AU 55, XF 40, VF 20, F 12, VG 8, G 4.
  - UNC and BU climb with pluses (BU+ is 63, BU++ 65). AU+ is 55+.
  - Note adjectivals take the bottom of the note scale's range
    (`grades.NOTE_ADJECTIVAL`: Gem Unc N65 ... AU N50 ... G N4).
  - Only CIRC and UNGRADED stay unnumbered.
  - The rating as written stays in `rating`.
- **Paper money** labels match PMG. N1-N3 cover PCGS Banknote's Poor, Fair
  and About Good. EPQ and PPQ are designations.

**`app/grades.py` holds the rules.**

- `split` takes a compound grade apart, for any API client sending `MS65`.
- `display` composes it. It is mirrored by the database's `grade_display()`,
  used by the views and search.
- The API returns `grade` (the code, `65`), `strike_type` and
  `grade_display` (`MS65`).
- A strike type the client names wins over one a compound grade implies.
- The item editor offers a strike type for anything but a note.

**Equivalences are aliases, not rows.** Ultra Cameo and UC are UCAM; DPL is
DMPL.

- UCAM and DCAM are separate rows, not aliases of one another. Each is one
  grading service's designation, and the holder names one or the other.
- PF, EF and PO need no rows: grades are numbers, and `app.grades` reads
  those prefixes.

**Designations** (one per item): DCAM, UCAM, CAM, RD, RB, BN, FS, 5FS, 6FS,
FB, FT, FBL, FH, PL, DMPL, EPQ, PPQ. FT is NGC's Full Torch (PCGS calls it
FB). 5FS and 6FS are NGC's Jefferson nickel steps.

**CAC is not a grading service.** A CAC sticker verifies another service's
grade, and is the `cac` attribute. CACG, which grades, is a grading service.
First Delivery (First Day of Delivery) is a CACG-only label. "CAC" alone is
the green sticker.

### Searching a grade

`grades.search_term` reads the grade filter as a range:

- **A number is exact.** `55` is 55, not 55+; `55%` is both; `55+` is 55+
  only.
- **A prefix names the strike.** `PR65` is a proof. `MS65` is anything shown
  as MS (business, SMS, or no strike recorded).
- **The ladder words are steps.** `BU` is 60-62, `BU+` 63-64, `BU++` 65-66,
  `BU%` all three. `Choice Proof` and `Gem Proof` are the 63-64 and 65-66
  steps, on proofs alone.
- **Any other word is its whole range.** `AU` is 50 to 58+. A plus after it
  narrows to the plus grades.
- **Bounds.** `grade_min` takes the bottom of its term and `grade_max` the
  top. So `grade_max=64` stops below 64+, and `64%` includes it.
- **A term that is not a grade** (`MS55`, `BU+++`) is refused, not matched
  against nothing.

## Sources

PCGS: https://www.pcgs.com/resources/pdf/PCGSGradingStandards.pdf,
https://www.pcgs.com/lingo/ALL, https://www.pcgs.com/firststrike,
https://www.pcgs.com/banknote/grades. NGC:
https://www.ngccoin.com/coin-grading/grading-scale/,
https://www.ngccoin.com/coin-grading/designations/. PMG:
https://www.pmgnotes.com/paper-money-grading/grading-scale/. CAC:
https://www.cacgrading.com/stickering,
https://www.cacgrading.com/grading-standards. BEP FAQ on the motto:
https://www.bep.gov/currency/faqs.
