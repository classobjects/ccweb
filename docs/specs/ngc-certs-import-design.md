# NGC certs import

*2026-12-21*

The console's **Inventory > NGC certs** page reads the NGC cert-lookup pages
the owner's own browser saved for the collection's NGC-graded coins and,
after a preview, writes what they say onto those coins' certificates. It is
the NGC counterpart of the PMG certs import. The owner's steps are in
[ngc-cert-pages.md](../ngc-cert-pages.md); the fields are in
[ui-guide.md](../ui-guide.md#ngc-certs).

## Rules

- **Read, never fetched** ([reference-data.md](../reference-data.md)).
  ccweb reads only the uploaded files. It requests no NGC page and no
  image. What it writes goes onto the owner's own certificates, as typed
  readings would. The price guide value is recorded with the day it was
  read and never shown to buyers.
- **No grade is changed.** NGC's grade is shown beside the recorded one. A
  disagreement is flagged for the owner to settle in the item editor.
- **Nothing is written unseen.** Preview first, then Apply sends only the
  ticked readings. A reading that changed since the preview is refused,
  and the whole Apply writes nothing.

## The saved files

`app/ngc_cert.py` reads them. A file is a JSON list with one record per
page, in either of two shapes:

- the current capture, `{"path", "read", "found", "imgs", "text"}`, which
  carries the day the page was read, and `found: false` when NGC does not
  know the certificate;
- an earlier capture, `{"path", "status", "title", "imgs", "text"}`, with
  no day. Many of its records are NGC's activity-limit page.

Only the text from `Cert # <number> Description` on describes the coin.
The text before it holds NGC's hidden messages and its search form. From
that block the import reads:

- the description and the grade, kept as NGC prints them;
- the price guide value: `$40.00`, or `$25.00*` with NGC's asterisk, which
  is kept in the printed text. `Not Available` is no value;
- the population, `In <grade>: n In Higher Grades: n`. The higher count may
  be missing, and so may the whole population (`View`, `Not Available`, an
  unrendered template);
- the full-size obverse and reverse, `NGC<cert>_OBV.jpg` and `_REV.jpg` in
  either case, in any folder on NGC's image host. Thumbnails (`@200X300`,
  `TN_`) are not taken.

A record with no such block, such as a refused page, is skipped and listed
with the reason. Several files are read together. When records name the
same certificate, the one read latest wins. A record with no day counts as
older than any record with a day. On the same day, the later record wins.

## Matching

A page matches a certificate held by an NGC-graded item: either the
certificate's own grading service is NGC, or it has none and the item's
grading service is NGC. Deleted items and split lots are left out. The
cert numbers are compared with hyphens and spaces removed, so `3803081-010`
and a typed `3803081010` match. The preview also lists:

- the certificates the files name that no such item holds;
- the collection's NGC certificates the files do not name;
- the records that were skipped.

## Preview

The preview shows one row per matched certificate:

- the item code and title, with NGC's description beside them;
- NGC's grade, the recorded grade, and `grade_agrees`. The grades agree
  when the number (and its plus) is the same and the strike type is the
  same where both name one. When NGC prints a word grade (`BRILLIANT UNC`,
  `GEM PROOF`, `FIRST DAY OF ISSUE`) or a reverse proof's `RP`, nothing is
  compared and nothing is flagged;
- the population, the price guide and the image addresses, as recorded and
  as on the page;
- **Not found at NGC** when `found` is false. Such a row offers nothing.

The page ticks a population or price guide when the certificate holds none,
or when the recorded reading was read before the page. The box starts
unticked, both readings shown, when the recorded reading is later, has no
day, or is another value read the page's own day: those are most likely
typed by hand. A reading already recorded as on the page is not offered.
Changing the day for undated pages sets their rows' ticks again. A row
whose certificate more than one item holds says so (`holders`). The
price guide is stored without NGC's asterisk: there is no column for it. The image addresses
are offered as in the PMG import: ticked when the certificate holds none,
and unticked when it holds different ones.

## Apply

`POST /api/ngc-certs/apply` locks the items in id order and checks every
change again. Then it writes all the changes in one transaction:

- the population (`inventory.record_population`), dated the day the page
  was read;
- the price guide (`inventory.record_price_guide`), dated the same day;
- the image addresses, straight onto the certificate.

None of these is an item field, so the item's version and history do not
move. Each change carries the day its page was read. An undated page uses
the day the owner gives on the page. That day starts as the day its file
was saved.

The whole Apply is refused, and nothing is written, for:

- **422:** a change that carries nothing; an item that does not hold the
  named NGC certificate; an address that is not NGC's full-size photograph
  of that side of that certificate.
- **409:** a population, price guide or image addresses that are neither
  what the preview showed (`was_*`) nor already what is sent.

A reading already recorded as sent is left alone. So the same preview
applied twice writes nothing the second time, and the answer counts only
the readings that changed.
