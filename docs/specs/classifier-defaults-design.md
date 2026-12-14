# Classifier defaults from known facts

Most classifiers are not independent observations. They follow from a few
facts recorded about the object:

- A $1 note of Series 1957 **is** a Silver Certificate -- the Treasury issued
  no other $1 note of that series -- with a blue seal and the signatures of
  Priest and Anderson.
- A Federal Reserve Note with serial `B12345678A` was issued by the Federal
  Reserve Bank of New York.
- A dime struck in 1963 is 90% silver because the law said so.

So staff enter the facts and the software fills in the rest from published
facts. That saves typing and removes a class of entry error. A person can
always override. It works in three places:

- live in Receiving's Identify section (`identify-first-entry-design.md`);
- on every save of an item -- and so in the item editor's preview of a save,
  as the facts are typed;
- as a batch pass over the whole collection.

The rules live in `app.classifier_defaults`. Design-series assignment
(`series-classification-design.md`) works the same way and records its
results in the same table.

## Principles

1. **Facts, not guesses.** A default is written only when the facts allow
   exactly one value. Two possible values is a case for a person, reported.
2. **A person always wins.** A default never replaces a value a person set.
   A person's value still narrows the facts: a note recorded with a red seal
   is not the blue-seal issue of its series.
3. **Visible provenance.** A default is recorded as derived, per field, so it
   can be told apart from what someone typed.
4. **Report before writing.** The batch pass prints what it would do;
   `--commit` writes.
5. **Official names.** Vocabulary follows the issuing agency first (BEP, the
   Bureau of Engraving and Printing, for notes; the US Mint for coins), then
   the grading services, then collector usage independent sources agree on.
   Dealer lists are evidence, not authority.

## Per-field provenance: `item_field_source`

One row per (item, field) holding a derived default, with `derived_by` naming
the rule (`app/field_sources.py`). Field names are column names
(`note_type_id`, `fineness`), whether the column is on the item or its
currency detail.

| `derived_by` | Written by |
|---|---|
| `note_issue` | class, seal and signatures from the note's issue |
| `serial_district` | Reserve Bank from the serial |
| `composition` | a coin's composition, metal, fineness and weights |
| `series_match` | design series read from the description |
| `series_classify` | design series decided from the facts |
| `suggestion` | a value an entry form suggested and the person left alone |
| `bullion_form_default` | a bullion item created with no form, given `round` |
| `weight` | fine weight worked out as gross weight times fineness |
| `weight_text` | a weight or fineness `app.bullion_weights` read from the item's own title, description or weight as written |
| `weight_peers` | a weight or fineness `app.bullion_weights` took from what most items of the same bullion form and metal hold |
| `held` | not a rule: a person emptied the field |

`series_backfill` and `rating` also appear on existing rows and are read like
any other rule (`app.reports.data_quality` labels them); nothing in the code
writes them.

How the table is used:

- A pass may refresh a field recorded here and never touches one that is not.
- Saving a field by hand removes its row: from then on it is the person's.
- **Emptying is a choice.** A person emptying a field a pass fills records it
  as `held`. It stays empty through refreshes and batch runs until someone
  sets it again. Emptying a field no pass fills records nothing.
- **The machine takes back its own guesses.** A derived value the facts no
  longer support is cleared with its record and counted as *retracted*.
  Examples: a series corrected to a large-size year; a class that is no
  longer a Federal Reserve Note (so has no Bank); a coin whose year range now
  spans two compositions. A person's value is never cleared; one the facts
  contradict is reported instead. Of a note's derived values, a contradicted
  class takes back them all, since they were another class's; any other
  contradicted value -- a signature pair the series never carried -- takes
  back only those the remaining facts no longer decide, so a Series 1929
  note keeps its brown seal whatever pair is typed.
- **Weight precision.** A weight written to four places agrees with the
  composition's six-place figure when it is within 0.0001 of it, rounded or
  cut short (0.7905 for a 40% silver dollar's 0.790585). One written to more
  places must match.

`GET /api/inventory/{id}` returns the item's `derived` map (field to rule,
`held` excluded), which the editor marks.

## Currency vocabulary

`note_type`, aligned to the classes BEP names on its history page and FAQ:

