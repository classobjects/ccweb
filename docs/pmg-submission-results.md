# PMG submission results: from graded notes to a costed workbook

*Written 2026-12-04, from the first run, on PMG invoice 2609646.*

How to turn a finished PMG grading submission into one workbook that has,
for every note:

- PMG's description, grade, comments and pedigree;
- PMG's population (how many it has graded in this grade, how many higher);
- links to the cert page and the full-size images of both sides;
- what the note cost: purchase price from the collection, plus its share of
  the grading fees;
- a suggested selling price, and what to check before listing.

The work splits between **your browser** (anything PMG keeps behind a sign-in
or a bot check) and **`scripts\ccweb_pmg`** (everything else). Each step
below says which one does it.

- Read [reference-data.md](reference-data.md) before pricing. Suggested
  values are a publisher's kind of data, so they stay in your own folder,
  never in this repository or the database.
- The tool is `backend/pmg_submission/`. Its module docstrings explain each
  file's format in more detail than this page. The cert pages are read by
  `backend/app/pmg_cert.py`, which the console's PMG certs import (step 3a)
  shares.

## What you need

- **The submission folder.** Keep one folder per submission and put every
  file in it. Your own copy of PMG's submission form goes there too (a
  scanned PDF, such as `pmgnotes_submission_2609646.pdf`), along with the
  carrier's receipt for the box sent to PMG.
