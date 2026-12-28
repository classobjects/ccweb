// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * What each inventory view shows and filters on.
 *
 * Separated from the components because five modules import it -- the
 * inventory page, which hands a view to the table and the filter panel, the
 * filter panel, the search hook, the other view's matches, and a purchase's
 * own item list (`PurchaseItems`) -- and a specification imported in five
 * places should not live inside any one of them.
 *
 * An item takes three lines. `columns` are pairs: the first field of each
 * on the item's first line, the second -- where there is one -- on the line
 * under it, each with its own title and sort in a header of two lines.
 * What is read first leads: the code, the serial, the year. `detail` is the
 * third line, across the columns: the description is long and read rather
 * than compared, so it takes no column.
 *
 * `searchExamples` are the "Search tips" under the search box, and each one
 * runs when clicked. The box has no field syntax: one term, matched anywhere
 * in the title, description, rating, item code, or the purchase's order
 * number or seller's name, ignoring case -- plus any item whose series,
 * strike, designation, mint, note type or attribute is called that, by name
 * or alias (app.aliases). Each example is chosen for what it teaches. The one most
 * worth showing is that several words are a single phrase in order:
 * "1921 morgan" finds items that "morgan 1921" does not.
 */

/**
 * Accelerators every view shares. Each view's own filters carry their letter
 * as the last element of their spec entry, chosen to avoid these; the test
 * checks each view as a whole for repeats and for D, E and F, which the
 * browsers keep for the address bar and menus. Year from and Year to match
 * the item editor's Y and O, so a key means the same thing in both places.
 */
//: What a typed box takes to ask whether its field has a value at all
//: rather than to find text in it; the API reads the same two words.
export const PRESENCE_WORDS = [
  ['(any)', 'has a value'],
  ['(empty)', 'is empty'],
]

export const SHARED_KEYS = {
  search: 's',
  tips: 'h',
  yearFrom: 'y',
  yearTo: 'o',
  clear: 'c',
}

//: The seller's own id for the listing an item was bought from -- eBay's item
//: number -- matched in part, on both views. It has no letter: every letter
//: of its label that the browser leaves free is another field's on one view
//: or the other.
const SELLERS_ITEM_ID = [
  "Seller's item id",
  'sellers_item_id',
  'eBay item number',
  null,
]

//: The number of the purchase an item arrived on, from the seller's receipt
//: or packing slip, matched in part, on both views. No letter, for the
//: reason the seller's item id has none.
const ORDER_NUMBER = ['Order number', 'order_number', '114-4452-X, or 4452', null]
//: The seller an item was bought from -- the account or shop on the
//: vendor's marketplace, such as an eBay seller -- matched in part, on both
//: views. No letter, for the reason the seller's item id has none.
const SELLER = ['Seller', 'seller', 'all or part of the name', null]
//: Any catalog number an item carries (Criswell NC-125, KM 112), with its
//: catalog or not. No accelerator: every letter of the label is taken.
const CATALOG_NUMBER = [
  'Catalog number',
  'catalog_number',
  'Criswell NC-125, or NC125',
  null,
]

//: An item-number range, both ends included, either one alone open on
//: the other side: how a run of labels is chosen. No letter, for the
//: reason the seller's item id has none.
const ITEM_FROM = ['From item', 'item_from', 'first number, as 004521', null]
const ITEM_TO = ['To item', 'item_to', 'last number', null]

//: What an item carries rather than what it is: a recorded error (off
//: center, miscut) and an attribute (Star Note, Radar, First Strike). On
//: both views, each offering only the values some matching item has. No
//: letter, for the reason the seller's item id has none.
const CARRIED = [
  ['Error', 'error_type', 'error_type', null],
  ['Attribute', 'attribute', 'attribute', null],
]