| Code | Label | Nicknames (`reference_alias`) |
|---|---|---|
| `frn` | Federal Reserve Note | FRN |
| `frbn` | Federal Reserve Bank Note | FRBN, Federal Reserve Bank, Fed Res, National Currency |
| `silver_certificate` | Silver Certificate | Silver Cert |
| `gold_certificate` | Gold Certificate | Gold Cert |
| `us_note` | United States Note | Legal Tender Note, Legal Tender |
| `national_bank_note` | National Bank Note | National Currency, National Banknote, National, Natl |
| `fractional` | Fractional Currency | |
| `demand_note` | Demand Note | |
| `treasury_note` | Treasury Note | Coin Note, Treasury Coin Note |

- "Legal Tender Note" is a nickname, not a class. BEP uses *legal tender* in
  its statutory sense (31 USC 5103), which covers every class.
- "National Currency" is the wording printed on National Bank Notes (and on
  Series 1929 Federal Reserve Bank Notes).

Nicknames live in the general `reference_alias` table, so they are recognized
in search and in the pickers (`item-attributes-design.md`). Seal colors (blue,
red, brown, green, gold, yellow) and the twelve Federal Reserve districts
(A Boston through L San Francisco) match BEP's serial-number page.

## The facts

**Note issues.** `backend/data/reference/note_issue.json` seeds `note_issue`:
one row per small-size issue (Series 1928-2021, $1 through $1000; 332 rows).
Each row holds:

- denomination, series year and letter;
- class, seal and signature combination;
- `serial_prefix`;
- an optional `variant` (Hawaii, North Africa, experimental and similar);
- the sources it rests on.

Every row names at least two independent sources: Wikipedia's
per-denomination series tables, USPaperMoney.info's chronology, BEP's
serial-number table for Series 1996 on, and the SPMC wiki for the Series 1929
National Bank Notes. The Series 1929 bank notes are signed Jones/Woods, the
Register and Treasurer, beside the issuing bank's officers. The six rows sourced `web` (the $500 and $1000 Federal
Reserve Notes) rest on search-result summaries and are the weakest.

`signatures.json` holds the signer pairs. BEP writes pairs
Secretary/Treasurer; our codes are `treasurer_secretary`.

More than one seal per class occurs only in the WWII emergency issues, Series
1934-1935A: brown (Hawaii) and yellow (North Africa) beside the ordinary
seal. So a note from those series needs its seal to decide it.

These are historical facts (who signed, which class, which seal) and are safe
to seed. No Friedberg number is involved or implied.

**Coin compositions** come from `composition.json` (`app.composition`): the
legislated metal, fineness and weights per country and span of years. A row
is for a denomination, a design series, or both.

- A row naming a series is that design's own and outranks the denomination's
  row. A Morgan dollar of 2021 is .999 silver, a Sacagawea dollar of that
  year is not silver, and a commemorative dollar of 1986 is 90% silver,
  though all are dollar coins.
- A bullion design struck in one size (the Silver Eagle) names only its
  series. One struck in several (the Gold Eagle) has a row per face value,
  and an item of it with no denomination gets none.
- The denomination's row is every other coin's of that face value and year.
- A design struck at one face value supplies it for an item recorded with
  none.

**A coin recorded in a set** with rows of its own is decided by them alone.
A dime, quarter or half from a Silver Proof Set of 1992-2018 is 90% silver,
and from 2019 .999 silver. The 1976 silver set's quarter, half and dollar are
40% silver, though every other coin of those years is clad.

- A range two of them cover in part (Silver Proof Set dimes 2010-2020) gets
  none.
- A coin in any other set -- a Proof Set's clad dime -- is read as every coin
  is.

**A proof with no set recorded** (any strike but business), where a set's
rows reach its years, could be from either set. The metal a person recorded
on it chooses: clad takes every coin's row, silver the set's. With
no metal recorded, or one neither row has, it gets no composition and waits
for its set or a person. A metal the facts filled is not a person's and
chooses nothing. A coin whose strike is not recorded is read as a business
strike.

