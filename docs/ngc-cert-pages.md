# NGC cert pages: from NGC's cert lookup to the collection

NGC's cert-lookup page for a coin gives its description and grade, the NGC
price guide value, how many coins NGC has graded in that grade and higher,
and links to the holder's photographs. The console's **NGC certs** page
copies these onto the certificates of the collection's NGC-graded coins.

ccweb never asks NGC for anything. Your own browser saves the pages, and the
console reads only the file you choose
([reference-data.md](reference-data.md)). The price guide value is for your
reference only: buyers never see it.

## 1. Save the cert pages (browser)

Save the cert-lookup page of each NGC-graded coin into one file, with the
console script you paste into your browser on NGC's site. The result is the
saved file from NGC's cert pages, a JSON file of one record per certificate.
Each record says the day it was read, and whether NGC found the
certificate.

NGC limits how many lookups one visitor can make. A page refused for that
reason holds no certificate, and the import skips it. Save the refused
certificates again later, into a new file. An earlier capture saved in the
older format also works: it gives no day, and you give one when you import
it.

## 2. Preview the files (console)

1. In the console, open **Inventory > NGC certs**.
2. Under **Saved cert pages**, choose the file. To combine runs, choose
   several files at once. When two records name the same certificate, the
   one read latest is used, and a record without a day counts as older.
3. Read the preview. Above the table:
   - certificates in the files that no NGC-graded coin holds, for example a
     coin recorded under another service or with a mistyped number;
   - the collection's NGC certificates that the files do not name: these
     still need a page saved;
   - records that held no certificate, such as refused pages, each with the
     reason.

   Each row of the table is one certificate:
   - **Item:** the item code, its title, and NGC's description below them,
     so you can check that this is the right coin.
   - **Grade:** NGC's grade and the recorded grade. **Grades differ** marks
     a mismatch. The import never changes a grade: correct it in the item
     editor if NGC is right. When NGC prints a word grade, such as
     "BRILLIANT UNC" or "GEM PROOF", nothing is compared.
   - **Population**, **Price guide**: NGC's reading. It is ticked when the
     certificate holds none, or holds one read before the page's day. It
     starts unticked, with both shown, when the recorded reading is later,
     has no day, or is another value read the same day: most likely one
     you typed. "Already recorded" means nothing would change. The price
     guide is stored without NGC's asterisk.
   - **N items hold this certificate:** more than one item holds the same
     number, almost always a typing slip or a lot not yet split. Correct
     it in the item editor.
   - **Images:** the addresses of the full-size obverse and reverse
     photographs, ticked when the certificate holds none.
   - **Not found at NGC:** NGC does not know the certificate. Check the
     number on the holder.
4. If any page has no day, check **Undated pages read on**. It starts on
   the day the file was saved.

## 3. Apply (console)

Press **Apply**. The ticked readings are written together, each dated the
day its page was read. If a population, price guide or the image addresses
changed since the preview, nothing is written: choose the files again.
Applying the same files again writes nothing new.

The fields are described in [ui-guide.md](ui-guide.md#ngc-certs), and the
design in [specs/ngc-certs-import-design.md](specs/ngc-certs-import-design.md).