export const COIN_VIEW = {
  view: 'coins',
  title: 'Coins',
  columns: [
    [
      ['Code', 'item_code', 'mono'],
      ['Status', 'status'],
    ],
    [
      ['Year', 'year_start'],
      // By name, not mark (owner): a refiner such as Valcambi strikes no
      // mark, and P or W reads as a code. The description keeps 1881-S.
      ['Mint', 'mint'],
    ],
    [
      ['Denomination', 'denomination_label'],
      ['Series', 'series_label'],
    ],
    [
      ['Grade', 'grade'],
      ['Kind', 'item_kind'],
    ],
    [
      // Kept narrow (owner): a long metal scrolls, so the order and
      // certificate have the room.
      ['Metal', 'metal', 'narrow'],
      ['Fine ozt', 'fine_weight_ozt', 'narrow'],
    ],
    [
      ['Cost', 'total_cost', 'money'],
      ['Qty', 'piece_count'],
    ],
    [
      ['Order', 'order_number', 'order'],
      ['Certificate', 'certificates', 'mono'],
    ],
  ],
  detail: 'description',
  searchPlaceholder:
    'Search title, description, rating, item code, order number or a series, strike or mint name, e.g. mercury (tips below)',
  searchExamples: [
    // Found mostly through the series nickname, not the listing text.
    [
      'mercury',
      'a series name or nickname: finds Winged Liberty Head dimes even where the listing never says "Mercury"',
    ],
    // The mint's name is searched because most listings give only the mint
    // mark.
    ['denver', 'a mint, strike or designation by name or alias: proof, deep cameo, PR'],
    [
      '1921 morgan',
      'several words are one phrase, in that order: "morgan 1921" finds nothing',
    ],
    ['morgan%1921', '% matches anything in between, so the words can be apart'],
    ['19_5', '_ matches exactly one character: 1905, 1915 ... 1995'],
    ['ms65', 'text is matched as written: "ms65" and "ms-65" find different items'],
    ['cc-0012', 'part of an item code'],
  ],
  // The last element of each filter is its Alt+letter accelerator. FilterPanel
  // uses SHARED_KEYS, above, for the ones common to both views (search, tips,
  // clear, years); FilterPanel.test.jsx checks every view for repeats, for D/E/F,
  // and that each letter appears in its label so it can be underlined.
  // Grade is typed, not picked: 55 is exactly 55, 55+ exactly 55+, 55% both;
  // BU is 60-62, BU+ 63-64, BU++ 65-66 and BU% all three; MS65 and PR69+
  // name the strike too (app.grades.search_term). Not matched anywhere in
  // the value like the other text filters -- a term is a range of grades.
  // The order the search fields are drawn in, as on the currency view:
  // item code and serial first (owner's request), then what describes a
  // coin, then where it stands, then the bookkeeping.
  fieldOrder: [
    'item_code',
    'serial_number',
    'year_min',
    'year_max',
    'country',
    'denomination',
    'series',
    'mint',
    'strike_type',
    'kind',
    'metal',
    'catalog_number',
    'grade',
    'attribute',
    'error_type',
    'status',
    'disposition',
    'label',
    'sellers_item_id',
    'order_number',
    'seller',
    'item_from',
    'item_to',
  ],
  textFilters: [
    ['Item code', 'item_code', 'CC-000123', 'i'],
    ITEM_FROM,
    ITEM_TO,
    SELLERS_ITEM_ID,
    ORDER_NUMBER,
    SELLER,
    CATALOG_NUMBER,
    ['Grade', 'grade', 'a grade, or a range like BU%', 'g'],
    // A bar's, round's or Goldback's own; no coin holds one.
    ['Serial number', 'serial_number', "all or part of a bar's serial", 'b'],
  ],
  facetFilters: [
    ['Denomination', 'denomination', 'denomination', 'm'],
    ['Series', 'series', 'series', 'r'],
    ['Kind', 'kind', 'item_kind', 'k'],
    ['Metal', 'metal', 'metal', 'l'],
    ['Strike type', 'strike_type', 'strike_type', 'p'],
    ['Mint', 'mint', 'mint', 't'],
    ['Country', 'country', 'country', 'u'],
    // A, not U as on the currency view: Country can only take U here.
    ['Status', 'status', 'status', 'a'],
    ['Disposition', 'disposition', 'disposition', 'n'],
    ...CARRIED,
  ],
  // Named diagnostics. The code is the contract, appears in bookmarked URLs,
  // and is what the chip's label is derived from; the explanation on its
  // tooltip comes from the API's `issue_descriptions`, so a check's reasoning
  // -- why bullion is excluded, what "malformed" means here -- is written
  // once on the server rather than copied into this file and left to drift.
  issueChecks: [
    'no_year',
    'no_country',
    'no_grade',
    'no_denomination',
    'no_weight_bullion',
    'mixed_marker',
    'zero_cost',
    'kind_unknown',
    'repeated_identity',
    'repeated_lot',
    'count_in_text',
  ],
}