**A coin with a series and no year** has the composition its design was
struck in, where that was one. That means every run of the design's years
(`series_year_range`, or the series' own span) resolves to the same row. A
Morgan or Franklin half does. A Roosevelt dime, silver and then clad, does
not, and waits for its year.

A run starting more than fifty years after every run before it ended
(`RESTRIKE_GAP`) is a commemorative restrike -- the Morgan of 2021, the gold
Winged Liberty Head dime of 2016. It is not read: an undated coin is not
taken for one.

**A round is not the coin whose design it bears.** A round or a medal often
carries a coin's design as its series (a Walking Liberty round). So an item
that is not recorded as a coin and has no denomination is decided only by a
design with no face value of its own -- a bullion design, the Silver Eagle.
It is never decided by a coin design or a denomination's row.

**A recorded metal the composition rules out fills nothing.** A gold dollar
filed under a silver design, or a foreign coin under a US face value, is not
the coin its facts make it out to be. The item is listed as **disagrees**,
nothing is filled from the row, and what an earlier run filled from it is
taken back. A recorded fineness or weight that differs is listed too, and
the other fields are still filled.

**A plated or layered metal is read as its base** (`metal.base_metal_id`,
set on the Vocabularies page as *Read as*). A gold-plated silver half dollar
is a silver half, given a silver half's fineness and weights, and its
recorded metal is kept. Gold-plated silver and silver-copper clad read as
silver, 24K gold-plated clad as clad.

**A seal shade is read as its color** (`seal_color.base_seal_color_id`,
*Read as* on the Vocabularies page). The issue facts know green, so a note
recorded with a light green seal is matched as green and keeps its shade.

### Serial numbers (BEP)

- Through Series 1995, and for $1 and $2 notes still, a serial is one letter,
  eight digits, one letter. **The first letter is the issuing Federal Reserve
  Bank** (A-L).
- From Series 1996, $5 and higher carry two leading letters: **the series**
  (A = 1996, B = 1999, ...) then **the Bank**. `note_issue.serial_prefix`
  records the series letter.
- A star in place of a prefix letter hides the Bank.

The Bank letter means something only on a **Federal Reserve Note**; a Silver
Certificate's prefix letter says nothing about a district.

### Plate numbers and printing location

`app.plates` holds the rules.

- A **face plate** is a check letter and digits (`E82`), or digits alone on
  older notes (`153`). A Fort Worth note has `FW` before it (`FW E82`), a
  Washington note nothing.
- A **back plate** is digits.
- The **printing location** (`dc` or `fw`) is read from the face plate when
  one is given, so the two cannot disagree. It is set by hand only where no
  face plate is recorded.

The location tells two Friedberg numbers apart (a 2017-A $1 from each
facility). A face and back from different eras is how a mule (a note printed
from plates of mismatched eras) is found.

## What the rules decide

| Default | From | Only when |
|---|---|---|
| note type | denomination, series year and letter, seal, serial form | one class remains |
| note type | series year alone, for a large-size series only National Bank Notes carried (Series 1902) | no class is recorded |
| seal color | the issue | the issue has one seal |
| signature combination | the issue | one pair signed it |
| Federal Reserve district | serial number | the class is Federal Reserve Note and the serial is well formed |
| composition, metal, fineness, gross and fine weight | denomination or design series, country, year, and the set and strike where a set has rows of its own | one composition covers every year of the item's range, or, with no year, every run of its design |
| fine weight | gross weight times fineness | the item is not a note, has both, and no composition decides its fine weight |

Note type is decided first, because seal, signatures and Bank depend on it.

**Serial form.** Where a series was issued as two classes with the same
seal, the serial's form can name one. Series 1929 was both a Federal
Reserve Bank Note and a National Bank Note, both brown-sealed: a FRBN's
serial is the Bank's letter, eight digits and a letter (`B00372239A`); a
National's is a letter and at most six digits, with a closing letter on
Type 1 (`E000169A`) and none on Type 2. A National's serial is read up to
a slash, as PMG writes its two (`B175109 / 23217`). A serial of neither
form leaves the class to a person (`SERIAL_FORMS`).

**Large-size Nationals.** The issue facts are small-size only, so a
large-size note normally gets no default. Series 1902, with no letter,
was carried only by National Bank Notes, so it decides the class alone;
nothing else follows, since a National's seal and signatures vary with
its bank and date (`NATIONAL_ONLY_SERIES`). A class a person recorded
that is not National is reported as disagreeing, not changed.

**Weight.** A coin's weight is its composition's. A bar, a round or a medal
has no composition, so its gross weight and fineness are entered by hand --
per piece, in troy ounces or grams, kept in troy ounces. The fine weight is
worked out from them:

- filled when empty;
- kept in step with the two while it is the rule's;
- cleared when either is gone;
- left alone once a person types it (a one-ounce gold coin holds 1 troy
  ounce and weighs more).

A weight `app.bullion_weights` guessed is derived like any other default, but
it has no composition to lose. A composition's facts replace it, and their
absence does not take it back.

**Text as evidence.** Where a series was issued in several classes, a note's
**rating** (the grade text in the owner's words) decides the class when it
names exactly one of them, by label or nickname: "Legal Tender" picks United
States Note. Titles and descriptions are not read: on notes they are too
often a lot's listing.

**Attributes** that follow from a note's facts are added the same way -- No
Motto on a $1 Silver Certificate of Series 1928-1935F (`app.attribute_rules`,
`item-attributes-design.md`). One is added only where the note has no link
for that attribute at all, a removed one included. It is taken back only
where the rule added it.

Reported and never written:

| Case | Finds |
|---|---|
| unknown issue | a small-size series and denomination with no issue in the facts, for a face value the facts cover (a Goldback is not one) |
| ambiguous | several classes remain and nothing decides between them |
| disagrees | a recorded class, seal, signatures, Bank or composition the facts rule out; a note carrying an attribute its series never has |
| needs evidence | a note whose series may or may not carry a rule's attribute (a 1935G star note without No Motto) |
| serial prefix | a $5-or-higher Federal Reserve Note of Series 1996 on whose first serial letter is not its series' letter, or whose Bank letter is not a Bank |
| retracted | a derived value cleared because the facts no longer support it |

A deleted item keeps its defaults current but is reported in none of these:
it cannot be found in the console to be put right.

## When defaults are applied

- **On every write.** Creating an item, a single edit and a bulk edit each call
  `refresh_items` in the same transaction, so a corrected series year corrects
  the class derived from it. It refreshes the design series too
  (`series_classify.refresh_series`, described under "On save" in
  [series-classification-design.md](series-classification-design.md)). It
  then decides again the items whose series that changed, since a coin's
  composition can follow from its series.
- **At entry.** Receiving's Identify section asks one of two lookups:
  - `GET /api/defaults/note` (denomination, series year and letter, serial);
  - `GET /api/defaults/coin` (denomination, country, year; answers the
    metal).

  Both also answer the design series the facts decide
  (`series_classify.suggest_series`). The note lookup returns a `warning`
  when no issue of that denomination has that series, naming the ones on
  record. The lookup runs after a 250 ms pause, and nothing is asked while
  the denomination is empty.

  The section shows the answer as *From these facts* and sets no field:
  saving the item fills them. The note lookup also takes a `rating` and any
  class, seal, signatures or Bank a person chose. A value sent narrows the
  answer and is never suggested back. `POST
  /api/inventory` takes `suggested`, the fields a client filled from a
  lookup and the person left alone; each one that holds a value is recorded
  as `suggestion`.
- **In batch**, run from `backend`. Report, touching nothing.

  Windows (cmd):

  ```console
  cd /d %USERPROFILE%\dev\ccweb\backend
  python -m app.classifier_defaults
  ```

  Linux (bash):

  ```console
  cd ~/dev/ccweb/backend
  python -m app.classifier_defaults
  ```

  Write the defaults.

  Windows (cmd):

  ```console
  cd /d %USERPROFILE%\dev\ccweb\backend
  python -m app.classifier_defaults --commit
  ```

  Linux (bash):

  ```console
  cd ~/dev/ccweb/backend
  python -m app.classifier_defaults --commit
  ```

  It runs between `app.series_match` and `app.series_classify`, and again
  after a coin was given a series: the run order is in
  [The pass](series-classification-design.md#the-pass-python--m-appseries_classify)
  of the series classification.

## The editor

For a banknote the item editor shows, after its kind and denomination, the
note's own fields (`NoteFields.jsx`):

1. what identifies it -- series year and letter, serial, face and back
   plate, where it was printed;
2. then Note type, Seal, Signatures and Reserve Bank.

A derived value carries a *suggested* mark whose tooltip names the rule. Only
"Reserve Bank" (Alt+B) has an accelerator: no other free letter is in their
labels.

## Out of scope

- **Large-size notes** (before Series 1928). Their classes overlap far more
  (Series 1875 and 1882 served several classes at once) and need text
  evidence.
- **Friedberg numbers**: never seeded.
- **Mint** cannot be derived -- it is what is struck on the coin -- though a
  mint that did not strike a denomination in a year could be flagged.
- **Key dates**: not built.

## Sources

- BEP, public domain: https://www.bep.gov/currency,
  https://www.bep.gov/currency/serial-numbers/,
  https://www.bep.gov/currency/history, https://www.bep.gov/currency/faqs
- Wikipedia, "United States one-dollar bill" and the $2 through $100 articles,
  section "Series dates / Small size" (evidence, not authority)
- USPaperMoney.info; SPMC wiki (Series 1929 National Bank Notes)
- US Mint glossary: the preferred source for coin terms
