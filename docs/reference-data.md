# Reference data: what may be shipped

*2026-10-02*

**The rule.** Before any retrieved data goes into the repository, the seed
files under `backend/data/reference/`, or the database, establish that it
is free to use.

**Why.** The catalog is sold, so reference data shipped inside the product
is redistributed with it.

**It is enforced, not advisory.** `backend/tests/test_reference_data_rule.py`
scans every key, value and comment of every seed file for a Friedberg- or
Pick-shaped number (`Fr. 9901`, `Friedberg 9901`, `Pick 9901`, `P-9901`).
It fails naming the file and the text.

## Fact versus arrangement

The line is between a **fact** and a publisher's **arrangement** of facts.

| Safe to ship | Not safe to ship |
|---|---|
| Who held an office and when (Treasurer, Secretary of the Treasury) | **Friedberg** numbering, the arrangement published in *Paper Money of the United States* |
| Design series names and their year spans | **Pick** numbering for world notes |
| Mint specifications and legislated compositions | A vendor's price-guide values |
| Collector nicknames in common use | Any catalog's mapping of attributes to its own numbers |

For example: that a note carries a given pair of signatures is a fact. That
the same note has a particular catalog number is one publisher's numbering
scheme.

## What follows from it

- **A catalog number is recorded, never shipped.** The `friedberg_number`
  table models the concept and ships empty. The owner enters a number per
  note, from the note's holder or the owner's own copy of the catalog,
  exactly as a certification number is entered. Rows recorded that way are
  reused by later lookups.
- **The software never fetches, parses or stores search results.** The
  console can build the text of a web search for a note. What the owner
  reads there and types in is theirs to record.
- **A grading service's page about the owner's own piece is read, never
  fetched.** PMG's cert page for a note the owner submitted gives its
  population (how many PMG has graded in that grade, and higher) and, for a
  National, its issuing bank and town. NGC's cert-lookup page for a coin
  the owner holds gives its population, NGC's price guide value and the
  addresses of its photographs. The owner's own browser saves those pages
  ([pmg-submission-results.md](pmg-submission-results.md), step 3;
  [ngc-cert-pages.md](ngc-cert-pages.md)), and the console's PMG and NGC
  certs imports read the uploaded files and nothing else
  (`app/pmg_cert.py`, `app/routers/pmg_certs.py`, `app/ngc_cert.py`,
  `app/routers/ngc_certs.py`). What they write goes onto the owner's own
  certificates as typed facts would: no PMG or NGC page or image is
  requested, stored whole or shipped. The list of US states the PMG import
  matches a bank's town against is a fact.
- **A grading service's guide value is recorded on the owner's own piece,
  never shipped.** The value a service's cert page gives for the owner's
  own certificate may be typed onto that certificate with the day it was
  read (`item_certification.price_guide`), or taken from pages the owner's
  own browser saved, as the NGC certs import takes NGC's price guide value
  with the day its page was read. It is never fetched, never seeded, and
  never shown to buyers; no price list is copied.
- **The format of a number is not the catalog.** Normalizing how a typed
  number is written (`app/fr_format.py`,
  `frontend/src/management/friedberg-format.js`) restates no mapping.
- **Tests use synthetic numbers.** Friedberg numbers in tests and fixtures
  are in the 9900s, past any real number.
- **A seed file of retrieved facts says where they came from**, in its
  `_comment`:
  - These name their sources: `composition.json`, `issuer.json`,
    `banknote.json`, `condition.json` (the grading services' published
    scales), `note_issue.json`, `signatures.json`, and `series.json` (which
    names the specification that lists its sources).
  - `attribute.json` and `error_type.json` hold terms, and name where the
    terms come from.
  - `classification.json` and `operations.json` hold mostly the product's
    own vocabulary. They also hold two sets of retrieved figures -- the
    bullion products' weights and finenesses, and the carriers' tracking
    addresses -- whose source is not recorded.

  The loader reads no `_comment`, so nothing but a reader checks a source
  line.
- **`backend/data/us_zip_codes.txt`** is no seed file but ships the same
  way, for the ZIP Code and District ZIP serial designations. Its header
  names both its sources; `python -m app.zip_codes` writes it from them.
  - The US Census Bureau's 2020 ZIP Code Tabulation Area to county
    relationship file: each ZIP code and the counties it lies in. A work of
    the US government, so public domain.
  - Each county's Federal Reserve district, as the Board of Governors'
    *Description of Federal Reserve Districts* (March 1996) assigns it,
    read from the Federal Reserve Bank of Kansas City's county table of it
    (Technical Briefing 19-01). Which district a county lies in is a fact,
    not an arrangement. The table agrees with the Board's current count of
    counties in every split state, but for two where the Board's own total
    is one short of the state's counties (Illinois, New Mexico).
  - USPS's own ZIP list is sold under licence and is not used.
- **A garbled retrieval is not a source.** Partial and correct beats
  complete and invented. A vocabulary is seeded with what is known and
  extended by hand.