export const CURRENCY_VIEW = {
  view: 'currency',
  title: 'Currency',
  columns: [
    [
      ['Code', 'item_code', 'mono'],
      ['Status', 'status'],
    ],
    [
      ['Serial', 'serial_number', 'mono'],
      // The Friedberg number, or for a note with none (an obsolete note,
      // a bond) its first other catalog number: Criswell NC-125.
      ['Fr# / catalog', 'catalog_ref'],
    ],
    [
      ['Series', 'series_designation'],
      ['Series name', 'series_label'],
    ],
    [
      ['Denomination', 'denomination_label'],
      // The label, because a note grade's code (`N64`) is not what anyone reads.
      ['Grade', 'grade_label'],
    ],
    [
      // The label, as the editor shows it ("Blue Seal"), not the code.
      ['Seal color', 'seal_color_label'],
      ['Reserve Bank', 'fed_district_letter'],
    ],
    [['Cost', 'total_cost', 'money']],
    [
      ['Order', 'order_number', 'order'],
      ['Certificate', 'certificates', 'mono'],
    ],
  ],
  detail: 'description',
  // Series names match here too, once app.series_classify has assigned the
  // note designs (Funnyback, Barr Note, Hawaii, North Africa), and so do note
  // classes and serial features by name or alias. A note's series year is
  // its own dropdown.
  searchPlaceholder:
    'Search title, description, rating, item code or order number, e.g. funny%back (tips below)',
  searchExamples: [
    // The word lives only in the Rating text, spelled "Funnyback" and
    // "Funny Back"; % is what finds both.
    ['funny%back', 'the rating is searched too, and % bridges its two spellings'],
    ['silver certificate', 'several words are one phrase, in that order'],
    ['1957%silver', '% matches anything in between, so the words can be apart'],
    // More notes carry the serial feature than listings say it.
    ['fancy', 'a fancy serial, whether the listing says so or the note records it'],
    ['error', 'listings that describe an error note'],
    [
      'star',
      'star notes, by listing or by the recorded feature; the Serial number box searches the serial',
    ],
    ['cc-0070', 'part of an item code'],
  ],
  // The order the search fields are drawn in: item code and serial first,
  // the most searched (owner's request), then what describes a note, then
  // where it stands, then the bookkeeping. FilterPanel's `fieldsInOrder`.
  fieldOrder: [
    'item_code',
    'serial_number',
    'denomination',
    'series_year',
    'series',
    'note_type',
    'seal_color',
    'fed_district',
    'catalog_number',
    'cert_number',
    'grade',
    'attribute',
    'error_type',
    'status',
    'disposition',
    'label',
    'sellers_item_id',
    'order_number',
    'seller',
    'item_from',
    'item_to',
    'year_min',
    'year_max',
  ],
  textFilters: [
    ['Serial number', 'serial_number', 'B1234567_  (_ = one char, % = any)', 'b'],
    ['Certificate', 'cert_number', '2609646-023, dash optional', 't'],
    ['Item code', 'item_code', 'CC-000123', 'i'],
    ITEM_FROM,
    ITEM_TO,
    SELLERS_ITEM_ID,
    ORDER_NUMBER,
    SELLER,
    CATALOG_NUMBER,
    // Typed, as on the coin view: 64, 64%, UNC, UNC%.
    ['Grade', 'grade', 'a grade, or a range like UNC%', 'g'],
  ],
  facetFilters: [
    ['Denomination', 'denomination', 'denomination', 'm'],
    ['Series', 'series', 'series', 'r'],
    ['Note type', 'note_type', 'note_type', 'p'],
    ['Seal color', 'seal_color', 'seal_color', 'l'],
    ['Reserve Bank', 'fed_district', 'fed_district_letter', 'v'],
    // A is the only free letter in "Series year", so Status takes U here.
    ['Series year', 'series_year', 'series_year', 'a'],
    ['Status', 'status', 'status', 'u'],
    ['Disposition', 'disposition', 'disposition', 'n'],
    ...CARRIED,
  ],
  // Named diagnostics. The code is the contract, appears in bookmarked URLs,
  // and is what the chip's label is derived from; the explanation on its
  // tooltip comes from the API's `issue_descriptions`, so a check's reasoning
  // -- why bullion is excluded, what "malformed" means here -- is written
  // once on the server rather than copied into this file and left to drift.
  // kind_unknown is not offered here: CURRENCY_VIEW's own filter requires
  // k.code = 'currency', so an item of kind 'unknown' can never appear in
  // this view for the check to find. COIN_VIEW is everything that is not
  // currency, which is where that check actually lives.
  issueChecks: [
    'no_year',
    'no_country',
    'no_grade',
    'no_denomination',
    'mixed_marker',
    'zero_cost',
    'repeated_identity',
    'repeated_lot',
    'count_in_text',
    'star_mismatch',
    'malformed_serial',
    'near_duplicate_serial',
  ],
}

export const PAGE_SIZE = 50