- **A browser where you are signed in at pmgnotes.com.** Use your everyday
  browser, not one an automation tool opened (see
  [Why a browser](#why-a-browser-and-not-a-script)).
- **A recent collection backup.** It is the `ccwebdb_*.xlsx` that
  `ccweb_backup` writes daily to `CCWEB_BACKUP_DIR`. On a computer without
  the database, the synced copy of that folder works. Purchase costs come
  from it, so a note bought today appears after tonight's backup.

## The files

All of them live in the submission folder. INVOICE is PMG's invoice
(submission) number.

| File | Made by | Holds |
|---|---|---|
| `InvoiceDetailReport-INVOICE.csv` | you, from PMG (step 1) | PMG's line items: cert, description, grade, comments, serial |
| `pmg-INVOICE-console.js` | `ccweb_pmg console` (step 2) | the script you paste into the browser console |
| `pmg-INVOICE-certs.json` | the console script (step 3) | every cert page's text and image addresses |
| `pmg-INVOICE-worksheet.csv` | `ccweb_pmg worksheet` (step 4), then you | declared values, Variety ticks, claims, item codes, sellers bought from directly, suggested values |
| `pmg-INVOICE-sellers-SITE.js` | `ccweb_pmg sellers` (step 5a) | the script you paste on a Whatnot or eBay tab |
| `pmg-INVOICE-sellers-SITE.json` | that script (step 5a) | each order page's seller id and seller page |
| `INVOICE_results.xlsx` | `ccweb_pmg build` (step 6) | the workbook |

## Where PMG keeps what

| What | Address | Reachable by |
|---|---|---|
| Submission page | `https://www.pmgnotes.com/account/my-submissions/tracking/INVOICE/` | your signed-in browser |
| Line items, as CSV | `https://www.pmgnotes.com/account/my-submissions/download/invoice/INVOICE/` (the page's **Download Submission Detail** button) | your signed-in browser |
| One note's cert page | `https://www.pmgnotes.com/certlookup/CERT/GRADE/`, where CERT is `INVOICE-LINE` and GRADE is the number (`66`), or `NotListed` for a note PMG did not grade | your own browser only (a Cloudflare check) |
| A note's images | `https://ccg-imaging-pmg-notes-production.s3.amazonaws.com/FOLDER/PMGCERT_REV.jpg` and `_OBV.jpg`; with a `TN_` prefix before `PMG`, the thumbnail. **The names are backwards:** `_REV` is the holder's front (the grade label over the note's face) and `_OBV` its back, so the workbook's Obverse column links `_REV` | anyone, once FOLDER is known |
| Fees per tier | `https://www.pmgnotes.com/submit/services-fees/` | anyone |

Four facts shape the whole procedure:

- **The submission page and its CSV give no images.** The data behind the
  page has, for each line, only the description, grade, serial, comments and
  the cert page's path. The images are on the cert pages alone.
- **Image addresses cannot be guessed.** FOLDER is a random identifier,
  different for every note. With another note's FOLDER, the image host
  answers Access Denied. Only the cert page tells you a note's FOLDER.
- **The cert page knows more than the CSV.** It has the pedigree (PMG's
  attribution: "Overprint on Back Error", "Radar-Rotator S/N", "Repeater
  Serial Number"), the issuing bank of a National Bank Note, and the
  population counts. The pedigree line appears only when PMG assigned one.
- **The full-size image is about 2 MB; the `TN_` thumbnail is about 20 KB.**
  The workbook links the full-size image.

## Why a browser, and not a script

The cert pages sit behind a Cloudflare bot check that only a person's own
browser passes:

- A plain HTTP request (curl, Python) gets **403**.
- A browser started by an automation tool (Chrome DevTools, Selenium) shows
  "Verify you are human", and ticking the box **loops**. Cloudflare
  recognizes the automated browser. Signing in to PMG does not help, because
  the account pages and the cert pages are checked separately.
- A `fetch` sent from a tab of your own browser that is showing a cert page
  **passes**. It is same-origin and carries the clearance that tab earned.

So step 3 runs a short script in your browser's console. It reads the pages
one at a time, 1.5 seconds apart, and downloads what it read as one JSON
file. It sends nothing anywhere else. The image host, by contrast, has no bot
check, so `build --check-images` verifies every image link from the command
line.

## The steps

### 1. Download the line items (browser)

Print the two addresses for your invoice. Windows (cmd):

```console
%USERPROFILE%\dev\ccweb\scripts\ccweb_pmg.cmd urls INVOICE
```

Linux (bash):

```console
~/dev/ccweb/scripts/ccweb_pmg.sh urls INVOICE
```

1. Open the **submission page** in your signed-in browser.
2. Click **Download Submission Detail**.
3. Move `InvoiceDetailReport-INVOICE.csv` from Downloads into the submission
   folder.

The CSV's sixth column has no heading. It holds the cert number,
`INVOICE-LINE`.

### 2. Write the console script (tool)

Windows (cmd):

```console
cd /d SUBMISSION_FOLDER
%USERPROFILE%\dev\ccweb\scripts\ccweb_pmg.cmd console InvoiceDetailReport-INVOICE.csv
```

Linux (bash):

```console
cd SUBMISSION_FOLDER
~/dev/ccweb/scripts/ccweb_pmg.sh console InvoiceDetailReport-INVOICE.csv
```

This writes `pmg-INVOICE-console.js` beside the CSV, with every note's cert
page in it. It also prints the first note's cert page address.

### 3. Save every cert page (browser)

1. In your **everyday** browser, open the first note's cert page (step 2
   printed it). If Cloudflare asks, tick the box once; in your own browser
   it clears.
2. Press **F12** and open the **Console** tab.
3. Chrome refuses a paste into the console until you type `allow pasting`
   and press Enter. Do that the first time.
4. Open `pmg-INVOICE-console.js` in a text editor, copy all of it, paste it
   into the console and press Enter.
5. Watch one line per note: `/certlookup/INVOICE-001/66/ 200 4 images`.
   - `200` and `4 images` (full size and thumbnail, front and back): good.
   - `403`: Cloudflare blocked the script. Reload the cert page, tick the
     box if asked, and run it again.
   - `200` and `0 images`: PMG has changed how its page loads images. The
     script needs updating (see [Troubleshooting](#troubleshooting)).
6. At `DONE`, the browser has saved `pmg-INVOICE-certs.json` to Downloads.
   Move it into the submission folder.

For 50 notes this takes about 75 seconds.

### 3a. Fill the notes from the cert pages (console)

The cert pages hold PMG's population and, for a National Bank Note, the
issuing bank. The console copies them onto the notes in the collection.

1. In the console, open **Inventory > PMG certs**.
2. Under **Saved cert pages**, choose `pmg-INVOICE-certs.json`.
3. Read the preview. It has one row per note a page matches: by its PMG
   certificate, written with its dash or without it, or, when no note
   holds the certificate, by its exact serial (step 2 of
   [How a note is matched](#how-a-note-is-matched-to-the-collection); no
   near serials). The pages matched by neither are listed above the table
   with the reason:
   - the note with the serial already holds a certificate -- most often a
     mistyped one, such as `26090646011` for `2609646-011`: correct it in
     the item editor, then choose the file again;
   - two notes have the serial, or two pages give one note's serial;
   - the note is graded by another service;
   - the page gives no serial (`None~...`), or no note has it.
   - **Record PMG cert** is ticked on a note matched by serial: it records
     the certificate, and PMG as the grading service when the note has
     none. **Grade**, offered when the note has no grade, starts unticked.
   - **Population** is ticked for every note PMG gave one.
   - **Image addresses** (the certificate's full-size front and back on
     PMG's image host, with Front and Back links) is ticked when the
     certificate holds none, and unticked, showing both, when it holds
     others. A file imported before the addresses were kept can be chosen
     again: its notes are offered just their image addresses. The server
     stores the addresses and the item editor links them; nothing fetches
     the images.
   - **Bank and town** is offered for a National Bank Note whose description
     reads as bank, town and state: "The First NB Adairville Kentucky"
     becomes "The First NB" in "Adairville, Kentucky". It is ticked when the
     note records no bank or town, and unticked, showing both, when they
     differ. The charter number is not on the page; type it in the item
     editor.
4. Check **Population as of**: it starts on the day the file was saved.
5. Press **Apply**. A note for sale asks first. A note matched by serial
   that changed since the preview is left alone and named under the result;
   the rest are written.

The server reads only the file you choose. What each field means is in
[ui-guide.md](ui-guide.md#pmg-certs).

### 4. Write the worksheet (tool)

Windows (cmd):

```console
cd /d SUBMISSION_FOLDER
%USERPROFILE%\dev\ccweb\scripts\ccweb_pmg.cmd worksheet InvoiceDetailReport-INVOICE.csv
```

Linux (bash):

```console
cd SUBMISSION_FOLDER
~/dev/ccweb/scripts/ccweb_pmg.sh worksheet InvoiceDetailReport-INVOICE.csv
```

This writes `pmg-INVOICE-worksheet.csv`: one row per note. Its columns after
`check` are context to read while filling it in (description, grade,
comments, pedigree, cert-page title, serial). The tool never overwrites a
worksheet. To start again, move the old one aside.

### 5. Fill in the worksheet (you, or Claude)

Fill the first columns from your copy of PMG's submission form:

| Column | From | Used for |
|---|---|---|
| `declared` | the form's Declared Value | stands in for the purchase cost when no item matches; also a check against it |
| `variety` | `Y` where the form's **Variety** box is ticked | the attribution fee ("PMG Services") is spread over these notes |
| `claimed` | the error or variety written beside the box | the workbook flags a ticked claim that PMG did not attribute |
| `item` | the collection's item code (`CC-007246`), only when the serial cannot find the note | a missing-print note has no serial to match |
| `seller` | who sold the note, only when it was bought directly and has no order page (`thefatboy13`) | the Seller column; it wins over ccweb and the order pages |

Then fill the suggested value for each note:

| Column | Meaning |
|---|---|
| `low`, `high` | the range of recent comparable sales |
| `list` | the asking price you suggest |
| `confidence` | `H` (a sale of the same catalog number in the same grade), `M` (close comparables), `L` (depends on something only the note shows) |
| `basis` | which sales, briefly: "Fr.40 PMG 35 sold $454 (eBay 9/2025)" |
| `check` | anything to do before listing |

How to price, and what to look out for, is in [Pricing](#pricing).

### 5a. Read each seller from its order page (tool, then browser)

The workbook's **Seller** column comes from the purchase order's seller in
ccweb. Most orders record none, but the order's own page names one: on both
eBay and Whatnot a **Sold by** label is followed by a link whose text is the
seller's id and whose address is the seller's page. Both sites need you
signed in and refuse an automated browser, so, as in step 3, a script runs
in your own browser.

Windows (cmd):

```console
cd /d SUBMISSION_FOLDER
%USERPROFILE%\dev\ccweb\scripts\ccweb_pmg.cmd sellers InvoiceDetailReport-INVOICE.csv
```

Linux (bash):

```console
cd SUBMISSION_FOLDER
~/dev/ccweb/scripts/ccweb_pmg.sh sellers InvoiceDetailReport-INVOICE.csv
```

It writes `pmg-INVOICE-sellers-whatnot.js` and `pmg-INVOICE-sellers-ebay.js`,
one per site with orders that record no seller, and prints an order page of
each. For each script:

1. In your everyday browser, signed in to that site, open the order page it
   printed (the script must run on a tab of that site: `www.whatnot.com` or
   `order.ebay.com`).
2. **F12**, **Console**, paste the script's contents, Enter.
3. Watch one line per order: the order's address, `200`, and the seller.
   `NO SELLER FOUND` means the page had no "Sold by" link.
4. At `DONE`, move `pmg-INVOICE-sellers-SITE.json` from Downloads into the
   submission folder.

A note with no eBay or Whatnot order page (bought directly, or the order
link is an inbox message) is listed: name its seller in the worksheet's
`seller` column, and record it in ccweb.

### 6. Build the workbook (tool)

Type the fees from PMG's form ("Total Fees") and from the carrier's receipt.
Windows (cmd):

```console
cd /d SUBMISSION_FOLDER
%USERPROFILE%\dev\ccweb\scripts\ccweb_pmg.cmd build InvoiceDetailReport-INVOICE.csv --grading GRADING --services SERVICES --handling HANDLING --pmg-shipping RETURN --inbound-shipping SENT --check-images
```

Linux (bash):

```console
cd SUBMISSION_FOLDER
~/dev/ccweb/scripts/ccweb_pmg.sh build InvoiceDetailReport-INVOICE.csv --grading GRADING --services SERVICES --handling HANDLING --pmg-shipping RETURN --inbound-shipping SENT --check-images
```

| Option | From | Example (2609646) |
|---|---|---|
| `--grading` | the form's "PMG Grading" line: tier fee times notes, after any discount | `1665` (50 × $37, less 10%) |
| `--services` | "PMG Services": the attribution fee for Variety-ticked notes | `350` (35 × $10) |
| `--handling` | "Handling Fee", once per submission | `10` |
| `--pmg-shipping` | "Shipping Fee": PMG's return shipping | `50` |
| `--inbound-shipping` | the carrier's charge to send the box to PMG | `354.71` |

The tool finds the other files beside the CSV by name. It also finds the
newest `ccwebdb_*.xlsx` in `CCWEB_BACKUP_DIR` (name another with `--backup`
or `--backup-dir`). It prints what it matched:

```text
Costs from ...\ccwebdb_20261203_200010.xlsx: 50 of 50 notes matched.
  near-serial matches to check: 029, 037
Wrote 2609646_results.xlsx
Images checked: 100 load, 0 do not.
```

It exits 1 when something it needs is missing: no backup, cert pages missing
for some lines, or an image that does not load. Close the workbook in Excel
before building again, because Excel locks an open file.

The fee options default to 0, so the fees can also be typed into the
workbook's **Fees** sheet afterwards (see below).

## The workbook

**Notes** has one row per note. Blue text is an input or a figure copied from
a source; black is a formula.

- **From PMG:** description, cert-page title (for a National, the issuing
  bank), catalog number, series, denomination, grade, EPQ, comments,
  pedigree, serial, the two population counts, and links to the cert page
  and both images.
- **From the collection:** the ccweb item, the vendor it was bought from
  (linked to the vendor's site, `https://` plus its `host`), the seller
  (the worksheet's `seller`, else the order's seller in ccweb, else the one
  its order page names in step 5a, linked to the seller's page), how it was
  matched, and the purchase cost (`total_cost`: price, plus inbound
  shipping, plus sales tax).
- **From the worksheet:** declared value, Variety tick, claim, the suggested
  value and the check.
- **Formulas:**
  - Grading cost is the note's share of the fees.
  - Total cost is purchase cost plus grading cost. Where no item matched, the
    declared value stands in, and the cell's comment says so.
  - List less total cost is the suggested list price minus total cost.

A totals row ends the sheet.

**Fees** holds the five charges as inputs (yellow) and spreads them:

- grading divided over every note;
- services divided over the Variety-ticked notes only;
- handling and both shipping legs divided over every note.

Its last row adds up the grading cost column. It must equal the total fees:
every dollar charged lands on exactly one note. Correct a fee there and every
row follows.

### How a note is matched to the collection

By serial number, in this order:

1. **The worksheet's `item`**, when given, wins over everything.
2. **An exact serial**, ignoring spaces and case
   (`currency_detail.serial_number`, on items not deleted). The console's
   PMG certs import (step 3a) matches by this rule alone, after the
   certificate, and shares its code (`backend/app/pmg_cert.py`).
3. **A near serial**: the same prefix letter, with digits one slip away from
   PMG's (one digit dropped, added or changed). This is how a typing slip
   made when the note was entered shows up. For example, ccweb's E9801342C
   is PMG's E98013432C.
   - The **Matched by** cell is yellow, and its comment gives both serials.
   - Correct the item's serial in the console.
4. Otherwise **not found** (yellow). Name the item in the worksheet.

PMG writes `None~1082817` for a note it could not read a serial on. The
number after `~` is PMG's own, not the note's, so that note is matched only
by `item`. PMG writes `B175109 / 23217` for a National's two serials; the
Treasury serial (first) is the one looked for.

## Pricing

This is research: what the same note has sold for recently. No tool does it,
and a price guide's figures never go into the repository. With Claude, give
it the worksheet and the certs JSON. Ask for comparable sold prices per note,
grouping common types, and have it fill `low`, `high`, `list`, `confidence`,
`basis` and `check`.

**Where comparable sales are:**

- Heritage Auctions' archive (`currency.ha.com`), which has realized prices;
- eBay sold listings;
- Stack's Bowers;
- dealer asking prices (APMEX, for example), as a second signal only.

**Rules of thumb:**

- **Price from the cert page, not from the CSV.** The CSV omits the
  pedigree, and the pedigree is often where the value is:
  - On 2609646, line 001 read as a plain 1981A $1 Gem 66 EPQ (about $35).
    Its pedigree is **Overprint on Back Error**, which sells in the hundreds.
  - Fold, cutting and ink-smear pedigrees on otherwise common notes are
    worth many times the plain note.
- **Look at the images for any error priced "by degree".** Misalignments,
  folds and cutting errors scale with how far off the note is. A slight
  shift sells for little; a dramatic one, for several times as much.
- **Use the bank for Nationals.** The cert-page title names the bank
  ("The First NB Adairville Kentucky"). A small town with a small issue can
  be worth several times a big-city bank. SPMC's bank lookup
  (`banklookup.spmc.org`) shows a charter's issue.
- **Fancy serials are pedigrees too:** radar, rotator, repeater, binary.
  List them by name.
- **Compare with the purchase cost** in the workbook before you settle a
  price. A list price far under what you paid means either the purchase was
  generous or the research missed something. Recheck that note before
  listing it below cost.

**What the workbook flags in "Check before listing":** your own `check` text,
plus every note whose **Variety box was ticked but PMG gave no pedigree**.
The attribution fee was paid either way. List such a note by what PMG
certified, not by the claim; PMG's comments may still name part of it
("Miscut").

## Troubleshooting

| Symptom | Cause | Remedy |
|---|---|---|
| `403` for a cert page, in curl or a script | Cloudflare | Read the pages with the console script, in your own browser |
| "Verify you are human" loops | the browser is automated | Use your everyday browser |
| A cert page's text contains "Your search activity has exceeded our limits" | PMG's hidden message templates | Nothing: the note's fields follow them, and the tool reads only from "PMG Cert:" on |
| `200` but `0 images` in the console | PMG changed how the page loads images | Open a cert page, F12, Elements; find the `ccg-imaging` image address and update `console.py`'s pattern |
| `SKIPPED: not PMG` in the console | a path that does not stay on pmgnotes.com; the script never sends your sign-in elsewhere | Regenerate the script from PMG's own export (step 2) |
| Access Denied on an image | wrong FOLDER for the note | Use the cert page's own address; never another note's FOLDER |
| "not found" for a note | serial differs by more than one slip, or none | Put its item code in the worksheet's `item` |
| `Cannot write ...: close it in Excel` | Excel has the workbook open | Close it and build again |
| Costs look a day old | the backup is from last night | Wait for tonight's backup, or point `--backup` at a fresh export |

## Example: invoice 2609646

The first run, as a worked example. Your own invoice uses the same steps.

- **The notes:** 50, received 9/2/2026, shipped 12/1/2026. Economy tier,
  matching PMG's 60-working-day estimate.
- **The fees:** grading $1,665.00, services $350.00 (35 Variety ticks at
  $10), handling $10.00, return shipping $50.00, and UPS 2nd Day Air to PMG
  $354.71: $2,429.71 in all. That is $41.59 a note, or $51.59 with a Variety
  tick.
- **Matching:** all 50 notes matched the collection.
  - 47 by exact serial.
  - 029 and 037 by near serial: ccweb has E8169338G and E9801342C, where PMG
    reads E81693384C and E98013432C.
  - 008 by item code: CC-007246, a missing-print note PMG did not grade.
- **What the cert pages added:**
  - an Overprint on Back Error (001);
  - fold, cutting, smear and offset pedigrees;
  - a radar-rotator serial (010) and a repeater serial (045);
  - the banks of the three Nationals (Adairville, Kentucky; Hartford,
    Connecticut; The National City Bank of New York).
- **Variety ticks PMG did not attribute:** nine ticked notes came back with
  no pedigree.
