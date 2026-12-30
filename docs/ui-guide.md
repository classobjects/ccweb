# A tour of the screens

Last revised: 2026-12-11.

This guide shows what each screen looks like and how it is used. It is for
someone deciding whether to run this software, or learning to.

It covers the screens only. For the order the work is done in, read
[workflow-new-collection.md](workflow-new-collection.md). For every rule
behind the screens, read [system-administration.md](system-administration.md).

**The pictures hold made-up data.** The shop, the people, the orders and the
prices are invented. The coin and note pictures are drawings marked "DEMO
IMAGE". A long form is shown whole, in one tall picture. A long table or list
is shown by its first rows and its last.

## Contents

- [The console](#the-console): [getting around](#getting-around),
  [Inventory](#inventory), [Procurement](#procurement), [Selling](#selling),
  [Reports](#reports), [Settings](#settings)
- [The shop](#the-shop)

## The console

The management console is where the business is run. It shows costs, sellers
and customers, so only a manager can sign in to it. (Its address is
`/management` on the site.) Tick **Show password** under the password box to
see what was typed; untick it to hide it again.

![The console's sign-in page](images/ui-guide/login.png)

### Getting around

The menu across the top groups the pages by the work they are for. Each
group opens a list of its pages:

| Group | Pages |
|---|---|
| **Inventory** | Coins, Currency, Labels, Scan a label, Photos, PMG certs, NGC certs, Order lookup |
| **Procurement** | Purchases, Receive |
| **Selling** | Listings, Lots, Auctions, Sales, Messages, Offers, Platforms, Spot prices |
| **Settings** | People, Vocabularies, Lists |

**Reports** is a single page, so it is a plain link between Selling and
Settings. A group's list closes when you choose a page, press Escape, or
click elsewhere. The group holding the page you are on is underlined.

**Account** is the person icon at the right end of the header, after the menu.
Press it to open a small panel with your sign-in email (**Signed in as**), the
**Theme** choice and **Sign out**. The panel closes when you choose Sign out,
press Escape, or click elsewhere; changing the theme leaves it open. Theme
shows the pages light or dark, or choose **Automatic** to follow the device's
own setting. The choice is saved to your account, so every computer and phone
you sign in on shows the same. The shop's header shows the Theme box beside
the sign-in name.

The band at the bottom of the window explains whichever field has focus, on
every page. In this guide, each form is followed by a table of its fields with
that explanation, word for word. A field explained once is referred back to
after that. When a form shows an error, the band repeats it in red, so it is
seen however far down a long page you are; the × beside it hides the error,
to show the field help again.

An underlined letter in a label is a shortcut: Alt plus the letter goes to
that field. A window whose button shows "Ctrl+S" saves on Ctrl+S, and Escape
closes a dialog. The full rules are in
[system-administration.md](system-administration.md#the-keyboard-in-edit-windows).

A list of more than ten values, such as grade, series, signatures,
attributes, vendor or storage location, is one box to type in, on every
page. Start typing: the values whose name, code or other name holds the
text open under it, the first highlighted. **Tab**, **Enter** or a click
takes the highlighted one; the arrow keys move the highlight first. Text
that matches nothing, or **Escape**, puts back what was there; an emptied
box clears the field where it may be blank. A click or the down arrow
shows the whole list, with "--" and "+ Add a new value..." at its head.
Enter never saves the form. A shorter list stays a plain dropdown.

![The Selling group open in the console's menu](images/ui-guide/menu.png)

### Inventory

#### Coins and Currency

Most work starts on these two pages, which find items. **Coins** lists
everything that is not a banknote: coins, bullion, sets, medals and tokens.
**Currency** lists notes, with the columns that matter for them, such as
serial, seal and district. On both, an item's order links to its purchase,
with the item's grading certificates on the line under it, each after its
grader's initials: NGC:8878051-054. A PCGS, NGC or PMG certificate opens the
grader's own page for it in a new tab; NGC's and PMG's need the item's grade.

![The Coins page: search, filters, checks and the item table, first rows](images/ui-guide/coins_1.png)

![The Coins page: search, filters, checks and the item table, last rows](images/ui-guide/coins_2.png)

![The Currency page, first rows](images/ui-guide/currency_1.png)

![The Currency page, last rows](images/ui-guide/currency_2.png)

Type in **Search**, narrow with the dropdowns, and click a column heading to
sort; an item code opens that item in the editor. What the search matches,
how the dropdowns list their values and how sorting works are in
[system-administration.md](system-administration.md#finding-items).

Every field but Seller's item id, Error and Attribute has an Alt+letter
shortcut, underlined in its label: Alt+S the search box, Alt+H the tips,
Alt+C clear, Alt+Y and Alt+O the years, Alt+P the coins' **Strike type**. A
shortcut on a disabled dropdown does nothing.

##### Search and filters (Coins and Currency)

The search and filters, as the help band explains each one:

| Field | Shown | What it is |
|---|---|---|
| **Search** |  | Finds items whose title, description, rating, item code, purchase order number or seller's name contain what you type, ignoring case, and items whose series, mint, strike, designation, note type or attribute is called that. Several words are one phrase, in that order. % stands for any run of characters and _ for exactly one. Press Enter or leave the box to search. |
| **Search tips** |  | Worked examples of the search box; click one to run it. |
| **Denomination** |  | The face value printed on the note or coin -- $1, $5, a half dollar. In the item editor, Receiving and bulk edit it offers the item's country's currencies' face values (a bulk edit's when every selected item on the page shares one country), each with its currency where that is not the US dollar and the years it was issued where known: 5 Pesetas (Spanish Peseta), 2 Euros (2002-). |
| **Series** |  | The one design this piece was struck or printed in, as collectors name it: Morgan Dollar, Walking Liberty Half Dollar, or for a note Funnyback. Each design is distinct, and an item has at most one. Price guides and population reports are organized by it, and for a coin it can decide the metal and weights. On a note it is not the series year printed on the face: in "SERIES 1935 A", 1935 is the series year. A private round or bar has no design series; say what it is with Bullion form. |
| **Kind** | Coins | What the item is: a coin, a banknote, bullion, a set, and so on. It decides which fields apply -- a note has no metal or strike type, a coin no serial number. |
| **Metal** | Coins | What it is struck in: silver, gold, copper, copper-nickel clad, and so on. With the fineness and weight, it decides the melt value. |
| **Strike type** | Coins | How the coin was made: a business strike, made for circulation and graded Mint State (MS), or a proof, struck with specially polished dies for collectors and graded PR. It decides whether a 65 reads MS65 or PR65. |
| **Mint** | Coins | The mint that struck the piece, listed by name. A government mint puts its mark on the coin -- P Philadelphia, D Denver, S San Francisco, O New Orleans, CC Carson City, W West Point -- though most older Philadelphia coins carry none; a refiner such as Valcambi strikes no mark. |
| **Country** | Coins | The country that issued it. In the item editor it comes before Denomination and narrows it to the face values of that country's currencies; with none chosen, the United States'. |
| **Note type** | Currency | The kind of note, printed across the top of the face: Federal Reserve Note, Silver Certificate, United States Note, and so on. |
| **Seal color** | Currency | The color of the Treasury seal, right of center on the face: green on a Federal Reserve Note, blue on a Silver Certificate, red on a United States Note; brown, gold and yellow on some older and wartime issues. |
| **Reserve Bank** | Currency | The Federal Reserve Bank that issued the note: the letter in the black seal on the left of the face (A Boston to L San Francisco; B is New York). The same bank shows as the number printed four times around the face (2 for New York). |
| **Series year** | Currency | The year after the word SERIES on the face, near the signatures -- "SERIES 1963 A" is 1963. It is the year the design was adopted, not the year the note was printed: notes of one series are often printed for years afterwards. |
| **Status** |  | Shows only the items at this point in buying: ordered (bought, not yet arrived), received (in hand), canceled (the order was called off), returned (sent back to the seller), missing (paid for, never arrived) or unknown. Any shows every status. |
| **Disposition** |  | What has become of the item once it is yours: held, listed, sold, shipped, delivered, returned. Status says whether it has arrived; disposition says where it stands in selling. |
| **Label** |  | Narrows to items by their holder label: labeled (on the holder, and it still reads the same), printed, not applied (printed and waiting to go on the holder), not labeled (nothing on the holder) or needs a new label (on the holder, but the item has changed since). Items that are sold or not in the collection are never labeled, so no state includes them. |
| **Error** |  | Only items with this printing or minting error recorded on them. The list is of the errors the matching items carry, each with how many. |
| **Attribute** |  | Only items carrying this attribute: Star Note, Radar, First Strike, CAC and the like. The list is of the attributes the matching items carry, each with how many. |
| **Serial number** |  | All or part of a serial, anywhere in it. _ stands for exactly one character, so B1234567_ finds a run of consecutive notes; % for any run. On coins it is a bar's, round's or Goldback's own serial. (any) in the box finds an item that has one; (empty), an item that has none. |
| **Item code** |  | All or part of an item code: CC-000412, or 412. |
| **Catalog number** |  | All or part of any catalog number an item carries, with the catalog or without: Criswell NC-125, NC125 and KM 112 all work. Dashes and spaces are ignored. A note's Friedberg number is not searched here. (any) in the box finds an item that has one; (empty), an item that has none. |
| **Certificate** | Currency | All or part of a grading service's certificate number, on any of a note's certificates. Dashes and spaces are ignored, so 2609646023 finds PMG 2609646-023. (any) in the box finds a note that has one; (empty), a note that has none. |
| **From item** |  | The first item number of a range, as on its label (004521) or with the prefix (CC-004521). With To item, every item numbered from one to the other, both included; alone, every item from it on. Add all matching to label batch then queues their labels. |
| **To item** |  | The last item number of a range, included, typed as 004521 or CC-004521. Alone, every item up to it. |
| **Seller's item id** |  | All or part of the seller's id for the listing an item was bought from -- eBay's item number. Every piece split from one listing keeps it, so one number can find several items. (any) in the box finds an item that has one; (empty), an item that has none. |
| **Order number** |  | The seller's order or invoice number, from the receipt, email or packing slip. When searching, part of it is enough: "4452" finds order 114-4452-X, upper or lower case alike, and the dashes may be left out: "1144452X" finds it too. (any) in the box finds an item that has one; (empty), an item that has none. |
| **Seller** |  | Only items bought from this seller -- the account or shop on the vendor's marketplace, such as an eBay seller. Part of the name is enough, upper or lower case alike. (any) in the box finds an item that has one; (empty), an item that has none. |
| **Grade** |  | A grade or a range of grades: 65 is exactly 65, 64+ exactly 64+, and 55% both 55 and 55+. PR69 names the strike too. BU is 60-62, BU+ 63-64, BU++ 65-66 and BU% all three. Coins and notes each use their own scale. |
| **Year from** |  | Only items dated this year or later. Leave blank for no lower limit. |
| **Year to** |  | Only items dated this year or earlier. Leave blank for no upper limit. |
| **A data-quality chip, such as no year (12)** |  | Ready-made lists of items needing attention, with how many each finds: no grade, no cost, and so on. Click one to show only those items; click it again to go back. Only checks with something to find are shown. |
| **Missing** | after following a report's link | Only items with this field left empty -- usually set by following a link from a report. Click it to remove it and show the rest again. |
| **Only these items** | after following a report's link | The list is narrowed to items a report named -- the notes of one set of matching serial numbers. Click it to remove it and show the rest again. |
| **Clear filters** |  | Empties the search box and every filter, showing everything in this view. |
| **Select this page (table heading)** |  | Ticks every item on this page -- this page only, not every match -- to act on them together: edit them in bulk, offer them for sale or group them into a lot. |
| **A row's tick box** |  | Tick items to act on them together: edit them in bulk, offer them for sale or group them into a lot. |

The rounded chips are data-quality checks. This one shows the items with no
grade:

![Coins narrowed to the items with no grade, first rows](images/ui-guide/coins_issue_1.png)

![Coins narrowed to the items with no grade, last rows](images/ui-guide/coins_issue_2.png)

Tick rows to get the bulk bar. It sets a value on all the selected items,
offers them for sale, or groups them into a sales lot:

![Three coins selected, with the bulk bar above the table, first rows](images/ui-guide/coins_bulk_1.png)

![Three coins selected, with the bulk bar above the table, last rows](images/ui-guide/coins_bulk_2.png)

##### The bulk bar

The bulk bar's fields:

| Field | Shown | What it is |
|---|---|---|
| **Field to change** | Year and Metal on Coins only | Which one field to set on every selected item. The value beside it replaces what each item holds. All of them are changed or none: if any one is refused, nothing is. Grade is typed as on an item (65, MS65) and metal as its code; country and denomination are picked from their lists; Grading is Send, Sent or Not for grading, which clears it. |
| **New value: Year** | Coins | The date struck on the coin. |
| **New value: Grade** |  | The condition, on the 1 to 70 scale graders use -- 70 is perfect. Coins and notes each have their own scale in this list. Each grade starts with its number (35 Choice Very Fine), so typing the number in the list finds it; descriptions and labels still write Choice Very Fine 35. |
| **New value: Country** |  | As under *Search and filters (Coins and Currency)*. |
| **New value: Denomination** |  | As under *Search and filters (Coins and Currency)*. |
| **New value: Metal** | Coins | As under *Search and filters (Coins and Currency)*. |
| **New value: Storage location** |  | Where the piece is kept -- a safe, a bank box, home. Optional: choose it when it is known, and change it whenever the piece moves; every move is kept in the item's history. It never shows to a buyer. |
| **Group into lot: Lot** |  | Where the selected items go: a new lot, or one still being assembled. A lot is offered and sold as one thing. Grouping changes nothing else about an item, which stays in stock. |
| **Group into lot: Title** | a new lot | What the new lot is called: the Lots page lists it by this, and its offer starts from it. |
| **Mark label applied** |  | Records that the printed labels of the ticked items are now on their holders. Only an item with a printed label waiting is marked; the bar names any other and leaves it as it was. |
| **Add to label batch** |  | Puts every selected item on the list of labels to print next, and says "N added". All or none: if any item is sold or otherwise takes no label, nothing is added and the refusal names each such item. The Labels page prints the batch. |

A search that finds a single item opens it in the editor straight away. If you
close the editor, it stays closed until the search changes.

**Add all N matching to label batch** puts every item the filters match, on
every page, on the list of labels to print next, and says how many were added,
how many were in it already and how many take no label (sold, deleted or split),
which are passed over. Past 200 matches it asks first. The Labels page prints
the batch. To label a run of numbers, fill in From item and To item, and pick
Not labeled under Label to leave out the ones already done.

**Review these** walks through the current result in the editor, one item at a
time. The list is frozen when you start, so fixing an item does not skip the
next one. Saving moves on to the next item, and saving the last one ends the
review. **Leave review** or Escape returns to the list.

![Review, with the item editor open on the first of the result](images/ui-guide/review.png)

#### The item editor

Everything recorded about one item is here. Changes are held until **Save**.

- A value marked *suggested* was worked out from the facts. Type over it and
  it is yours: nothing fills that field again.
- A long list, such as grade, series or signatures, is one box to type in
  ([Getting around](#getting-around)). Signatures are listed by the
  signers' names, alphabetically.
- **Suggest description** (Alt+C) writes a description from what the form
  shows, unsaved changes included: a Fr. number chosen but not yet saved, catalog
  numbers ("Criswell NC-125") and certificate numbers. The fields it reads
  are all above it. If you save with the Description left empty, the
  suggested one is written for you.
- **Store** holds what the shop's page of the item shows
  ([The shop](#the-shop)):
  - **Store title** is the page's heading. Empty, it shows the Description it
    stands for, greyed. Going into it fills in a copy of the Description to
    change. Left unchanged, the copy is not saved, so the shop keeps following
    the Description. A new listing's title starts from it.
  - **Sales description** is formatted text shown under the heading. Its
    buttons make text bold or italic, start a bulleted or numbered list, a
    heading or a quotation, return to a plain paragraph, and link the
    selected text to a web or email address. **HTML view** shows the markup
    to write or paste; **Formatted view** returns. On saving, anything the
    shop does not show, such as pictures, colors and scripts, is removed.
- **Photographs** adds pictures from a file or a web address, and sets which is
  primary.
- **Offers** shows where the item has been offered, ended offers included.
  On a store listing that accepts buyers' offers, the Status cell also says
  how many are open, as a link to them on the Offers page, or "Accepts
  offers; none open".
  **History** shows who changed what and when, with the item's status and
  location moves, newest first: 20 at a time, with **Show all** for the rest,
  read again after every save.
- A banner warns when the item is for sale, because buyers see a change at once.
  Tick **Change it anyway** to save.

![The item editor for a coin](images/ui-guide/editor_coin.png)

A note has its own fields, such as series, serial, plates, seal, signatures and
district. Most of them follow from the series and serial. A National Bank Note
also has its bank's charter number, name and town, shown once Note type says
National Bank Note (or while another note still holds one, so it can be
cleared):

![The item editor for a note](images/ui-guide/editor_note.png)

The editor's fields, top to bottom. Which ones appear depends on the kind. A
note has its own. A coin, bullion, a set, a medal or a token share the rest, in
an order suited to each.

| Field | Shown | What it is |
|---|---|---|
| **Purchase (link in the heading)** | the item is on a purchase | The purchase this item was bought on: its order number and vendor. The order number belongs to the purchase, not the item: this opens the purchase in a new tab, where Edit details changes its number, date, web address, seller or notes. |
| **Move to another purchase** | the item is on a purchase | For an item entered on the wrong purchase. Type part of the right one's order number, vendor, seller or date, pick it, and Move. The item's cost goes with it, and a split lot moves whole: the lot and every piece. The move is kept in the item's History. |
| **Seller's title** |  | What the seller called it, as written in the listing or invoice -- kept as the seller's words. The title a buyer sees is set when it is offered for sale. |
| **Listing web address** |  | The web address of the listing this was bought from -- the eBay, HiBid or Whatnot page. Pieces entered one after another keep it, since a lot comes from one listing. Shown as "Listing" in the item editor, which opens it in a new tab. |
| **Seller's item id** |  | The seller's own number for the listing this was bought from -- eBay's item number. Every piece split from one listing keeps it, so a lot stays traceable. Where it is an eBay item number, the editor's heading shows it as a link that opens the listing on eBay in a new tab. |
| **Item cost** |  | What was paid for this item, in dollars, before shipping and tax. On an order of several items, the price of this one. |
| **Shipping** |  | This item's share of the shipping charged on the order, in dollars. |
| **Target price** |  | What you mean to sell this item for, in dollars. The offer dialog shows it beside the cost, and the reports count it as the value of an item valued as numismatic. Each change is kept in the history. Empty it to clear it. |
| **No sales tax charged** |  | Tick when the seller charged no sales tax at all -- the items are stamped with a rate of zero rather than the default. |
| **Kind** |  | As under *Search and filters (Coins and Currency)*. |
| **Denomination** |  | As under *Search and filters (Coins and Currency)*. |
| **Year (Year from when a range)** | not a note | The date on the coin. For a set, or a coin dated only to an era, tick "Range of years" and give the first and last year. |
| **Range of years** | not a note | Tick when the item covers several years -- a set, a roll, a lot of mixed dates -- to give a first and last year instead of one. |
| **No date** | not a note | Tick for a piece that carries no date at all -- a gold bar, an undated round. Different from leaving the year empty, which means not recorded yet: a piece with no date is not listed under "No year recorded". |
| **Year to** | Range of years ticked | The last year of the range. |
| **Mint** | not a note | As under *Search and filters (Coins and Currency)*. |
| **Series** |  | As under *Search and filters (Coins and Currency)*. |
| **Metal** | not a note | As under *Search and filters (Coins and Currency)*. |
| **Gross weight** | not a note | What one piece weighs, all of it, in troy ounces or grams -- pick the unit beside the box; it is kept in troy ounces. For several pieces, the weight of one: Pieces multiplies it. |
| **Fineness** | not a note | How much of the piece is the metal, as a fraction of 1: 0.999 for fine silver, 0.925 for sterling, 0.9 for 90% coin silver, 0.9167 for 22 karat. |
| **Fine weight** | not a note | The metal in one piece: what the melt value and the precious-metal report count. Leave it empty and it is worked out as gross weight times fineness; type it when it is what is known -- a one-ounce gold coin holds 1 troy ounce of gold and weighs more. |
| **Weight as written** | not a note | The weight in the words it came with, where a number does not say it all: "1 oz each", "1/2 Kilo". |
| **Series year** | a note | As under *Search and filters (Coins and Currency)*. |
| **Series letter** | a note other than a bearer bond | The letter after the series year -- the A in "SERIES 1963 A". It marks a later printing of the same series, usually because a new Treasurer or Secretary signed it. Leave it blank when the series has no letter, as SERIES 1995 does. It is not the letter in the seal: that is the Reserve Bank. If no note of that value was issued in that series, Receiving says so and lists the series that were. |
| **Serial number** | a note | The number printed twice on the face, with a letter before and after. On most Federal Reserve Notes the first letter is the Reserve Bank (B for New York); on $5 and higher from Series 1996 the first letter marks the series and the second the bank. A star in place of the last letter marks a replacement note. |
| **Check serial** | a note other than a bearer bond | Opens mycurrencycollection.com's fancy serial number checker for this serial in a new tab; its Coolness Index goes in the Coolness index box. Ask about the site’s data at dave@mycurrencycollection.com (published at https://www.mycurrencycollection.com/contact under Anything else). |
| **Coolness index** | a note other than a bearer bond | A percentage from 0 to 100 with up to two decimal places, copied from the 'Coolness Index' that mycurrencycollection.com's Check serial page shows. It is CoolNumbers.com's for-fun score for how interesting a serial number is; the site says it does not measure value. Typed by you, never filled in. Ask about the site's data at dave@mycurrencycollection.com, the address it publishes under Anything else on https://www.mycurrencycollection.com/contact. |
| **Star note lookup** | a note other than a bearer bond | Opens mycurrencycollection.com's star note lookup for this note in a new tab, using the face value, the series year (digits only) and the serial as recorded; the run size goes in the Star run size box. The site may not answer for every series. Ask about the site’s data at dave@mycurrencycollection.com (published at https://www.mycurrencycollection.com/contact under Anything else). |
| **Star run size** | a note other than a bearer bond | How many notes were printed in this star note’s run, a whole number above 0, copied from mycurrencycollection.com's Star note lookup page. Typed by you, never filled in. Ask about the site’s data at dave@mycurrencycollection.com, the address it publishes under Anything else on https://www.mycurrencycollection.com/contact. For reading only, a price guide for star notes is at https://www.uscurrencyauctions.com/us-currency-star-notes-value-price-guide.html. |
| **Face plate** | a note other than a bearer bond | The small plate number on the front, beside the check letter: a letter and digits (E82), digits alone on older notes (153), or a letter alone on a large-size note (F on a Series 1902 $20). A note printed in Fort Worth has FW before it (FW E82) -- that is what sets Printed at. With the back plate, it is how a mule is found. |
| **Back plate** | a note other than a bearer bond | The plate number printed on the back, digits only (1234). A face and back plate from different eras make a mule; the Friedberg web search asks about both and answers with an m suffix when it is one. |
| **Printed at** | a note other than a bearer bond | Where the note was printed: Washington, DC or Fort Worth, TX. Read from the face plate when there is one (FW before it is Fort Worth); choose it here only for a note whose face plate is not recorded. It tells some Friedberg numbers apart: the two printings of one series and denomination can each have a number of their own. |
| **Note type** | a note | As under *Search and filters (Coins and Currency)*. |
| **Seal color** | a note other than a bearer bond | As under *Search and filters (Coins and Currency)*. |
| **Signatures** | a note other than a bearer bond | The two signatures printed on the face: the Treasurer of the United States on the left, the Secretary of the Treasury on the right. Each series letter usually has its own pair. |
| **Reserve Bank** | a note other than a bearer bond | As under *Search and filters (Coins and Currency)*. |
| **Charter number** | a National Bank Note, or a note of no type with a brown seal | A National Bank Note only: the charter number the Comptroller of the Currency gave the issuing bank, printed on the face (often as "Charter 1234"), 1 to 99999. With the bank and its town it is much of what a National is worth, and it goes in Suggest description as "Charter 1234." |
| **Bank name** | a National Bank Note or Federal Reserve Bank Note, or a note of no type with a brown seal | A National's bank or a Federal Reserve Bank Note's Reserve Bank ("The Federal Reserve Bank of Chicago"), as written -- PMG's cert page names it, e.g. "The First NB" from "The First NB Adairville Kentucky". Up to 200 characters; Suggest description says it before the town. Inventory search finds a note by it. |
| **Bank town** | a National Bank Note or Federal Reserve Bank Note, or a note of no type with a brown seal | The town and state of a National's bank or a Federal Reserve Bank Note's Reserve Bank, free text such as "Adairville, Kentucky". Up to 100 characters; Suggest description says it after the bank. Inventory search finds a note by it. |
| **Strike type** | not a note | As under *Search and filters (Coins and Currency)*. |
| **Grade** |  | As under *The bulk bar*. |
| **Grade designation** |  | A qualifier the grader adds to the grade, such as DCAM (Deep Cameo) on a proof, RD (Red) on copper, or EPQ (Exceptional Paper Quality) on a note. Only the ones that fit the item's kind are offered. |
| **Grading service** |  | The company that graded and sealed it in a holder ("slab") -- PCGS, NGC, PMG and others. Leave blank for an ungraded ("raw") item. |
| **Bullion form** | not a note | What shape a piece of bullion takes: bar, round and so on. A bar or a round has no face value, so it is recorded here and Denomination is left blank. A new bullion item saved with no form is a Round, shown as filled by a rule; choose its real form here when you know it. A value that is missing can be added here by its name. |
| **Set form** | not a note | What kind of set this is: proof set, mint set, mixed sets and so on. Leave Denomination blank for a set of several face values -- a denomination is one face value. A Coin Set is named with the coin it holds: Kennedy Half Dollar Coin Set. A roll or tube of one coin is not a set: choose Kind Coin and Storage form Roll or Tube. A value that is missing can be added here by its name. A set of notes is not entered here: enter each note as Currency and group them in its Set panel. |
| **Storage form** |  | How the pieces are packed: single, roll, tube, strap and so on. Choosing one with a usual count fills Pieces with it -- 50 for a roll -- unless Pieces already holds a count of its own; change Pieces when this one holds more or fewer. |
| **Country** |  | As under *Search and filters (Coins and Currency)*. |
| **Status** |  | Where the item stands in buying: ordered (bought, not yet arrived), received (in hand), canceled (the order was called off), returned (sent back to the seller), missing (paid for, never arrived) or unknown. Receiving moves an item forward; this is where a status recorded in error is put back, and the change is kept in the item's history. Changing an ordered or missing item to received here records today as the day it arrived. Whether it is held, listed or sold is a separate question. |
| **Variety** | not a note | A die variety or other variant within the date and mint -- a doubled die, an overdate -- as the seller or grader names it. |
| **Serial number** | bullion | The number stamped or printed on this bar, round or Goldback, exactly as it reads, letters and leading zeros included. It tells this piece from every other of its kind, so it is what to give the police or an insurer if the piece is stolen. |
| **Certificate no.** |  | The certification number printed on the holder's label, used to look it up on the grader's site. Separate several with commas. A number added here is recorded as graded by the grading service above. A PMG number typed as ten digits, or an NGC number as nine or ten, is saved with its hyphen, as the grader prints it: 2609646011 becomes 2609646-011. |
| **Review** | a note graded by PMG or PCGS, or a coin by PCGS or NGC | Opens the grader's own page for the certificate in a new tab. For a note, PMG's, which needs the note's grade, or PCGS's banknote page; for a coin, PCGS's coin page, or NGC's, which needs the coin's grade. Shown once the certificate number is in the box. |
| **Population** | a certificate number, or a grading service | For each certificate number in the form, saved or just typed, the grading service's population as its cert page shows it: how many it has graded at this grade, how many higher, and the day you read them. Typing a count dates it today. A saved certificate's row saves on its own, with Save population. A certificate just typed says *Saved with the item*: its counts are recorded right after the item's Save makes the certificate. With a grading service chosen and no certificate number, it asks for the number first. A certificate whose image addresses the PMG or NGC certs import recorded shows **Front** and **Back** under its number: links to the holder's full-size images on the grading service's own image host, each opening in a new tab. |
| **Price guide** | a certificate number | For each certificate number in the form, the grading service's own guide value for the piece, in dollars, as its cert page shows it, and the day you read it. Typing a value dates it today; an amount pasted with its dollar sign and commas is accepted. A saved certificate's row saves on its own, with Save price guide; one just typed is recorded with the item's Save, as its population is. It is for your reference: it does not change the target price or any listing, and buyers never see it. |
| **Catalog numbers** |  | Numbers other catalogs give the item: pick the catalog and type the number as it prints it, such as Criswell NC-125 for a North Carolina bond, or KM 112. Add catalog number adds a row; Remove takes one away; a row left with no number is not saved. A note's Friedberg number is not entered here: it has its own Fr# box. A catalog missing from the list is added on the Lists page, under Catalog, or from the picker. |
| **Fr. number** | a note | The Friedberg catalog number for this type of note, in the form 9901-B: a number for the type and, on a Federal Reserve Note, the Reserve Bank letter. Read it off the slab or holder or a reference, or copy it from a match in your own catalog. |
| **Web press (Friedberg lookup)** | a note | Printed on the Bureau of Engraving and Printing's experimental web press, from a roll of paper, instead of the usual sheet-fed press. Only some $1 notes of series 1988-A, 1993 and 1995 were. The two printings have different Friedberg numbers. Leave it as not known unless you can tell. |
| **Star note (Friedberg lookup)** | a note | A replacement note: its serial carries a star in place of a letter. A star note has its own Friedberg number, ending in * (3007-B*), so the lookup offers only the kind this is. Filled from the note's serial; Not known offers both. |
| **Mule (Friedberg lookup)** | a note | A note printed from a face plate and a back plate made for different series. A mule has its own Friedberg number, with an m (3007-Em), so Yes offers only mules and No leaves them out. Yes when the note carries the Mule attribute; Not known offers both. |
| **Pieces** |  | How many pieces this one entry stands for: 1 for a single coin or note, more for a roll, a set or a lot bought as one. A set that may be sold whole stays one item, with its count here. Split into pieces, below, retires it and makes each piece an item of its own; Take out makes some of them one, as they are used. |
| **Attributes** |  | What makes this piece special beyond its grade: Star Note, Radar, First Strike, CAC and the like. Type in Find to narrow the list, choose one to add it, and use its x to remove it. Only those that fit the item's kind are offered. What the serial number earns -- Star Note, Radar, Binary, Trinary, Ladder, Scattered Ladder and the rest -- is added as the serial is typed, marked "read", before you save; one you remove stays removed. |
| **Serial ZIP** | a serial with a ZIP code | The ZIP codes the serial starts or ends with, where each lies and its Reserve Bank district. One in the note's own district earns District ZIP Serial, which a description names; ZIP Code Serial alone it does not. Add to description writes the ZIP code and its county there. |
| **Set** | a note | A currency set groups notes kept together -- a matched serial set, a sequential run. Each note stays its own item with its own price and label. Start a set with other notes by their item codes, or join the set of another note. Share price divides what notes from one purchase cost together evenly; change a share for a note of better or worse quality. Changes here save at once. |
| **Errors** |  | Printing or minting errors recorded on the item, each with a note of where and how -- an offset's direction, a miscut's size. |
| **An error's details** |  | A note on this error: where and how -- "Back to Front", "left margin", "3 o'clock, 4mm". Clearing it removes only the note; to remove the error, use its Remove button. |
| **Description** |  | Anything else worth keeping about this item: the seller's full description, notes on condition or where it came from. |
| **Rating** |  | Your own words about the piece: its condition, grade and what makes it special. Search reads it, and so do the rules that work out a design series or a note's class, so a word that is wrong here should be corrected here. A buyer never sees it. |
| **Grading** |  | Whether the piece is going to a grading service: Send when it is to go, Sent once it has gone, or Not for grading (blank) when it is not being considered. The Grading report lists every flagged piece, those to send first. A buyer never sees it. |
| **Storage location** |  | As under *The bulk bar*. |
| **Photographs** |  | The item's pictures. Choose a file, drag one onto the box, or paste one with Ctrl+V to add it; say what each one shows (obverse, reverse, slab ...), make one the primary -- the one the shop shows first -- remove one, or move one to another item by its code. Nothing is filed or changed until the form's Save. |
| **Move to item (a photograph)** | moving a photograph | The code of the item this photograph belongs on instead, as CC-000123. Type it and press Find or Enter, then choose the match. The move is made when the item is saved. |
| **Change it anyway** | the item is for sale | The item is offered for sale, as the notice above says. Tick this to make the change all the same; a buyer sees it at once. A sale already made keeps the item as it was sold. |
| **Add to label batch** |  | Puts this item on the list of labels to print next, as last saved. The Labels page prints the batch. An item that is sold or not in the collection is refused. |
| **Delete item...** |  | Removes an item that should never have been entered -- one purchase recorded twice. It asks first. An item with pieces split from it, one that has ever been offered, or one in a sales lot cannot be deleted, and the reason is shown. |

Among the attributes a serial earns, **ZIP Code Serial** means five digits at
its start or end are a US ZIP code; more than half of all serials have one.
**District ZIP Serial** means that ZIP code lies in the note's own Reserve
Bank district -- about one serial in 18 -- and the description names it.
It takes the place of ZIP Code Serial: a note has one or the other, never
both.

**Split into pieces...** turns a lot bought as one item into one item per
piece. Each piece gets its share of the cost.

**Split only when the lot will not be sold whole.** ccweb counts either the
lot or its pieces, never both, and a split can be undone only until a piece is
offered (**Undo split...**, below). While a set
might still sell as a set, leave it one item: record how many coins it holds
in **Pieces**, and offer the set itself. Split it once you have decided to
sell or grade its coins one by one.

After a split:

- **The lot is retired.** It can no longer be offered for sale, and searching
  for its item code finds nothing. Its record is kept, with its purchase and
  what it cost. An offer it was in on its own is ended.
- **Each piece is a new item with a new code**, headed "split from" and the
  lot's code. To find the pieces, search for the lot's order number or its
  seller's item id.
- **A piece copies most of what the lot records**, its kind, metal, weight,
  grade and strike included, so correct the lot before splitting it. The
  pieces of a Set are recorded as sets until their kind is changed.
- **A piece starts with no mint, variety, serial number or certificate**, and
  no series unless one is picked in the dialog. Enter those on each piece.

![Splitting a lot of four coins, with the cost divided equally](images/ui-guide/split_dialog.png)

The split dialog's fields:

| Field | Shown | What it is |
|---|---|---|
| **Pieces** |  | How many items the lot becomes: a row each, below. It starts at the Pieces the lot records. |
| **Divide the cost** |  | Equally gives every item the same share -- nine proof sets, a tube of rounds. By value divides in proportion to a value you give each piece -- face, melt or a price guide -- so a half dollar does not carry the cost of a cent. Shipping is divided the same way. |
| **Description (each row)** |  | What this piece is, in your words: "1980 US Proof Set". Left as it is, the piece keeps the lot's description. The seller's title stays the lot's. |
| **Year (each row)** | not a note | This piece's year. Blank keeps the lot's. |
| **Series (each row)** |  | This piece's design series -- each quarter of a set of designs is its own. Its name is added to the end of the piece's description, so pieces that would read alike can be told apart; another pick replaces it. Blank leaves the piece with no series. |
| **Items (each row)** |  | How many items this row holds, usually 1. A row of 3 takes three shares of the cost and stays one item of 3 pieces. |
| **Value of one (each row)** | dividing by value | What one item of this row is worth, on whatever basis you choose -- the same basis for every row. Only the proportions matter: it divides the lot's cost and is kept on the piece. |

**Undo split...** makes the lot one item again. It is on the lot's page and on
the page of every piece split from it, since a search finds only the pieces.

- The lot returns with its code, purchase and cost, and is counted, found and
  offered again. An offer the split ended stays ended.
- The pieces are deleted. The dialog lists them first, with whatever was
  entered on each since the split: fields, moves, photographs. That goes with
  them, so enter it on the lot, or move the photographs there, before you undo.
- A piece taken out of the lot *before* it was split is left alone.
- It is refused once a piece has been offered for sale, is in a sales lot, is
  no longer in the collection or was detached from the lot. The dialog says which.

| Field | Shown | What it is |
|---|---|---|
| **Discard what was entered on the pieces** | something was entered on a piece | Tick it to give up what the list names. The split is not undone until you do. |

**Take out...** is for a roll or tube used a piece at a time -- copper
rounds spent one by one. It asks how many to take out and makes them one
new item, with their share of the cost and shipping, per piece. The roll
stays the item it was: its code, label and place, holding the rest, and its
History records what it holds and carries now. The new item starts as a
single piece where the roll is kept, and the roll's page lists it among its
pieces. It is offered for any item of more than one piece that is not split,
a piece of a lot included, and takes the saved record, as a split does. At
least one piece always stays: the roll itself is the last one. Whatever is
left can still be split into pieces.

| Field | Shown | What it is |
|---|---|---|
| **How many** |  | How many pieces to take out, as one new item: at least 1, and fewer than the item holds. |

#### Labels

Prints holder labels on sheets of labels from sheetlabels.com: SL597 for
coins, SL564 for notes, sets, tubes and rolls. A run can start at any cell, so a
sheet partly used can be finished. A tube's label leads with its design --
the item's **Variety**, else its series -- as large as it fits, so put the words
that tell it apart first: "F-15 Eagle Air Force". A tube of rounds or bars with
neither leaves that space blank, so you can write the design on the printed
label; entering it in Variety later lists the item under **Needs a new label**.
Which items take a label, and the rules behind the
page, are in [system-administration.md](system-administration.md#holder-labels).

**What to print** is one of three sources:

- **The print batch**: the items you added for the next small run.
- **Not yet labeled**: every item that takes a holder label and has none on
  its holder or waiting to be applied.
- **Needs a new label**: items whose label no longer says what the item does.

Once chosen, a source shows how many labels it prints. Items in the batch that
no longer take a label -- sold since they were added, say -- are named above
the sheets. They do not print, and they stay in the batch until removed.

**Choosing where to start.** Each sheet product the run needs is drawn to
scale, and every cell is a button. Click the first unused label on your
sheet. The cells before it show as used, and the cells the run fills are
shaded. The line under the sheet says where the run ends. A run that needs
further sheets goes onto them, and those always start at cell 1.

**Printing.** **Print** opens the browser's print dialog on the labels alone,
one page per sheet. In it:

- Print at 100%: Scale "Actual size" or 100, never "Fit to page" or "Shrink
  to fit", which moves every label off its cell.
- Turn headers and footers off.
- Leave Margins at Default: the page sets its own, none.

When the dialog closes, the page asks **Did these labels print correctly?**

- **Yes** records every label in the run as printed, with the text on it,
  waiting in **To apply**. It also empties the batch of what printed.
- **No** records nothing, and the run can be printed again from any cell.

**Test pages.** Before the first run on a new printer, or whenever labels
seem to drift, print a test page on plain paper and hold it against a sheet
of labels, up to the light: every cell's outline should sit on a label's
edges.

- **Print a test page**, beside a run, prints that run's layout with every
  cell's outline. It asks nothing afterwards.
- **Test pages**, below the runs, prints an outlined sheet of either product
  -- **Test page: Coin, SL597** or **Test page: Note, set and tube, SL564** -- with
  nothing chosen to print. Each cell holds a sample label numbered from
  900001 (no real item has such a number), showing how large the text
  prints, with a color bar taking each metal and cost color in turn.
- **Color swatches: Coin, SL597** (or Note, set and tube, SL564) prints each bar
  color on an outlined label of its own, named: the metal colors, then the
  cost brackets. Print it on the label stock before relying on the colors,
  and check each can be told from the next. The bar is the item's metal
  above and what one piece cost below; the colors are set in Vocabularies.
- **Printer correction**, under Test pages, is for a printer that prints the
  page a little small, so the top row lands low and the bottom row high --
  or a little large, the other way round. Measure a test page's grid with a
  ruler and enter what the printer printed, **Prints at __% across and __%
  down**. 100 is no correction; 90 to 110 are taken. It is saved as you
  type, for every computer and browser. Print a test page again to check.
  How the figure is worked out:
  [system-administration.md](system-administration.md#holder-labels).

**To apply**, under the sheets, lists the labels printed and not yet on their
holders. There is one list per print and sheet, newest first, with the labels
in the order they are on the sheet. Each label has a tick box, and none starts
ticked, since finding the coins can take days.

- Tick a label once it is on its holder. **Select all** and **Deselect all**,
  above the lists and on each one, tick or clear them together.
- **Applied** records the ticked labels as on their holders.
- **Not used** returns the ticked labels -- spoiled, lost or set aside -- so
  the next run prints them again.
- Unticked labels stay.

For stragglers, the inventory's Label filter on *Printed, not applied* and
the bulk bar's **Mark label applied** do the same as Applied.

**The print batch**, under To apply, lists its items with a **Remove** beside
each. To add an item, type its number in **Item number** and press **Add to
batch**. **Clear the batch** empties it after asking; nothing is recorded as
printed.

![The Labels page: the print batch's sheets, the test pages, the labels printed and waiting to be applied, and the print batch](images/ui-guide/labels.png)

Its fields:

| Field | What it is |
|---|---|
| **What to print** | The print batch: the items you added for the next small run. Not yet labeled: every item that takes a holder label and has none on its holder or waiting in To apply. Needs a new label: items whose label no longer says what the item does. The number is how many labels that choice prints. |
| **To apply** | Labels printed and not yet on their holders, one list per print, newest first, in the order they are on the sheet. Tick each label once it is on its holder -- Select all and Deselect all tick or clear a whole list -- then Applied. Not used returns the ticked labels so the next run prints them again; unticked labels stay here. |
| **Item number** | The number of an item to add to the print batch, as on its label (004521) or with the prefix (CC-004521). Press Add to batch or Enter. Only an item that takes a holder label can be added. |

#### Scan a label

Opens the item a holder label names. Press **Start the camera**, allow the
camera when the browser asks, and point a phone's or laptop's camera at the
label with its number inside the white box. The item opens as soon as two
frames read the same number. A number no item has is said on the page, and
reading goes on. Or type the number, with or without its zeros or the `CC-`,
and press **Open**.

- The picture is read in the browser and never sent anywhere. The reader,
  about 7 MB, is fetched once, in the background after the console opens,
  and then kept by the browser.
- A camera works only on the site's https address (or on the computer the
  console is served from). Elsewhere the page offers only the typed number.
- A found item opens on its Coins or Currency screen. To open it somewhere
  else -- another site's record, say -- set `LABEL_LOOKUP_URL`
  ([settings.md](settings.md#the-shop-and-purchases)) and restart the API.
- Light helps: on a phone that has one, **Light** turns on its flashlight.
- Hold a phone a hand's width or more from the label: where the camera can,
  the page zooms in 2x and keeps focusing, so the label still fills the box
  from there. Closer than the camera can focus, nothing reads.
- A test page's sample labels (900001 on) scan as numbers no item has: a
  quick check that the camera reads the type.

How it works: [label-scan-design.md](specs/label-scan-design.md).

Its one field:

| Field | What it is |
|---|---|
| **Or type the number** | The item's number as its holder label prints it (002427), the whole code (CC-002427), or the number without its leading zeros (2427). Open shows the item as a scanned label would. |

#### Photos

Photographs not yet filed against an item wait here. They usually come from a
bulk import whose file names could not be matched. To file one, enter an item
code, use **Find** to check it, then **Link**.

Here and in the item editor's photographs, clicking a picture opens it
enlarged in a window of its own. **Cancel** or Escape closes that window and
leaves the editor beneath it open.

![Two unattached photographs waiting to be filed](images/ui-guide/photos.png)

Its one field:

| Field | What it is |
|---|---|
| **Item code (each photograph)** | The code of the item this photograph shows, as CC-000123. Type it and press Find or Enter, choose the match, then Link. |

#### PMG certs

Fills notes from the cert pages your own browser saved for a PMG submission:
the `pmg-INVOICE-certs.json` file of
[PMG submission results](pmg-submission-results.md), step 3. Nothing is
fetched from PMG, and nothing is written until **Apply**.

Choose the file, and the page shows what it would change: one row per note
a page matches. A page is matched in one of two ways, in this order:

1. **By certificate:** a note graded by PMG holds the page's certificate,
   typed with its dash (`2609646-019`) or without it.
2. **By serial:** no note holds the certificate, and exactly one note has
   the page's serial, spaces and capitals aside. On a National, PMG prints
   two serials (`B175109 / 23217`); the first, the Treasury's, is the one
   looked for. A serial one digit off is not a match, and neither is a
   serial two notes share. A note graded by another service, or one that
   already holds a certificate, is not matched either, and nor is a note
   whose serial two pages give: a note holds one certificate.

A deleted note matches nothing, nor does a lot split into its pieces. The
pages matched by neither are listed above the table, each with the reason.
Each row shows:

- **Item:** the item code and description, and **For sale** when a listing
  offers it or an unshipped order holds it.
- **Cert:** PMG's certificate and grade. On a note matched by serial, it
  says so, and offers two more changes:
  - **Record PMG cert** (ticked): records the certificate on the note, and
    sets its grading service to PMG when it has none, as the item editor
    would. The note's other changes go only with it: untick it, and the
    row is left alone.
  - **Grade** (unticked): offered when the note has no grade and PMG's is a
    number that is one note grade, with EPQ or PPQ when PMG gives one:
    "30 EPQ" is Very Fine 30, EPQ.

  Under it, **Image addresses**: the addresses of the certificate's
  full-size images on PMG's image host, with **Front** and **Back** links
  that open them in a new tab. Ticked when the certificate holds none -- a
  certificate recorded by an earlier import gains them by choosing the file
  again; unticked, with the ones it holds under it, when they differ; "Images:
  already recorded" when they are the page's. An address on any other host
  is never offered.
- **Population:** PMG's Total Graded, in this grade and higher, ticked, with
  what the certificate records now under it. A page for a note PMG did not
  grade gives none.
- **Bank and town:** on a National Bank Note only, the bank and its town
  read from PMG's Note Description ("The First NB" and "Adairville,
  Kentucky"). Ticked when the note records neither; unticked, with the
  note's own under it, when the two differ; left out when they are already
  the same. A bank may run on past "NB" or "Bank" with "& Trust Co.", "and
  Trust Company" or "Trust Co."; an "of" before the town belongs to
  neither ("The First NB of Fort Smith Arkansas" is "The First NB" in "Fort
  Smith, Arkansas"). A description that does not read as a National's
  bank, town and state offers none: one whose town would hold a word of a
  name ("of", "Bank", "Trust"), or whose bank is only "The Bank" or "The
  National Bank". The charter number is not on PMG's page, so it is never
  filled.

**Apply** writes the ticked changes. The notes are held while it works, so
nothing changes them between the checks and the writes. Each change is
checked again first, and these stop the whole Apply, writing nothing:

- a bank or town, or a certificate's image addresses, changed since the
  preview: choose the file again;
- a change the page could not have sent: two certificates for one note, a
  note that no longer holds its certificate or is not PMG's, an item that
  is not a note, a bank for a note that is not a National, a paper quality
  without its grade, an image address that is not PMG's full-size image
  of that certificate.

A note matched by serial that changed since (deleted, its serial, its
grading service, its grade, or the certificate now on another note) is
left alone and listed with the reason under the result; the rest are
written. A bank change on a note for sale asks first, naming its listing
or order: **Apply anyway** goes ahead, **Leave it** goes back to the
preview. The certificate, grading service,
grade, bank and town are saved as an edit saves them: in the item's
history, with a blank description written from the record. The population
replaces the certificate's, dated **Population as of**; on a note matched
by serial, it goes on the certificate just recorded. The image addresses
go on the certificate the same way; like the population, they are not in
the item's history. Only the addresses are kept: the server never fetches
the images. A line then says how many certificates, grades, populations,
banks and image addresses were written, and on which items.

#### NGC certs

Fills the collection's NGC certificates from the cert-lookup pages your own
browser saved ([NGC cert pages](ngc-cert-pages.md)). Nothing is fetched
from NGC, nothing is written until **Apply**, and no grade is changed.

Choose one or more saved files. Read together, the record of each
certificate read latest is used; a record with no day counts as older
than one with a day. A page matches a certificate an NGC-graded coin
holds, typed with its hyphen (`3803081-010`) or without it. Listed above
the table, each folded until opened: the certificates in the files no
NGC-graded coin holds, the collection's NGC certificates the files do not
name, and the records that held no certificate, with the reason.

Each row shows:

- **Item:** the item code and the certificate, the item's title, NGC's
  description under it, and the file and day the page was read.
- **Grade:** NGC's grade and the one recorded; **Grades differ** when the
  number or the strike (MS, PF) is not the same. A word grade NGC prints
  ("BRILLIANT UNC", "GEM PROOF", "FIRST DAY OF ISSUE") or a reverse
  proof's "RP" is shown and not compared. **Not found at NGC** when NGC
  does not know the certificate: the row offers nothing.
- **Population:** NGC's Total Graded in the grade, and higher when the
  page says, with what the certificate records now under it.
- **Price guide:** NGC's value as printed, its asterisk included, with
  the certificate's own under it.
- **Images:** **Image addresses**, the full-size obverse and reverse on
  NGC's image host, with **Obverse** and **Reverse** links that open them
  in a new tab.

A population or price guide is ticked when the certificate holds none or
holds one read before the page; unticked, both shown, when the one
recorded was read later, has no day, or is another value read the page's
own day (most likely typed by hand); "Already recorded" when it is the
page's. Changing **Undated pages read on** sets the undated rows' ticks
again from that day. The price guide is stored without NGC's asterisk.
**N items hold this certificate** under the item code warns that more
than one item holds the same certificate: almost always a typing slip or
a lot not yet split; each item's own certificate is written. Image
addresses are ticked when the certificate holds none and unticked when it
holds others.

| Field | What it is |
|---|---|
| **Saved cert pages** | One or more files of NGC cert pages your browser saved. Choosing them shows what they would change. |
| **Undated pages read on** | Shown when a page has no day, as an earlier capture saved them: the day its population and price guide are dated. It starts on the day the earliest file holding one was saved, in Eastern time. |

**Apply** writes the ticked readings together, each dated the day its page
was read, onto the certificate; they are not in the item's history. A
population, price guide or image addresses changed since the preview, a
certificate no longer the coin's, or an address that is not NGC's
full-size photograph of that side stops the whole Apply and writes nothing. A
reading already recorded as sent is left alone, so applying the same
files twice writes nothing new. A line then says how many populations,
price guides and image addresses were written, and on which items.

On a phone each row stacks into a card.

Its fields:

| Field | What it is |
|---|---|
| **Saved cert pages** | The pmg-INVOICE-certs.json file the console script saved from your own browser (PMG submission results, step 3). Choosing it shows what it would change; nothing is written until Apply. Nothing is fetched from PMG. |
| **Population as of** | The day the population was read: it starts on the day the file was saved, in Eastern time. Change it if the file was saved later than the pages were read. |
| **Population (each note)** | PMG's Total Graded: how many notes it has graded in this grade, and how many higher. Ticked, it replaces the population recorded on the certificate, dated Population as of. |
| **Bank and town (each note)** | A National Bank Note only: the issuing bank and its town and state, read from PMG's Note Description. Ticked when the note has none; unticked, with the note's own shown under it, when the two differ. Saved as an edit is: in the history, and a blank description is written. |
| **Image addresses (each note)** | The addresses of the certificate's full-size images on PMG's image host, the holder's front and its back, as the cert page links them; Front and Back open them in a new tab. Ticked when the certificate holds none; unticked, with the ones it holds shown under it, when the two differ. Only the addresses are kept, for the item editor to link: the server never fetches the images. |
| **Record PMG cert (a note matched by serial)** | For a note matched by its serial because no note holds this certificate: records PMG's certificate on it, and sets its grading service to PMG when it has none, as the item editor would. Untick to leave the note alone; its other changes need the certificate. |
| **Grade (a note matched by serial)** | PMG's grade as the note grade it names, with EPQ or PPQ when PMG gives one. Offered only to a note matched by serial that has no grade; tick to set it. |

#### Order lookup

Finds a purchase from what you remember of it: part of an order number, a vendor
or a seller, a range of dates, or whether anything is still to arrive. Each
purchase shows its seller, how many items it holds and how many are not yet
received, and its cost; any column sorts. The page says how many purchases
match and what they cost together. An order number opens that purchase on
the Purchases page.

![Order lookup listing every purchase](images/ui-guide/order_lookup.png)

Its fields:

| Field | What it is |
|---|---|
| **Order number, vendor or seller** | Type any part of an order number, a vendor name or a seller name: the list narrows to the purchases that have it. A purchase number (3974 or #3974) finds that one purchase. Capitals do not matter. |
| **Ordered from** | The earliest order date to list, that day included. Leave it empty for no earliest date. A purchase with no order date is listed only while both date boxes are empty. |
| **Ordered to** | The latest order date to list, that day included. Leave it empty for no latest date. |
| **Only purchases with items not yet received** | Tick to list only the purchases still waiting on something: an item marked Ordered, or one marked Missing, which may yet turn up. Untick to list every purchase again. |

### Procurement

#### Purchases

Every item enters the system on a purchase, so its cost always traces to an
order. Start a new one with a vendor. The order number, date, web address,
seller and notes are optional. A purchase with no order number is given one:
`Order-0001` and up.

![Starting a new purchase](images/ui-guide/purchases.png)

To add to a purchase already recorded, choose **Add to an existing purchase**
and pick it from the list:

![Choosing an existing purchase](images/ui-guide/purchase_existing.png)

An open purchase lists its items as Coins and Currency do, a table for each
kind it holds: year, mint, denomination, series, grade and metal for a coin;
serial, Fr#, series, grade and seal for a note; and for both, status, cost
and grading certificates, with the description under each -- the seller's
title where there is none yet. They are in item-code order until a column
heading is clicked to sort by it, and an item's code opens it in the editor.

Under the items is their total: item cost, shipping, tax and what was paid in
all. What was paid in all is the figure Order lookup shows as its Cost.

To change every item at once, press **Change all items...** under the total.
Choose the new status (Returned, for an order sent back whole), the sales tax
(No sales tax charged, or charged at a rate), or both. Items already changed by
hand are no trouble: each ends with what was chosen.

To add an item, use **New item**. A kind and a title make the item and open it
in the editor. **Add another like**, shown whenever the purchase has an item,
starts the next one from what items on the same order usually share. **Clone
this purchase** copies a whole purchase as a repeat order from the same
seller: the same vendor, seller, web address and notes. Its button stays
disabled until the new order number is typed, and the new purchase then
opens, its tax boxes set as the copied items were taxed. **Start another
purchase** returns to the start. The rules behind the page are in
[system-administration.md](system-administration.md#entering-a-purchase).

To receive what arrived:

- When two or more items are still ordered, **Receive all N still ordered**,
  under the table, receives the whole parcel here, in the same dialog as
  Receiving's.
- **Receive these** goes to Receiving for this purchase, to receive line by
  line.

![An open purchase listing its coins and its note as Coins and Currency do, their total, Receive all under them, and the New item form](images/ui-guide/purchase_open.png)

The fields of a purchase and of its New item form:

| Field | Shown | What it is |
|---|---|---|
| **Start a new purchase / Add to an existing purchase** |  | Start a new purchase for a new order; add to an existing one when more items from an order already entered need recording. Every item belongs to exactly one purchase. |
| **Vendor** | a new purchase | Who sold it: the website, auction house, dealer or person. Add a new one if it isn't listed. |
| **Order number** | a new purchase | As under *Search and filters (Coins and Currency)*. |
| **Order date** | a new purchase | The date of the purchase -- when the order was placed or the auction won -- not the date it arrived. Arrival is recorded in Receiving. |
| **Web address** | a new purchase | A link to the listing, auction lot or invoice, so the purchase can be checked later. It appears as "Vendor page" on the order. |
| **Seller** | a new purchase | Who sold it on the marketplace the vendor names -- the eBay seller, the Whatnot shop. Pick one; type their store address, starting https://, to find or add them; type part of their name to narrow the list, Enter picking the one left; or "+ Add a seller..." for a new one with a name and store link -- a web address, or their email address -- and, if wanted, the contact behind it: name, email and phone (country code first). Shown by name, linked to their store, on the order and in Receiving; the contact is kept in Settings > Lists > Sellers. |
| **Notes** | a new purchase | Anything about the purchase as a whole, rather than one item on it. |
| **Filter** | an existing purchase | Type part of an order number, a vendor name or a seller name to shorten the list, or a purchase number (3974 or #3974) to find that one purchase. |
| **Only purchases with items not yet received** | an existing purchase | As under *Order lookup*. |
| **Edit details** | a purchase open | Change this purchase's order number, date, web address, seller or notes. Clear the order number to give it the next generated one (Order-0001, Order-0002, ...). |
| **Tax rate** | a purchase open | The sales tax rate charged on this purchase, as a decimal: 0.0635 for 6.35%. Leave it blank to use the configured default. Every item entered below is stamped with it. |
| **No sales tax charged** | a purchase open | As under *The item editor*. |
| **Tax on shipping** | a purchase open | Whether the tax was charged on shipping as well as on the price. States differ; "As configured" uses the default setting. |
| **Total** | a purchase open | What the purchase's items cost, their shipping and sales tax, and what was paid in all: the same figure Order lookup shows as its Cost. A deleted item is not counted. |
| **Change all items** | a purchase open with items | Sets the status, the sales tax, or both, of every item on this purchase at once: an order returned whole, or one the seller charged no tax on. Each item's change is kept in its History. |
| **Delete purchase** | a purchase open | Removes a purchase that should not be on record, such as a canceled order, and every item on it. It lists the items and asks first. If any item has been offered, split or put in a sales lot, nothing is deleted and the reason is shown. To keep a record of the order instead, set its status with Change all items. |
| **Clone this purchase** | a purchase open | A repeat order from the same seller: type its order number, then Clone this purchase. The purchase and every item on it are copied, dated today, each item with a new code, Ordered, and the same tax. Serial numbers, grading certificates, the listing's web address and the seller's item id are left blank, and descriptions are written again. |
| **New item: Kind** | a purchase open | As under *Search and filters (Coins and Currency)*. |
| **New item: Storage form** | a purchase open | As under *The item editor*. |
| **New item: Seller's title** | a purchase open | As under *The item editor*. |
| **Add item** | a purchase open | Makes the item on this purchase and opens it in the editor, where its details, photographs and description are entered. Close the editor without saving and the item is not kept. |
| **Add another like** | an item on it opened | Starts the next piece from what it shares with the item the button names: the one you last opened on this purchase, or the latest when none was opened. Copied: kind, title, cost, shipping, listing and its item id, status, where it is kept, storage form and pieces, country, denomination, series, set form, grade, grading service, and a note's series, seal, district, class and signatures or a coin's metal, mint, bullion form and strike, and a set's designation, and its sales tax: "No sales tax charged" ticked on it is ticked on the next. A loose piece's designation, serial, certificate, years and description are entered for each piece. |

#### Receive

Records what actually arrived and where it is kept. Only a received item can be
offered for sale.

Find a parcel by its order number, its vendor or seller, or what is in it. By
default the search finds only what has not arrived yet. Searched by an order
number, everything still to come on that purchase is listed, with **Receive
all** above it for the whole parcel:

![Receiving searched by order number: what has not arrived on it, with Receive all above the search](images/ui-guide/receive_found.png)

The search's fields:

| Field | Shown | What it is |
|---|---|---|
| **Search for: Any, Coins or Currency** |  | Any: coins and notes together -- one parcel can hold both. Coins: adds a search by year and mint. Currency: adds a search by series year. The serial number box is there for all three: a note's serial, or a bar's, round's or Goldback's. |
| **Order number** |  | As under *Search and filters (Coins and Currency)*. |
| **Vendor** |  | Only items bought from this vendor -- the website, auction house or dealer the purchase was made at. Part of the name is enough, upper or lower case alike: "apmex" finds apmex.com. |
| **Seller** |  | Only items from this seller -- the account or shop on the vendor's marketplace, such as an eBay seller. Part of the name is enough, upper or lower case alike. |
| **Status** |  | Where the item stands in buying: ordered (bought, not yet arrived), received (in hand), canceled (the order was called off), returned (sent back to the seller), missing (paid for, never arrived) or unknown. "Not yet arrived" means ordered or missing -- a missing parcel sometimes turns up. "Any status" shows everything, which is how to see a whole order including what already came. |
| **Denomination** |  | As under *Search and filters (Coins and Currency)*. |
| **Serial number** |  | As under *Search and filters (Coins and Currency)*. |
| **Ordered since** |  | Only items from orders placed on this date or later -- the order date, not the day it arrives. With no order number to hand, a date a little before the order, a denomination and part of the serial find the item. |
| **Year** | Coins | As under *The bulk bar*. |
| **Mint** | Coins | As under *Search and filters (Coins and Currency)*. |
| **Series year** | Currency | As under *Search and filters (Coins and Currency)*. |

**Receive these** on a purchase opens it already searched for that order:

![Receiving for one order, with Receive all above the search](images/ui-guide/receive_order.png)

Click a line to open it:

1. Confirm the facts that identify the piece: a note's series year and
   letter, denomination, serial and plates (and a National Bank Note's
   charter, bank and town), or a coin's year, mint and denomination. They
   are saved only with Receive.
2. Give the arrival date, storage location, any note and photographs.
3. Choose one of **Receive**, **Missing**, **Returned** or **Canceled**.

The dialog also holds the "Confirm or correct fields" pane and the errors
panel, and for a note the Friedberg lookup. After each receipt the search
runs again, so what arrived drops off the list. The date and location carry
to the next item, so a parcel going into one box needs the box picked only
once.

![Receiving one coin](images/ui-guide/receive_dialog.png)

The fields of the receipt for one item. The first group confirms what the
piece is. **Receive all** shows only Arrived, Storage location, Note and
Photo:

| Field | Shown | What it is |
|---|---|---|
| **Year** | not a note | As under *The item editor*. |
| **Mint** | not a note | As under *Search and filters (Coins and Currency)*. |
| **Series year** | a note | As under *Search and filters (Coins and Currency)*. |
| **Series letter** | a note other than a bearer bond | As under *The item editor*. |
| **Denomination** |  | As under *Search and filters (Coins and Currency)*. |
| **Serial number** | a note | As under *The item editor*. |
| **Face plate** | a note other than a bearer bond | As under *The item editor*. |
| **Back plate** | a note other than a bearer bond | As under *The item editor*. |
| **Charter number** | a National Bank Note | As under *The item editor*. |
| **Bank name** | a National Bank Note or Federal Reserve Bank Note | As under *The item editor*. |
| **Bank town** | a National Bank Note or Federal Reserve Bank Note | As under *The item editor*. |
| **Fr. number** | a note | As under *The item editor*. |
| **Errors** |  | As under *The item editor*. |
| **Arrived** |  | The day the parcel came, today unless you change it. Recorded only when the item is received; the next item you open starts with the same day, since one parcel usually holds several. |
| **Storage location** |  | As under *The bulk bar*. |
| **Note** |  | Anything worth saying about this piece as it arrived: "corner bent", "wrong coin sent". It is kept with the status change in the item's history, and is not carried to the next item, since it describes this one. |
| **Photo** | one item | Pictures of the piece as it arrived: choose files, drag them onto the box, or paste one with Ctrl+V. They are added to the item after the receipt is recorded, and only when one item is being received. |

When the whole parcel came, **Receive all** records every line still ordered in
one step, with one arrival date, location and note. Photographs and the
Friedberg lookup are off there, and lines already received or closed out as
missing are left out. On a purchase opened here it is offered only while two
or more lines are still ordered; with one left, receive that line. It is
offered:

- on the purchase itself;
- on a purchase opened with **Receive these**;
- after a search whose items are all on one purchase -- type its order number
  and press **Find**. There it names that order: "Receive all 3 still ordered
  on 49573".

A search that finds items from two purchases offers nothing. Pick a line, or
open the purchase.

![Receiving all three items on an order](images/ui-guide/receive_all.png)

### Selling

An item is offered once on each platform, and a sale anywhere ends it
everywhere, so it can never be sold twice. The web store and the connected
marketplaces hold an item together, at one price; any other platform holds
it alone.

#### Listings

Every offer, in the web store and elsewhere, with its price, cost, margin,
status and a link to the platform's own page. The item editor's **Offers**
panel shows the same rows for one item, ended ones included. A web store
listing with a discount shows it under its price, with where the sale
stands: **On sale until Dec 31**, **Scheduled from Jan 2** or **Sale
ended**. The rules
behind offering are in
[system-administration.md](system-administration.md#selling).

- **Edit** changes the wording or price, a web store listing's sale, or
  whether a store listing accepts buyers' offers.
- **End** withdraws the offer, after confirming, naming the listing, item and
  platform. The rest of the item's listings stay for sale.
- **End everywhere** withdraws every listing of the item, the marketplaces'
  included.
- **Retry** is on a listing whose **Sync** says pending or failed: it sends
  what the marketplace has not taken.
- **Record sale...** enters a sale made on a hand-managed platform. It is
  not offered for the store or a connected marketplace: ccweb records those.

![Listings across the web store, eBay and an auction house, first rows](images/ui-guide/listings_1.png)

![Listings across the web store, eBay and an auction house, last rows](images/ui-guide/listings_2.png)

The filters above the list, and the fields of **Edit**:

| Field | Shown | What it is |
|---|---|---|
| **Platform** | the filters | Shows only the offers on one platform, or on all of them. |
| **Format** | the filters | Shows only fixed-price offers, or only auction listings, or both. |
| **Status** | the filters | On offer shows what is active or paused: a paused store listing is one set aside while the item is offered elsewhere. Active, Paused and Ended show only that status; All, including ended, shows every offer ever made. |
| **Price** | Edit | What it is offered for, as an amount like 189.00; on an auction, the starting bid. A change shows at once where the offer is listed in the web store. An item on the store and connected marketplaces has one price: changing it here changes it on all of them. On a hand-managed platform, change it there too. |
| **Sync** | the list | For a listing ccweb sends to a marketplace: ok, pending (waiting to be sent) or failed, with the marketplace's reason. Blank for the store and hand-managed platforms. |
| **Buy It Now** | Edit, an auction | An auction's Buy It Now: the price at which a buyer can end it at once. Above the starting bid; empty for an auction by bidding only. Offered only on a platform marked Supports Buy It Now. |
| **Minimum offer** | Edit, a fixed-price listing | The lowest offer you will accept on a fixed-price listing, below its price -- which may be set high to invite offers. Empty when no offer floor is set. |
| **Discount price** | Edit, a fixed-price listing in the web store | A sale price in the web store: above zero, below the price, and above any minimum offer. The store sells at it from Sale starts to Sale ends and at the price on other days, showing the price struck through beside it. Empty when there is no sale; empty it to take a sale off. |
| **Sale starts** | Edit, a fixed-price listing in the web store | The sale's first day, in the shop's own time zone. Empty: on sale now. Needs a discount price. |
| **Sale ends** | Edit, a fixed-price listing in the web store | The sale's last day, included, in the shop's own time zone; not before it starts. Empty: on sale until the discount is taken off. Needs a discount price. |
| **Accepts offers** | Edit, a fixed-price web store listing of one item | Lets buyers make an offer below the price, from Make an offer on the listing's page. An offer at or above the minimum offer is accepted at once; any other waits for your answer on the Offers page. Turn it off and no new offers come; those already open run their course. Never on a lot, an auction or another platform. |
| **Title** | Edit | What a buyer sees it called. |
| **Description** | Edit | The wording that goes with the title. It may be left empty. |
| **Listing number** | Edit | The platform's own number for this listing, where it has one: the eBay item number, the lot number on an auction site. Leave it empty if there is none. |

To make an offer, use **Offer for sale...** in the Coins or Currency bulk bar or
in the item editor. Choose a platform and format, then give each item a price,
title and description. As you type, the dialog shows cost, estimated fees, net
and margin. **Fill blank prices** prices the empty rows for the margin you ask
for.

![The offer dialog](images/ui-guide/offer_dialog.png)

The offer dialog's fields:

| Field | What it is |
|---|---|
| **Platform** | Where these are offered. Where a marketplace is connected, tick the web store and each connected platform to offer on all of them at one price, or choose one other platform alone. Offering on a hand-managed platform pauses the item's store listing: it comes back if this offer ends unsold, and ends with it if the item sells. A connected marketplace does not pause it. |
| **Price (an item already for sale)** | The price it already has, shown and not asked for: every listing of an item has one price. Change it on the Listings page. |
| **Suggested price** | The item's target value / the price divisor (`MARKET_PRICE_DIVISOR`, 0.85 unless set otherwise), to the cent, beside what you keep on each chosen platform after its recorded fees. |
| **Format** | Fixed price, or Auction for a listing sold by bidding. The bidding is run where it is listed, never here. One format for everything in this window. |
| **Margin after fees, %** | The share of the price to be left once the platform's recorded fees and the cost are taken out, as a percentage. Fill blank prices sets each empty price to the lowest that leaves it. A price already typed is not touched, and one with no cost recorded is left blank. |
| **Price (each row)** | What it is offered for. On an auction, the starting bid. Beside it are the platform's recorded fees on that price, what is left after them, and the margin over cost. |
| **Buy It Now (each row)** | An auction's Buy It Now: the price at which a buyer can end it at once. Above the starting bid; empty for an auction by bidding only. Offered only on a platform marked Supports Buy It Now. |
| **Minimum offer (each row)** | The lowest offer you will accept on a fixed-price listing, below its price -- which may be set high to invite offers. Empty when no offer floor is set. |
| **Discount price (each row)** | A fixed-price offer in the web store only: a sale price, above zero, below the price and above any minimum offer. Empty when there is no sale. |
| **Sale starts**, **Sale ends** | A fixed-price offer in the web store only: the sale's first and last days, both included, in the shop's own time zone, for every row given a discount price. Either may be empty: no start is on sale now, no end is until the discount is taken off. A different run of days for one listing is set with its Edit. |
| **Accepts offers** | A fixed-price offer in the web store only, never a lot: one choice for everything in this window. Lets buyers make an offer below the price, from Make an offer on the listing's page. An offer at or above the minimum offer is accepted at once; any other waits for your answer on the Offers page. |
| **Title (each row)** | What a buyer sees it called. An item starts with a title written from its record, not the seller's wording from the purchase; a lot starts with its own. Change it here before offering. Where a chosen marketplace limits a title's length (eBay 80 characters, Etsy 140), the count is under the box; a longer title is marked and not sent, and **Use:** puts in a shorter one written from the item's record. |
| **Description (each row)** | The wording that goes with the title. It starts as the description on record, and may be left empty. |
| **Listing number (each row)** | The platform's own number for this listing, where it has one. Leave it empty if there is none yet. |

Recording an outside sale takes the price, the buyer, the platform's order
number and the fees it actually charged, and shows gross, fees, net and
margin. It ends the listing:

![Recording a sale made on eBay](images/ui-guide/record_sale.png)

Its fields:

| Field | What it is |
|---|---|
| **Sale price** | What the buyer paid for it, as an amount like 189.00, before the platform's fees: the fees go in the table below, and the net is worked out from both. |
| **Buyer username** | The name the platform shows for the buyer: their eBay username, their Whatnot handle. A buyer already recorded on this platform under that name, in any capitals, is the same customer; a new name becomes a new one. Leave it blank if the platform does not name the buyer. |
| **Order number** | The platform's own order or transaction number for this sale, to find it in their records. It is kept with the order. |
| **Fees (each kind)** | What the platform actually charged on this sale, one line per kind of fee, from its statement or invoice. Leave a kind blank if it was not charged. These are what the sale records; the default fees on the Platforms page are only for estimating a price. |

#### Lots

A sales lot is a group of items sold as one thing -- not a lot bought as one
([project-purpose.md](project-purpose.md#three-meanings-of-lot-kept-apart)).
The rules are in [system-administration.md](system-administration.md#sales-lots).

To make a lot, select the items on Coins or Currency and choose **Group into
lot...**: start a new lot with a title, or add to one still assembling. They
appear here to be worded and offered. Each assembling lot shows its items
with their cost and value, and the group's running cost basis and value,
saying how many items are **Not yet valued**; each item has **Remove**, and
the lot **Edit lot...**, **Discard...** and **Offer for sale...**.
Offering freezes the lot. **Offer elsewhere too...** adds a platform to a lot
already on sale, at its price. Ending its last offer dissolves it, and
**Re-offer as a lot** starts it again.

![An assembling lot, and the lots already offered, sold or dissolved, first rows](images/ui-guide/lots_1.png)

![An assembling lot, and the lots already offered, sold or dissolved, last rows](images/ui-guide/lots_2.png)

**New lot...** asks for a title and a description; **Edit lot...** also for
what the lot is sold by:

![Editing a lot: its price, sales description and photographs](images/ui-guide/lot_dialog.png)

| Field | What it is |
|---|---|
| **Title** | What the lot is called: the Lots page lists it by this, and its offer starts from it. |
| **Description** | The wording for the lot as a whole -- what it holds, why it goes together. Its offer starts from it, and it may be left empty. |
| **Price** | What you mean to ask for the whole lot. Its offer starts from it. What its pieces cost together is shown below. |
| **Year made** | For a marketplace that asks, as Etsy does. Blank uses the newest of the pieces' own years, when every piece has one. |
| **Sales description** | Formatted text for buyers, edited as an item's is. The store shows it, eBay gets it formatted without its links, and Etsy gets it as plain text. |
| **Photographs of the lot** | What buyers see, the main one first. Tick any of the pieces' own under **From its pieces**, and add others for the lot alone; **Make main**, **Earlier** and **Take off** arrange them. A marketplace is sent the first ten. |

#### Auctions

The platform runs the bidding; this page runs everything around it. An auction
moves from draft to scheduled, then to closed and settled. Between scheduled
and closed it may, optionally, be consigned at an auction house. The rules
are in [system-administration.md](system-administration.md#auctions).

![The list of auctions](images/ui-guide/auctions.png)

While the auction is a draft, **Add lot...** puts in a sales lot or a single
item, and lot numbers and reserves can be edited:

![A draft auction with two lots](images/ui-guide/auction_draft.png)

The fields of **New auction...**, **Add lot...**, the lot table, **Mark consigned...** and **Cancel...**:

| Field | Shown | What it is |
|---|---|---|
| **Platform** | New auction | Where the auction is run: an auction house, a live-auction site, or a marketplace for a single timed auction. The web store runs no auction, and a retired platform is not offered. Platforms are added on the Platforms page. |
| **Title** | New auction | The auction's name, as the platform gives it. The list of auctions and every question about this one name it by this. |
| **Sale number** | New auction | The house's or platform's own number for the sale, to find it in their catalog and statements. Leave it empty if there is none yet. |
| **Starts** | New auction | When bidding opens, written year-month-day hour:minute with the hour out of 24: 2026-11-20 18:00. It may be left empty. It is a record only: the platform opens and closes the bidding, never this page. |
| **Ends** | New auction | When bidding closes, written as Starts is. It may be left empty. Close the auction here once the sale has actually happened. |
| **Notes** | New auction | Anything about the auction as a whole, kept with it here. |
| **Single item / Assembled lot** | Add lot | What this lot sells: one item on its own, found by its code, or a sales lot still being assembled -- one grouped on Coins or Currency with Group into lot. The lot number, reserve and starting bid are the same either way. |
| **Lot number** | Add lot, the lot table | The number the house or platform gives this lot in the sale: 1042, or 12A. Each lot in an auction has its own. It can be changed until the auction closes. |
| **Item code** | Add lot, a single item | The code on the item, as CC-000123, to sell it on its own as a lot of one. It is looked up when the lot is added; a code no coin or note has is refused. |
| **Lot** | Add lot, an assembled lot | A sales lot still being assembled, to sell all its items together. A lot already offered somewhere is not listed. |
| **Reserve** | Add lot, the lot table | The lowest price agreed for this lot, if there is one. It is kept here as a record and shown when settling; the platform holds the sale to it. It can be changed until the auction closes. |
| **Starting bid** | Add lot | Where bidding opens, if the platform asks for one. It may be left empty. |
| **Consigned on** | Mark consigned, an auction house | The day the items went to the auction house. They are recorded as at the house from then on, until they are sold or come back. |
| **Return items to** | Cancel or Remove, once consigned | Where the items are put away now they are back from the auction house. Asked for because the auction was consigned: the items left the premises, and something must say where they are now. |

Each picker of where returned items go lists the storage locations and
offers "+ Add a location..." for one not yet recorded.

Once the auction is closed, enter each lot's result, hammer price and buyer.
**Settle** then makes one order per buyer. Unsold lots come back:

![A settled auction: one lot sold, one unsold](images/ui-guide/auction_settled.png)

The settlement grid, shown once the auction is closed:

| Field | What it is |
|---|---|
| **Result (each lot)** | How the lot ended: Sold, Unsold, or Withdrawn before the sale. A lot left on Choose a result stops the settlement, and its row says so. Unsold and withdrawn items go back on hand. |
| **Hammer price (each lot)** | The winning bid, as an amount like 189.00, before the buyer's premium and the house's fees. Only for a lot marked Sold. |
| **Buyer (each lot)** | The winning bidder as the platform names them. Lots with the same buyer, in any capitals, become one order. At an auction house a blank buyer is its undisclosed buyer, for a house that does not say who bought. Only for a lot marked Sold. |
| **Fees (each buyer)** | What the platform charged on this buyer's order, one box per kind of fee, from its statement. Leave a kind blank if it was not charged. Each buyer of a sold lot has a table of their own. |
| **Return unsold and withdrawn items to** | Where the lots that did not sell are put away when they come back from the house. Needed before settling when the auction was consigned and any lot is unsold or withdrawn. |

#### Sales

Every order, whatever its source, newest first: when it was placed, the
customer and who entered it when that was someone else, its lines at the
price paid, its total and status. An order paid through PayPal also says what
it was paid with. Money moves here only through **Refund**, on a PayPal
payment; every other order is settled outside the system. What canceling,
refunding and revising do is in
[system-administration.md](system-administration.md#sales).

Change an order's status from its row. It goes through pending, paid, packed,
shipped and delivered, or canceled and refunded. An order PayPal took the
money for is not offered Paid or Refunded: PayPal's own word sets those, and
a refund is made with **Refund**. **Edit** revises an order that is still
pending or paid.

**Payment**, on an order PayPal has been paid for, shows what was paid and
with what, each refund (made here or on PayPal) and each dispute. **Refund**
there gives money back to the buyer through PayPal: all that is left, or an
amount typed in. It asks first, naming the amount, and cannot be undone from
here. An order flagged **Needs attention** (a dispute, a refund made on
PayPal, a payment that came after the order was canceled) shows the reason
in a banner there; **Mark handled** clears the flag. The order's **History**
records each payment, refund, dispute and flag in plain words.

![The Sales page](images/ui-guide/sales.png)

**New order** places an order on a customer's behalf, for a sale in person or by
telephone:

![Placing an order for a customer](images/ui-guide/sales_new.png)

The fields of the Sales page and of an order, new or edited:

| Field | Shown | What it is |
|---|---|---|
| **Show** | the list | Shows only the orders in one status, or every order. |
| **Needs attention** | the list | Shows only the orders PayPal or the shop has flagged for a look: a dispute, a refund made on PayPal, a payment that came after the order was canceled. Mark handled in the order's Payment clears the flag. |
| **Status (each row)** | the list | Where the order stands: Pending, Paid, Packed, Shipped, Delivered, or Canceled or Refunded. Choosing one saves it at once. Canceling or refunding an order not yet shipped puts its items back on sale; a canceled order cannot be moved on. A status the order cannot take says why when chosen. An order paid through PayPal is not offered Paid or Refunded. |
| **Refund amount** | an order's Payment | How much to give back to the buyer through PayPal, as an amount like 25.00. It starts as all that is left to refund. A refund cannot be undone here. |
| **Find customer** | an order | Type part of a name or email address to shorten the Customer list beside it. |
| **Customer** | an order | Who the order is for: a customer already on record, or a shop account that has not ordered yet ("account, no orders yet"), which becomes a customer when the order is saved. |
| **Quantity (each line)** | an order | How many of this listing the order takes, no more than are available. Saving moves the stock by the difference. |
| **Unit price (each line)** | an order | What the customer pays for each, as an amount like 189.00. It starts at the listing price, shown below the box when this differs. Changing the total of a paid order flags a payment adjustment. |
| **Find item** | an order | Words to find something in the web store that is in stock. Press Search, then Add beside the one wanted; it joins the order at its listing price. |
| **Subtotal, Shipping, Sales tax and Total** | an order's editor and History, any status | What the order was charged when last saved: the items, shipping, and sales tax added to them. Insurance has its own line when the items are worth enough to need it: USPS insurance over $100, Registered Mail over $2,200. Saving a changed item list works them out again. Shipping and tax are charged when the customer has a US shipping address on file, and not when there is none. An order recorded from another platform has neither. |
| **Ship to** | an order's editor and History, any status | Where the customer asked for the order to be sent. An order with no address is charged no shipping or tax. |
| **Notes** | an order | Anything about the order: how it was taken, what was agreed. |

**History** shows who placed and changed an order:

![An order's history](images/ui-guide/sales_history.png)

#### Messages

Each buyer with a shop account has one conversation with the shop. **Messages**
lists them, the ones with unread messages first, then the rest newest first:
the customer, their email, when the last message came, the start of it, and how
many are unread (0 where none). A phone shows each as a card. Choose a
customer to open the conversation.

A conversation shows the thread, oldest first, each message with who wrote it
and when, and the listing or order it is about as a link. **Show earlier
messages** appears above a long thread. Opening it marks the buyer's
messages read, and so does replying. A message is shown as typed, never as
markup. The buyer is mailed that you wrote, not what you wrote; the mail
goes to the buyer's login email, and only when it is confirmed.

**Messages**, beside a customer on the People page's Customers tab, opens
their conversation, starting it if there is none. It is offered only for a
customer with a shop login.

**Block messages**, at the top of a conversation, stops that buyer sending
messages. They can still read, and you can still write to them; **Unblock
messages** undoes it. The setting `SHOP_MESSAGES_PER_DAY` limits how many messages a buyer may send in a day
([settings.md](settings.md)); you are not limited.

The fields of a conversation:

| Field | Shown | What it is |
|---|---|---|
| **Your reply** | a conversation | Plain text, up to 4000 characters; it is shown to the buyer as typed, never as markup. The buyer is told by email that you wrote, not what you wrote. You may write to a buyer you have blocked. |

A message may be about a buyer's offer, shown as **Offer #12** above its
text, a link to that offer on the Offers page in the console.

#### Offers

Buyers' offers on store listings that accept them, and your answers. Each
row is one negotiation: the item, the buyer, every amount put forward oldest
first with the total it would charge (the item, shipping and sales tax), how
it stands, and what you may do. An offer waiting on you runs out 48 hours
after the buyer's last step; a counter you make runs out 48 hours after it.
A phone shows each row as a card.

- **Accept for $X** places the order at the agreed price and charges the
  buyer's default payment method $X at once, the total shown on the button.
  If the charge is refused the order waits, unpaid, for the buyer to pay
  within 48 hours, and you are mailed either way. When the item has no
  stock left, the other open offers on it are declined.
- **Decline** ends the offer.
- **Counter** asks for an amount: above the buyer's last offer and below
  your own last counter. The buyer is mailed and has 48 hours to accept,
  decline or counter in turn.
- **Message the buyer** opens their conversation with this offer named.
- An accepted offer links to its order on Sales.

An offer at or above the listing's minimum offer is accepted without you.
The Offers panel of the item editor links to the offers on one listing here;
a message about an offer links to that one offer, ended or not. A buyer you
have blocked cannot make, counter or accept offers, but may still withdraw or
decline one.

The fields of the page:

| Field | Shown | What it is |
|---|---|---|
| **Show** | the filter | Open shows the offers still waiting on an answer, from you or the buyer, the soonest to run out first. Ended shows those accepted, declined, withdrawn or run out. All shows both, open ones first. |
| **Your counter** | a counter | The price you would take instead, like 90.00: above the buyer's last offer and below your own last counter. The buyer is mailed, and has 48 hours to accept it, decline it or counter. Nothing is charged until an amount is accepted. |

#### Marketplaces

The platforms ccweb lists on and reads sales from (administrators only; Selling
menu). Make the platform on the Platforms page first, add it here, connect it,
make its choices, then turn it on. ccweb connects to Etsy and eBay; for any other
platform, record its listings and sales by hand. The rules are in
[system-administration.md](system-administration.md#connecting-a-marketplace).

| Field | What it is |
|---|---|
| **Platform**, **Add marketplace** | Adds a platform from the Platforms page as a marketplace. Only one whose code or name is Etsy or eBay is offered; while there is none for one of them, the page says to make it first. It must hold no active listing. Not shown once every such platform is added. |
| **Connect** (**Connect again**) | Goes to the marketplace to approve ccweb's access, then returns here and says whether it worked. Works only over `https`. |
| **Check now** | Looks for new orders at once, sends what is waiting, and says what it recorded and flagged. |
| **Enabled** | Off stops listing and the order check without forgetting the sign-in. While listings ccweb sent are still for sale there, Off is refused and says how many; **Turn off anyway** turns it off regardless. |
| **Shipping profile**, **Return policy**, **Processing profile** (Etsy) | The shop's own, chosen by name from what Etsy offers. A listing is refused until each is chosen. |
| **Shipping policy**, **Return policy**, **Payment policy** (eBay) | Your eBay business policies, chosen by name. A listing is refused until each is chosen. |
| **Ships from ZIP code** (eBay) | The five-digit ZIP code items are mailed from; eBay shows the area and works out delivery from it. |
| **Category by Type** | One box for each Type (Coin, Currency, Bullion and so on): type two letters or more, such as coins or paper money, and pick from the marketplace's categories that match. A listing goes into its item's Type category; an item whose Type has none is refused before it is offered. Turning the marketplace on needs at least one. |
| **Sales lots** | The category for a sales lot whose pieces do not all fit one finer category below. Left blank, a lot of one Type uses that Type, and a mixed lot is not sent. |
| **Finer categories** | A category for one group within a Type: a coin series, a note type or a bullion metal. Pick which at **A category of its own for**, then the series, note type or metal, and search for its category as above. An item in that group is filed there; everything else uses its Type's. **Remove** takes a group off. |
| **Save choices** | Keeps every choice above and the category for each Type and group; says so beside the button, or that nothing has changed. |
| **Needs attention** | Orders ccweb could not record without you: already sold elsewhere, refused because a store order came first, cancelled after it was recorded, or naming several listings. Cancel or settle it on the marketplace, then dismiss it. |

#### Platforms

Where items are sold: each platform's kind, the purchase source of the same
name, your account there, its listing link, its default fees and, under them,
what it takes (Buy It Now, Offers). Those fees
are only for estimating a price. The software comes with none, so enter them
from your own account, with the date you read them. A purchase source not
yet recorded is added from its picker's "+ Add a vendor...". The rules are in
[system-administration.md](system-administration.md#sales-platforms).

![The Platforms page](images/ui-guide/platforms.png)

The fields of **Add platform** and **Edit**:

| Field | Shown | What it is |
|---|---|---|
| **Name** |  | The platform as it is shown everywhere in the console: eBay, Whatnot, Heritage. |
| **Code** | adding | A short lower-case name the system keeps for the platform, as ebay or heritage. It is set when the platform is added and cannot be changed. |
| **Kind** | not the web store | How the platform sells: a marketplace (fixed-price listings, or a single timed auction), a live-auction site, or an auction house, which holds the items while they are consigned to it. A sale recorded from a marketplace or live auction starts as paid; one from an auction house as delivered, since the house ships it. |
| **Purchase source** |  | The vendor of the same name, where items are also bought there, so eBay is one partner whether buying or selling. Each vendor can be linked to one platform. Leave it as (none) if nothing is bought there. |
| **Account** |  | Your own username or seller id on the platform. |
| **Listing link** |  | The address of a listing on this platform, with {external_id} where the listing number goes: https://www.ebay.com/itm/{external_id}. An example link is shown below the form as you type. |
| **Commission %** |  | The platform's usual commission or final-value fee, as a percentage of the price: 13.25. Used only to estimate fees when pricing an offer. |
| **Processing %** |  | The payment-processing fee as a percentage of the price, if the platform charges one apart from its commission. Used only to estimate fees. |
| **Processing $ per sale** |  | A fixed amount charged on every sale, as 0.30. Used only to estimate fees. |
| **Fee $ per listing** |  | What it costs to list one item, whether it sells or not. Used only to estimate fees. |
| **Fees as of** |  | The day you read these fees from your account. Terms change, so the Platforms page shows the date beside them. |
| **Notes** |  | Anything about the platform or the account there. |
| **Supports Buy It Now** | not the web store | Tick when this platform's auctions can carry a Buy It Now price, as eBay's can. Only then is a Buy It Now price asked for. |
| **Supports Make an offer** | not the web store | Tick when buyers can make an offer on this platform, as on eBay. A note of the platform's terms only: it changes nothing about how ccweb lists. |
| **Retired** | editing, not the web store | Tick when nothing more will be sold here. A retired platform is not offered for new offers or auctions; everything sold there stays on record. A platform is never deleted. |

#### Spot prices

The price of a troy ounce of each metal and when it was recorded, the fine
ounces held, and what they melt for. The metal with the most fine ounces held
is first, and those with none held are last, so the prices that matter are
at the top; a retired metal stays while any of it is held. To record a price,
type it in the metal's **New price** box and press **Record** or Enter. An
empty box, or something that is not a price, says what to type and records
nothing. A price is never edited: a new one becomes the current one, and the
old one is kept. What counts as held, and how melt value is worked out, are
in [system-administration.md](system-administration.md#spot-prices).

![Spot prices with holdings and melt value](images/ui-guide/spot_prices.png)

Its one field:

| Field | What it is |
|---|---|
| **New price (each metal)** | What a troy ounce of this metal is quoted at today, in dollars: 31.50, or 0.2875 for copper. Record makes it the price from now on and keeps the one before; a price typed wrong is put right by recording another. |

### Reports

Reports answer questions about the whole collection. They only read; they
change nothing. Choose one from the list on the left, which is grouped as
Collection, Data quality, Purchasing and receiving, Selling and Money.

![The Reports page before a report is chosen, first rows](images/ui-guide/reports_1.png)

![The Reports page before a report is chosen, last rows](images/ui-guide/reports_2.png)

Set any parameters and press **Run**; pressed again on an unchanged form, it
runs the report again, and the time beside it ("Ran ...") is when the answer
on screen was run. The help band explains Run, Export workbook and Print
while the pointer is over them. A linked cell opens the items it counts. The
rules for parameters and links, the list of every report, and running them
from the command line are in
[system-administration.md](system-administration.md#reports).

- **Export workbook** downloads the same result as an `.xlsx`: the report's
  title and the parameters it ran with above the table (an empty From or To
  reads "any"), a totals row below in bold, then any notes.
- **Print** prints the report as shown, the same rows, sort and parameters.
  The menu, help band and parameter form are hidden on paper, and a heading
  printed only on paper names the report, its parameters in words, when it
  ran and its row count. The header row repeats on every page, a row is
  never split across pages, and a report of more than six columns prints
  landscape. Nothing is carried by color alone: an overdue row reads
  "Overdue" in its own cell.

![Holdings: what the collection is made of, first rows](images/ui-guide/report_cb_holdings_1.png)

![Holdings: what the collection is made of, last rows](images/ui-guide/report_cb_holdings_2.png)

The parameters and controls, each report showing only its own:

| Field | Shown | What it is |
|---|---|---|
| **The list of reports** |  | Every report, by what it is about, in order of name within each group. Choose one to run it with its usual settings; the address then names it, so it can be bookmarked or reopened. |
| **Status** | reports of what is held | Which items to count by where they stand in buying: received (in hand) by default, or ordered (bought, not yet arrived), canceled (the order was called off), returned (sent back to the seller), missing (paid for, never arrived), unknown -- or all of them. |
| **Disposition** | reports of what is held | Which items to count by where they are in selling: held (still owned) by default, or listed, sold, shipped, delivered, returned by the buyer -- or all. |
| **Denomination** | Matching serial numbers | Whether matching notes must be of the same denomination: any, so a $1 and a $5 of one serial are a set, or must match. |
| **Letters** | Matching serial numbers | Whether the letters before and after the digits count: ignore, so B00003333A matches F00003333C on the digits alone, or must match. |
| **Star notes** | Matching serial numbers | Whether a star note matches the note without the star, the star standing where a letter would, or only another star note. |
| **Show** | Series to review | Which rows to list: all of them, or one kind of case only. |
| **From** | reports over a period | Counts from this date on. Left empty, there is no start -- everything up to To. |
| **To** | reports over a period | Counts up to this date. Left empty, there is no end -- everything from From on. |
| **Period** | Sales tax paid, Spending | How the dates are grouped into rows: by month, quarter or year, with a subtotal after each. Sales tax paid offers month or year only. |
| **Vendor** | Received items | One vendor's name exactly as the Received report shows it -- "No purchase" for items recorded with none -- or all for every vendor. |
| **Overdue after (days)** | Not yet arrived | How many days after its order date a purchase still waiting to arrive is marked Overdue. 21 unless changed. |
| **Run** |  | Runs the report with these settings and puts them in the address. The answer is from the database as it is now. |
| **Export workbook** | after a run | Saves this report, with the same settings, as an Excel workbook: its title and settings above the table, totals below, money as numbers. |
| **Print** | after a run | Prints the report as shown -- same rows, same order -- without the menu, this band or the settings. A wide report prints landscape. |
| **A column heading** | after a run | Click a column's name to sort by it, again to reverse, and a third time to return to the report's own order. |
| **A result row** | after a run | A linked value opens the page behind that row: the items it counts, or the purchase to receive. A linked item code opens that item to edit, over the report. A linked percentage opens the items missing that field. |

Some of the reports worth knowing first:

**Precious metal** gives ounces, cost and melt value at the latest spot price.

![The Precious metal report](images/ui-guide/report_cb_metal.png)

**Open issues** counts every data-quality check across coins and currency.

![The Open issues report, first rows](images/ui-guide/report_dq_issues_1.png)

![The Open issues report, last rows](images/ui-guide/report_dq_issues_2.png)

**Possible errors** lists tubes, rolls and lots that may have been entered
twice, and items recorded as one piece whose text says several. They are
questions, not errors: check the pieces in hand, then delete the extra item or
correct the count. Under it, **Order totals against eBay** takes the purchase
history files the eBay Purchase History Downloader extension saves, and lists
every order whose items cost more or less here than eBay charged. The files are
not kept.

**Not yet arrived** lists purchases still waiting, oldest first, and marks the
overdue ones.

![The Not yet arrived report](images/ui-guide/report_pr_outstanding.png)

**Ready to sell** counts the items in hand and not offered, and how many have a
photograph, a grade or weight, a location and a cost.

![The Ready to sell report](images/ui-guide/report_sl_ready.png)

**Sales** gives orders, gross, fees, net, cost basis and gain by month and platform. Gross is the items' prices; net adds the shipping charged and takes off the fees and any money refunded to the buyer. Sales tax is never counted.

![The Sales report](images/ui-guide/report_sl_sales.png)

### Settings

#### People

**Accounts** are the people who can sign in, as a manager or a customer. An
account is deactivated here, which can be undone. **Customer record** goes to
the person's row under Customers, made if there was none. The rules for roles, passwords and
the last manager are in
[system-administration.md](system-administration.md#accounts).

**Customers** are the people who have bought, with their contact details and
addresses. They include buyers recorded from other platforms.

- **Download data** saves one file with everything held about the customer, to
  send to someone who asks for a copy.
- **Delete data** deletes the customer and their sign-in at their request, after
  a question. It cannot be undone. Their orders stay, with the name and address
  for the tax records until each order is old enough. It is refused while an
  order is unfinished or a payment is in dispute. The row then reads *data
  deleted* for as long as an order keeps the name.

A buyer does both for themselves on the shop's Account page, under *Your data*.

![People: accounts](images/ui-guide/people.png)

![People: customers](images/ui-guide/people_customers.png)

The fields of both tabs:

| Field | Shown | What it is |
|---|---|---|
| **Email** | New account | The address the person signs in with. Two accounts cannot share one. |
| **Name** | New account | The person's name, shown with the account. |
| **Role** | New account, each account | What the account may do. A customer signs in to the shop only. A manager also signs in to this console and sees costs. The last manager cannot be made a customer. A change in the table is saved as it is made. |
| **Initial password** | New account | At least 8 characters: what the person first signs in with. |
| **New password** | Set password | At least 8 characters; press Set or Enter to save it. The account is signed out everywhere it was signed in, and signs in again with this. |
| **Name** | a customer being edited | The customer as the Sales page and their orders show them. |
| **Email** | a customer being edited | The customer's email address. |
| **Phone** | a customer being edited | Country code first, then the number: +1 for the United States, so +1 212 555 0100. It is kept whole, so it can be dialed from anywhere. |
| **Address line 1** | New address | The street address, or a post office box. |
| **Line 2** | New address | An apartment, suite or floor, if there is one. |
| **City** | New address | The city or town. |
| **State / region** | New address | The state, province or region, as NY. |
| **Postal code** | New address | The ZIP or postal code. |
| **Country** | New address | The two-letter country code: US, CA, GB. Saving adds this as the shipping address; the one before is retired and kept, not overwritten. |

#### Vocabularies

The values the pickers offer: grades, denominations, series, storage forms and
the rest. Choose a vocabulary, from a list in alphabetical order, to add a
value, or to give one another name. That other name is an alias, which search
and the pickers then recognize. The ⋮ menu on a row renames, retires, merges
or edits it. What each of those does to the records is in
[system-administration.md](system-administration.md#reference-vocabularies).

A value can also be added while entering an item: every descriptive
vocabulary's picker opens with "+ Add a new value...", under "--". An arrow
key on a closed picker steps over it to the next value, so its form opens
only when chosen from the open list. Choosing it puts the cursor in the label
box; Escape cancels the form and leaves the editor open.

![The storage form vocabulary with a row's menu open, first rows](images/ui-guide/vocab_storage_form_1.png)

![The storage form vocabulary with a row's menu open, last rows](images/ui-guide/vocab_storage_form_2.png)

Its fields and a row's actions:

| Field | Shown | What it is |
|---|---|---|
| **Vocabulary** |  | Which list to work on: the values a picker offers for one field -- grades, mints, denominations, series and the rest. |
| **Find** |  | Narrows the list to values whose label, code or other name contains what is typed. |
| **Add a value...** | the vocabulary takes new values | Adds a value to this list, so the pickers offer it. Not offered for a list the application acts on value by value, such as statuses. |
| **Label** | adding | What people read in a picker and on an item. It can be reworded later without changing anything recorded. |
| **Position** | an ordered vocabulary | Where the value sits in a list kept in a meaningful order: a number between its neighbors' positions, shown in the Position column. Lower comes first. |
| **Code** | adding | What records and saved searches store for the value. It never changes once set. Leave it empty and one is worked out from the label, or for a denomination from its currency, kind and face value. |
| **Rename** | a row's menu | Changes the label only. The code stays, so every item that holds the value shows the new wording at once. |
| **Retire** | a row's menu | Stops the pickers offering the value. Every item that already holds it keeps it. A value the application looks up by its code cannot be retired. |
| **Restore** | a retired row's menu | Offers a retired value in the pickers again. |
| **Merge into...** | a row's menu | Moves every item holding this value to another one, makes its names other names for that one, and removes it. What would move is shown first; it cannot be undone. |
| **Edit details...** | a vocabulary with columns of its own | Changes what this list records about the value beyond its label: which items a series is offered for, its years, a mint's mark. Every item that holds the value is affected at once, and the code stays as it is. |
| **New alias** |  | Other names people use for the value, which search and the pickers also recognize: Mercury for the Winged Liberty Head dime. Click a struck-through name to bring it back. |

#### Lists

The lists you keep yourself. **Friedberg numbers** starts empty, because
publishers' numbering is not shipped with the software
([reference-data.md](reference-data.md)).

![Lists: Friedberg numbers, empty](images/ui-guide/lists.png)

The other lists:

- **Sellers** are the accounts purchases were bought from.
- **Vendors** are where purchases were made.
- **Storage locations** are where items are kept, with how many are in each.

![Lists: sellers](images/ui-guide/lists_sellers.png)

![Lists: vendors](images/ui-guide/lists_vendors.png)

![Lists: storage locations](images/ui-guide/lists_locations.png)

Each list shows how many records use each row, and has a **Search** box.
**Add** opens a form for a new row, **Edit** changes one in place, and
**Delete** is offered only for a row nothing uses
([system-administration.md](system-administration.md#lists-friedberg-numbers-sellers-vendors-storage-locations)).
The fields appear when a row is added or edited:

| Field | Shown | What it is |
|---|---|---|
| **Search** | every list | Type part of any column to shorten the list. Clear it to see every row. |
| **Number** | Friedberg numbers | A Friedberg number in the form 9901-B: the type and, on a Federal Reserve Note, the Reserve Bank letter. A variety's letter or sub-number follows the digits (1613N, 1613sub18). A 1929 National Bank Note's Type 1 or Type 2 takes the place of a district, as PMG writes it (1801-1, 1801-2). It is checked as one typed in Receiving. A number can be added here ahead of the note that will use it. |
| **Description** | Friedberg numbers | Your own words for the type, to tell it apart in the list. It may be left empty. |
| **Name** | Sellers | The seller as purchases and Receiving show them: their store or username. |
| **Store link** | Sellers | The address of their store or profile page, as ebay.com/str/... ; a link without https:// is taken as one with it. |
| **Contact** | Sellers | The person behind the account, if known. |
| **Contact email** | Sellers | The contact's email address, if known. |
| **Contact phone** | Sellers | Country code first, then the number: +1 212 555 0100. Leave just the country code if there is no number. |
| **Name** | Vendors | Where purchases are made: the website, auction house, dealer or person, as the New purchase form lists it. |
| **Link** | Vendors | The vendor's website, if it has one; https:// is added if left off. |
| **Kind** | Vendors | What sort of source it is: a marketplace, an auction, a mint, a dealer or a private seller. |
| **Kind** | Storage locations | What sort of place: a safe deposit box, a safe, at home, in transit. The places at an auction house and the place for sold items are made by the system and not offered. |
| **Institution** | Storage locations | Who holds it, for a box at a bank: the bank and branch. |
| **Identifier** | Storage locations | The box or container number. Kind, institution and identifier together name one place. |
| **Notes** | Storage locations | Anything about the place: where the key is, what shelf. |

## The shop

The shop is a separate application for customers, at the site's root. It never
shows costs or where an item came from. The setting `SHOP_OPEN=false` closes it
to the public ([settings.md](settings.md)).

The catalog shows what is offered in the web store, with search and a filter by
type. An item that has sold has a **SOLD** band across its picture and no
**Add to cart**; **Hide sold items** leaves sold items out:

![The shop's catalog, first rows](images/ui-guide/shop_catalog_1.png)

![The shop's catalog, last rows](images/ui-guide/shop_catalog_2.png)

An item's page is headed by the item's store title, or its description where
it has none ([the item editor](#the-item-editor)), or by the listing's own
title when Listings gives it one. Under the photograph, price and stock comes
the listing's own description, where it says something other than the
heading, then the item's sales description, the formatted text written in
the item editor, then its details. A lot's page shows the listing's description, and
each coin in it with its own sales description. Under them:

- **Buy now** puts the item in the cart, unless it is there already, and
  opens the cart to check out.
- **Add to cart** adds one and stays on the page.
- **Copy URL** copies the page's address, to come back to it later, and says
  "Copied". Where the browser does not allow copying, it shows the address
  to copy by hand.

A sold item has a **SOLD** band across its picture, and no Buy now or Add to
cart.

![An item's page in the shop](images/ui-guide/shop_detail.png)

The cart holds what a customer means to buy. Where the shop takes payments
through PayPal, the cart shows the subtotal, shipping, insurance when the items
are worth enough to need it, sales tax and total, then
PayPal's buttons (PayPal, and Venmo where PayPal offers it) and card fields.
Paying places the order and takes the money, and the customer lands on
**Orders** with "Paid. Thank you." A payment PayPal holds as pending says so
instead and is mailed when it clears. A card can be kept for next time with
**Save this card for next time**, beside the card fields. Closing PayPal's
window, or a failed payment, cancels the unpaid order and returns its stock.
Where the shop takes no payments, **Place order** records the order and payment
is arranged outside the system.

![The shop's cart, where the shop takes no payments](images/ui-guide/shop_cart.png)

**Account**, where the shop takes payments, lists the customer's saved payment
methods with **Default**, **Make default** and **Remove** (which asks first),
and **Add a payment method**, which saves a PayPal account or a card without a
purchase. Venmo cannot be saved from there.

**Orders** lists the signed-in customer's own orders and their status; a paid
order says "Paid by" the card or account used:

![A customer's orders](images/ui-guide/shop_orders.png)

An order that an accepted offer placed, when the saved payment method could
not be charged, says "Your accepted offer is waiting for payment. Pay by
(a date and time), or the order is canceled." **Pay now** opens PayPal's
buttons and card fields there, as at checkout; nothing is asked of PayPal
before it is pressed. Paid, it reads "Paid. Thank you." Unpaid by then, the
order is canceled and its stock returned. While the shop's own charge of the
saved method still awaits PayPal, the order says instead "PayPal has not yet
confirmed the charge for your accepted offer.", with no Pay now.

**Make an offer**, on the page of an item the seller takes offers on, is
shown only while the shop takes payments. Signed out, the link reads **Sign
in to make an offer** and brings the customer back to the item. Signed in,
the button opens a box: it lists what the account still needs (a confirmed
email, phone, a US shipping address) or asks for a default payment method,
each with a link to Account; otherwise it takes an amount in dollars, below
the price. Once the amount sits still, the box shows the item, shipping,
sales tax and **Total if accepted**, worked out for the shipping address,
and **Send offer** sends exactly that total. Nothing is charged when it is
sent. If the seller's minimum is met the offer is accepted at once and the
order placed; if the charge did not go through, the box says payment is
needed from Orders within 48 hours (with the deadline), or that PayPal has
not yet confirmed the charge; otherwise the customer is told the seller will answer by
email. A customer with an open offer on the item is shown "You have an open
offer on this item" with a link instead.

**Offers**, in the shop's menu once signed in, shows each of the customer's
negotiations as a card, open ones first and then the newest: the item as a
link, each amount put forward oldest first ("You offered", "Seller
countered") with when, and a status of Open, Accepted, Declined, Expired or
Withdrawn, with the reason an ended one gives. An open offer says how it
stands:

| Card state | What it shows |
|---|---|
| Waiting for the seller | "Waiting for the seller, who has N h to answer", and **Withdraw**. |
| Waiting for the customer (the seller countered) | "Answer within N h", then **Accept for $X** (the total, charged to the default payment method with the order), **Decline**, and **Counter**, which asks for an amount above the customer's last and below the seller's, with the same total shown as when offering. |
| Accepted | A link to the order, which says to pay there if it asks. |
| Declined, Expired, Withdrawn | The reason, and nothing to do. |

Every card has **Message the seller**, which opens Messages with the offer
named. A step not answered in 48 hours ends the offer as Expired, and the
page shows it so before anything ends it. A customer the seller has blocked
can withdraw or decline an offer, but not make, counter or accept one.

**Messages**, in the shop's menu once signed in, is the customer's one
conversation with the seller. It shows the thread, oldest first, the seller's
messages marked as the seller's, and the number of the seller's unread
messages beside its link. Opening the page marks them read. **Show earlier
messages** appears above a long thread. The box takes plain text up to 4,000
characters and counts them; **Send** is off while it is empty or over. A
customer must have confirmed their email address to send, and is told so
where the box would be; one the seller has blocked can read but not write,
and is told that too. A customer may send a limited number a day; past it,
the page says how many ([system-administration.md](system-administration.md#messages)).

**Contact us**, in the shop's menu, gives the shop's email address as a mail
link and its phone number as a call link, each where the installation sets
it (`VITE_SHOP_EMAIL`, `VITE_SHOP_PHONE` in [settings.md](settings.md)), and
points a question about an item to **Ask a question** on its page.

**About**, at the bottom of every page and at `/about`, says who the shop is,
how it describes what it sells and how to reach it. It is shown while the
shop is closed too. Its wording is in `frontend/src/store/pages/About.jsx`,
for an installation to make its own.

**Privacy**, at the bottom of every page and at `/privacy`, says what the
shop keeps about a buyer, why, who else handles it, and how to ask for a
copy or a deletion. It is shown while the shop is closed too. Its wording is
in `frontend/src/store/pages/Privacy.jsx`; it changes with what the shop
stores, and an installation with other practices edits it.

**Ask a question**, on the page of an item for sale, opens Messages with
that item named,
and **Message the seller**, on an order in Orders, opens it with that order
named. **Remove** beside "About" sends the message without naming it. The
seller is mailed that a message came, not its text.

Customers sign in or register here. An account made by registering in the shop
is always a customer. Both pages have a **Show password** box under the
password, to check what was typed.

![The shop's sign-in page](images/ui-guide/shop_login.png)

![The shop's registration page](images/ui-guide/shop_register.png)

The shop rearranges itself to fit a phone:

![The catalog at phone width](images/ui-guide/shop_phone.png)
