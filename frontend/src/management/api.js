// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
/**
 * The console's API calls, kept out of the shop's bundle.
 *
 * `shared/api.js` is a single object literal, so nothing tree-shakes out of
 * it: every path written there is downloaded by every anonymous visitor to
 * the shop. A list of `/api/inventory/...`, `/api/users/...` and
 * `/api/customers/...` endpoints is a map of the owner's tooling -- the same
 * information the stylesheet split removed, and removed for the same reason.
 *
 * This is not the access control. `require_admin` on the backend is, and it
 * guards every one of these endpoints but two: the public list of
 * vocabularies, and the order list, which answers a customer with their own
 * orders. That holds whether or not the path is guessable. Keeping the map
 * out of the shop is defense in depth.
 *
 * Exported as `api` spreading the shared object, so a console page imports one
 * `api` and calls shop and console methods alike without knowing which is
 * which. The split is a bundling concern, not something callers should think
 * about.
 */
import { api as shared, send, withQuery } from '../shared/api'

export const api = {
  ...shared,

  // No catalog writes: the shop's catalog is filled by offering an item the
  // business already owns (`docs/specs/selling-design.md`).

  // The vocabularies there are, for the Vocabularies page's picker. Signed
  // in: asked anonymously, the server lists only the shop's.
  listReferenceTables: () => send('/api/reference'),
  renameReferenceValue: (table, code, payload) =>
    send(`/api/reference/${table}/${encodeURIComponent(code)}`, {
      method: 'PATCH',
      body: payload,
    }),
  // dryRun: say what would move, change nothing. acknowledgeForSale: the
  // operator has seen the preview's for-sale items and confirmed the merge
  // should move them anyway.
  mergeReferenceValue: (
    table,
    code,
    into,
    dryRun,
    { acknowledgeForSale = false } = {},
  ) =>
    send(`/api/reference/${table}/${encodeURIComponent(code)}/merge`, {
      method: 'POST',
      body: { into, dry_run: dryRun, acknowledge_for_sale: acknowledgeForSale },
    }),
  addReferenceAlias: (table, code, alias) =>
    send(`/api/reference/${table}/${encodeURIComponent(code)}/aliases`, {
      method: 'POST',
      body: { alias },
    }),
  removeReferenceAlias: (table, code, alias) =>
    send(
      withQuery(`/api/reference/${table}/${encodeURIComponent(code)}/aliases`, {
        alias,
      }),
      {
        method: 'DELETE',
      },
    ),

  // inventory
  // An unticked filter box asks for nothing, so `false` is left out too.
  searchInventory: (view, params = {}) =>
    send(withQuery(`/api/inventory/${view}/search`, params, { dropFalse: true })),
  // An item entered on the wrong purchase, put on the right one: a split
  // lot moves whole. See move_item in app/routers/inventory.py.
  moveItem: (itemId, purchaseOrderId, version) =>
    send(`/api/inventory/${itemId}/move`, {
      method: 'POST',
      body: { purchase_order_id: purchaseOrderId, version },
    }),
  splitItem: (itemId, payload) =>
    send(`/api/inventory/${itemId}/split`, { method: 'POST', body: payload }),
  // A split lot made one item again; the first says what that deletes.
  previewUndoSplit: (itemId) => send(`/api/inventory/${itemId}/undo-split`),
  undoSplit: (itemId, payload) =>
    send(`/api/inventory/${itemId}/undo-split`, { method: 'POST', body: payload }),
  // Pieces out of a roll as they are used; the roll stays an item.
  takeOut: (itemId, payload) =>
    send(`/api/inventory/${itemId}/take-out`, { method: 'POST', body: payload }),
  getInventoryItem: (id) => send(`/api/inventory/${id}`),
  // This row should never have existed: an item entered and not kept.
  deleteInventoryItem: (id) => send(`/api/inventory/${id}`, { method: 'DELETE' }),
  // Every sale of an item, each with the item as it was sold.
  getItemSales: (id) => send(`/api/inventory/${id}/sales`),
  // Everything logged about an item, newest first: edits, status, location.
  getItemHistory: (id) => send(`/api/inventory/${id}/history`),
  // A description of the item as the editor shows it: `changes` as Save would
  // send them, `errors` the panel's whole set (omitted: the saved ones).
  // Writes nothing.
  suggestDescriptionFromScreen: (id, body) =>
    send(`/api/inventory/${id}/suggested-description`, { method: 'POST', body }),
  // The item as Save would leave it with `changes`: what the facts typed so
  // far decide, by the rules Save applies. Writes nothing.
  previewItem: (id, body) =>
    send(`/api/inventory/${id}/preview`, { method: 'POST', body }),
  updateInventoryItem: (id, payload) =>
    send(`/api/inventory/${id}`, { method: 'PATCH', body: payload }),
  bulkEditInventory: (ids, changes) =>
    send('/api/inventory/bulk', { method: 'POST', body: { ids, changes } }),
  // Errors: several per item -- a bill is commonly miscut AND misprinted --
  // each with its own note. PUT replaces the whole set.
  getItemErrors: (id) => send(`/api/inventory/${id}/errors`),
  // `base` is the set as it was read: sent, a save made over someone else's
  // change since is refused (409) rather than replacing it unseen.
  setItemErrors: (id, errors, { acknowledgeForSale = false, base } = {}) =>
    send(`/api/inventory/${id}/errors`, {
      method: 'PUT',
      body: { errors, base, acknowledge_for_sale: acknowledgeForSale },
    }),
  // A certificate's population -- at grade, higher, and when read -- all
  // three replaced together. The number is encoded whole: it can hold a dash.
  setCertPopulation: (id, certNumber, population) =>
    send(
      `/api/inventory/${id}/certifications/${encodeURIComponent(certNumber)}/population`,
      { method: 'PUT', body: population },
    ),
  // A certificate's price guide -- the grading service's value, and when it
  // was read -- both replaced together, apart from the population.
  setCertPriceGuide: (id, certNumber, guide) =>
    send(
      `/api/inventory/${id}/certifications/${encodeURIComponent(certNumber)}/price-guide`,
      { method: 'PUT', body: guide },
    ),
  // PMG certs: the cert pages the owner's browser saved, uploaded whole.
  // The preview writes nothing; apply writes the chosen changes together,
  // leaving out a note matched by serial that moved since (its `refused`).
  previewPmgCerts: (file) => {
    const form = new FormData()
    form.append('file', file)
    return send('/api/pmg-certs/preview', { method: 'POST', body: form })
  },
  applyPmgCerts: (body) => send('/api/pmg-certs/apply', { method: 'POST', body }),
  // NGC certs: the cert-lookup pages the owner's browser saved, one or more
  // files uploaded together. The preview writes nothing; apply writes the
  // chosen readings together, or nothing.
  previewNgcCerts: (files) => {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    return send('/api/ngc-certs/preview', { method: 'POST', body: form })
  },
  applyNgcCerts: (body) => send('/api/ngc-certs/apply', { method: 'POST', body }),
  // The items already recorded from a listing, for one being entered from it.
  getSameListing: (id, sellersItemId) =>
    send(
      withQuery(`/api/inventory/${id}/same-listing`, {
        sellers_item_id: sellersItemId,
      }),
    ),
  // eBay purchase-history workbooks against the orders here; nothing is kept.
  compareEbayTotals: (files) => {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    return send('/api/reports/ebay-totals', { method: 'POST', body: form })
  },
  // The star note of a note's serial number already in the collection, or a
  // star note's plain twin. `serial` is the one typed, saved or not.
  getSerialPairs: (id, serial) =>
    send(withQuery(`/api/inventory/${id}/serial-pairs`, { serial_number: serial })),

  // currency sets -- notes grouped, each still an item of its own
  // (docs/specs/currency-set-design.md)
  getItemSetOf: (itemId) => send(`/api/inventory/${itemId}/item-set`),
  createItemSet: (payload) => send('/api/item-sets', { method: 'POST', body: payload }),
  updateItemSet: (setId, payload) =>
    send(`/api/item-sets/${setId}`, { method: 'PATCH', body: payload }),
  addItemSetMembers: (setId, itemIds, itemCodes = []) =>
    send(`/api/item-sets/${setId}/members`, {
      method: 'POST',
      body: { item_ids: itemIds, item_codes: itemCodes },
    }),
  joinItemSet: (itemId, itemCode) =>
    send(`/api/inventory/${itemId}/item-set/join`, {
      method: 'POST',
      body: { item_code: itemCode },
    }),
  removeItemSetMember: (setId, itemId) =>
    send(`/api/item-sets/${setId}/members/${itemId}`, { method: 'DELETE' }),
  shareItemSetPrice: (setId, payload) =>
    send(`/api/item-sets/${setId}/prices`, { method: 'POST', body: payload }),

  // friedberg -- the owner's own banknote catalog: searched by what is
  // visible on a note in hand, recorded from a number read off one, and
  // attached to the currency item it identifies. Ships empty by design --
  // `docs/reference-data.md` forbids seeding, fetching or hardcoding a
  // publisher's Friedberg mapping, so nothing here ever does.
  searchFriedberg: (params = {}) => send(withQuery('/api/friedberg', params)),
  createFriedbergNumber: (payload) =>
    send('/api/friedberg', { method: 'POST', body: payload }),
  attachFriedberg: (itemId, payload) =>
    send(`/api/inventory/${itemId}/friedberg`, { method: 'POST', body: payload }),
  // Takes the number off the note; the catalog row stays.
  clearFriedberg: (itemId) =>
    send(`/api/inventory/${itemId}/friedberg`, { method: 'DELETE' }),
  // The signature pairs a note of this series can carry, from the seeded
  // `note_issue` facts -- not the pairs in office in the series year, which
  // hides every lettered series' later signers. With no series year, every
  // pair. Body: { values: [{ code, label }], source }.
  getSignatureChoices: (params = {}) =>
    send(withQuery('/api/friedberg/signatures', params)),
  // What the plate rules say of a note's typed facts (note_type,
  // denomination, series_year, series_letter, back_plate). Body: { says },
  // one of mule, not_mule, undecided, needs_back_plate, no_rule.
  getMuleStatus: (params = {}) => send(withQuery('/api/friedberg/mule', params)),
  // The Lists page: every Friedberg row with how many notes hold it; a correction
  // to a number, its description or its confirmation; a delete of an unused
  // row.
  listFriedbergCatalog: (params = {}) =>
    send(withQuery('/api/friedberg/catalog', params)),
  updateFriedbergNumber: (id, payload) =>
    send(`/api/friedberg/${id}`, { method: 'PATCH', body: payload }),
  deleteFriedbergNumber: (id) => send(`/api/friedberg/${id}`, { method: 'DELETE' }),

  // acquisition -- reading what was ordered, to record what arrived
  listPurchaseOrders: () => send('/api/purchase-orders'),
  getPurchaseOrder: (id) => send(`/api/purchase-orders/${id}`),
  listStorageLocations: () => send('/api/storage-locations'),
  createStorageLocation: (payload) =>
    send('/api/storage-locations', { method: 'POST', body: payload }),
  updateStorageLocation: (id, payload) =>
    send(`/api/storage-locations/${id}`, { method: 'PATCH', body: payload }),
  deleteStorageLocation: (id) =>
    send(`/api/storage-locations/${id}`, { method: 'DELETE' }),
  receiveItems: (payload) =>
    send('/api/inventory/receive', { method: 'POST', body: payload }),

  // entry -- recording an acquisition that has not been seen anywhere else:
  // a vendor, the purchase made from them, and the items bought on it.
  listVendors: () => send('/api/vendors'),
  createVendor: (payload) => send('/api/vendors', { method: 'POST', body: payload }),
  updateVendor: (id, payload) =>
    send(`/api/vendors/${id}`, { method: 'PATCH', body: payload }),
  deleteVendor: (id) => send(`/api/vendors/${id}`, { method: 'DELETE' }),
  listSellers: () => send('/api/sellers'),
  createSeller: (payload) => send('/api/sellers', { method: 'POST', body: payload }),
  updateSeller: (id, payload) =>
    send(`/api/sellers/${id}`, { method: 'PATCH', body: payload }),
  deleteSeller: (id) => send(`/api/sellers/${id}`, { method: 'DELETE' }),

  // spot prices
  listMetalPrices: () => send('/api/metal-prices'),
  recordMetalPrice: (payload) =>
    send('/api/metal-prices', { method: 'POST', body: payload }),

  // sales platforms
  listSalesVenues: () => send('/api/sales-venues'),
  createSalesVenue: (payload) =>
    send('/api/sales-venues', { method: 'POST', body: payload }),
  updateSalesVenue: (code, payload) =>
    send(`/api/sales-venues/${encodeURIComponent(code)}`, {
      method: 'PATCH',
      body: payload,
    }),

  // offering items for sale. `app/offering_writes.py` is the only writer of a
  // listing's status, so there is no "set this listing inactive" call here:
  // ending an offer is its own endpoint, because ending one also resumes the
  // store listing that was paused for it.
  //
  // A refused batch is a 409 whose body is {detail, refused: [{item_code,
  // reason}]}, and `refused` is always present -- the race case included.
  // `send` throws an ApiError carrying the whole parsed body, not just
  // `detail`, so `OfferDialog` reads `err.body?.refused` to list every
  // refused item with its reason.
  createOffers: (payload) => send('/api/offers', { method: 'POST', body: payload }),
  // A suggested public title per item id, composed from the item's facts
  // (`app/offer_titles.py`) -- what `OfferDialog` pre-fills instead of the
  // seller's `source_title`. Answers {titles: {id: title}}; unknown ids are
  // simply absent.
  getOfferTitles: (itemIds) =>
    send(withQuery('/api/offers/titles', { item_ids: itemIds })),
  // The bare array, for a list that is small by what it asks for -- one
  // item's offers (`item_id`), an order's lines (`ids`) -- and so falls
  // within the server's first page.
  listListings: (params = {}) => send(withQuery('/api/listings', params)),
  // One page of every listing the filters match, as `{rows, total}`: `limit`
  // and `offset` page it, and `total` is the `X-Total-Count` header.
  listListingsPage: (params = {}) =>
    send(withQuery('/api/listings', params), { withTotal: true }),
  updateListing: (id, payload) =>
    send(`/api/listings/${id}`, { method: 'PATCH', body: payload }),
  endListing: (id) => send(`/api/listings/${id}/end`, { method: 'POST' }),
  // Ends the listing's whole set -- the item's listings on every platform --
  // withdrawn (`listing_sets.end_everywhere`).
  endListingEverywhere: (id) =>
    send(`/api/listings/${id}/end-everywhere`, { method: 'POST' }),

  // marketplace connections (`routers/marketplaces.py`): a platform ccweb
  // lists on and reads sales from. No answer ever carries a token.
  listMarketplaces: () => send('/api/marketplaces'),
  // `provider` is 'etsy' or 'ebay', the marketplace the platform is named for.
  createMarketplace: (salesVenueId, provider) =>
    send('/api/marketplaces', {
      method: 'POST',
      body: { sales_venue_id: salesVenueId, provider },
    }),
  // Starts signing in: answers `{authorize_url}`, the consent page. Sent
  // from the page with the console's own sign-in, which a plain link to the
  // API would not carry; the page then goes to that address.
  connectMarketplace: (id) =>
    send(`/api/marketplaces/${id}/connect`, { method: 'POST' }),
  // The shop's profiles and policies, each `[{id, label}]` with the id a
  // string, and the chosen `categories` by name, `[{id, path}]`.
  marketplaceChoices: (id) => send(`/api/marketplaces/${id}/choices`),
  // The marketplace's categories whose name holds every word of `q`.
  marketplaceCategories: (id, q) =>
    send(withQuery(`/api/marketplaces/${id}/categories`, { q })),
  // `is_enabled` and `settings` (ids as numbers), with the version loaded.
  // Off while listings are still for sale there is a 409 carrying
  // `still_for_sale` unless `confirm_active` is sent.
  updateMarketplace: (id, payload) =>
    send(`/api/marketplaces/${id}`, { method: 'PATCH', body: payload }),
  // Check now: one order check of the connection. Answers `{recorded,
  // attention, retried, error}`; a 409 while another check runs.
  checkMarketplace: (id) => send(`/api/marketplaces/${id}/check`, { method: 'POST' }),
  dismissMarketplaceOrder: (id) =>
    send(`/api/marketplace-orders/${id}/dismiss`, { method: 'POST' }),
  // Recording a sale that happened on the platform, with its actual fees.
  // `body`'s money fields are decimal strings already -- see
  // `RecordSaleDialog.jsx` -- and this sends them exactly as given; a
  // `Number` round-trip here is how a cent goes missing.
  recordSale: (listingId, body) =>
    send(`/api/listings/${listingId}/sale`, { method: 'POST', body }),

  // sales lots -- a group of coins sold as one thing. Admin-only: a lot row
  // carries what its coins cost and what they are thought to be worth.
  //
  // There is no "offer this lot" call here: offering a lot is `createOffers`
  // above with `lot_id` instead of `items`, because offering is
  // `offering_writes`' decision and a lot is just another thing to offer.
  //
  // `createLot` takes a lot's wording, price and year and no coins --
  // `SalesLotIn` is `extra="forbid"` and a lot "begins assembling and empty;
  // members are a PATCH". A caller that wants a lot with coins in it makes
  // both calls; sending `add_item_ids` here is a 422.
  listLots: (params = {}) => send(withQuery('/api/sales-lots', params)),
  createLot: (body) => send('/api/sales-lots', { method: 'POST', body }),
  // The whole change -- wording and every membership move -- in one body,
  // because the API applies it in one transaction: a screenful of edits
  // either lands or does not. `version` is the version the form loaded.
  updateLot: (id, body) => send(`/api/sales-lots/${id}`, { method: 'PATCH', body }),
  deleteLot: (id) => send(`/api/sales-lots/${id}`, { method: 'DELETE' }),

  // auctions -- a sale event at a platform, its lots and its settlement.
  // Admin-only, and the shapes below match `backend/app/routers/auctions.py`
  // and `backend/app/schemas.py` field for field: every money figure here
  // (reserve, price, hammer_price, a fee amount) is a decimal string on the
  // way in and out, sent exactly as the owner typed it -- never rounded
  // through a JavaScript number.
  //
  // A settlement refusal is a 409 or 422 whose body is
  // `{detail, refused: [{reason, lot_number}]}`, the same envelope
  // `createOffers` above documents for `refused`. `send` throws an `ApiError`
  // carrying the whole parsed body, so `SettlementGrid.jsx` reads
  // `err.body?.refused` to mark every offending lot, not just the first.
  //
  // The list is paged (`limit`, `offset`; the server's own default is 200)
  // and answers `{auctions, total}`: `total` is the count across every page
  // (`X-Total-Count`), null when the header is missing.
  listAuctions: async ({ limit, offset } = {}) => {
    const { rows, total } = await send(withQuery('/api/auctions', { limit, offset }), {
      withTotal: true,
    })
    return { auctions: rows?.auctions ?? [], total }
  },
  createAuction: (payload) => send('/api/auctions', { method: 'POST', body: payload }),
  // No `updateAuction` here: nothing in the console edits an auction's own
  // title, dates or notes (`AuctionUpdate` in `schemas.py`), and a call
  // nothing sends is dead surface with no request-body test of its own to
  // keep it honest.
  scheduleAuction: (id) => send(`/api/auctions/${id}/schedule`, { method: 'POST' }),
  consignAuction: (id, payload) =>
    send(`/api/auctions/${id}/consign`, { method: 'POST', body: payload }),
  closeAuction: (id) => send(`/api/auctions/${id}/close`, { method: 'POST' }),
  // `AuctionCancelIn` takes one optional field, so an auction that was never
  // consigned is canceled with an empty body.
  cancelAuction: (id, payload = {}) =>
    send(`/api/auctions/${id}/cancel`, { method: 'POST', body: payload }),
  addAuctionLot: (auctionId, payload) =>
    send(`/api/auctions/${auctionId}/lots`, { method: 'POST', body: payload }),
  // `returnedToLocationId` becomes a query parameter, as the endpoint takes
  // it -- required only when the auction is consigned, which the caller
  // decides from `auction.consigned_on`.
  removeAuctionLot: (auctionId, lotId, returnedToLocationId) =>
    send(
      withQuery(`/api/auctions/${auctionId}/lots/${lotId}`, {
        returned_to_location_id: returnedToLocationId,
      }),
      { method: 'DELETE' },
    ),
  // Renumbering a lot or changing its reserve. `app.auctions.refuse_unless_lot_editable`
  // refuses this once the auction is closed, settled or canceled; the page
  // disables the inputs to match, but the refusal is still the real gate.
  updateAuctionLot: (auctionId, lotId, payload) =>
    send(`/api/auctions/${auctionId}/lots/${lotId}`, {
      method: 'PATCH',
      body: payload,
    }),
  // The whole settlement grid, in one call: every lot's result and every
  // buyer's fees, applied or refused together.
  settleAuction: (auctionId, payload) =>
    send(`/api/auctions/${auctionId}/settle`, { method: 'POST', body: payload }),

  // entry, continued -- the purchase itself and the items bought on it
  createPurchaseOrder: (payload) =>
    send('/api/purchase-orders', { method: 'POST', body: payload }),
  // Only the fields sent change; a blank order number is given the next
  // generated one (Order-0001, ...).
  updatePurchaseOrder: (id, changes) =>
    send(`/api/purchase-orders/${id}`, { method: 'PATCH', body: changes }),
  // The purchase and the items on it; `shown` is how many the page listed, and
  // another number there now is refused. See app/routers/acquisitions.py.
  deletePurchaseOrder: (id, shown) =>
    send(`/api/purchase-orders/${id}?items=${shown}`, { method: 'DELETE' }),
  // A repeat order: the purchase and its items copied under a new number,
  // all but serials and certificates. See app/purchase_clone.py.
  clonePurchaseOrder: (id, payload) =>
    send(`/api/purchase-orders/${id}/clone`, { method: 'POST', body: payload }),
  createInventoryItem: (payload) =>
    send('/api/inventory', { method: 'POST', body: payload }),
  // What the facts entered so far decide: a note's class, seal, signatures
  // and Reserve Bank, or a coin's metal. See app/routers/defaults.py.
  suggestNote: (params = {}) => send(withQuery('/api/defaults/note', params)),
  suggestCoin: (params = {}) => send(withQuery('/api/defaults/coin', params)),
  // The kind this installation mostly deals in (DEFAULT_ITEM_KIND), which
  // the console's front page opens on.
  defaultItemKind: () => send('/api/defaults/item-kind'),

  // images -- evidence a person looked at the object, attached to an item
  uploadImage: (
    inventoryItemId,
    file,
    { imageRole, isPrimary = false, acknowledgeForSale = false } = {},
  ) => {
    const form = new FormData()
    form.append('file', file)
    form.append('inventory_item_id', String(inventoryItemId))
    if (imageRole) form.append('image_role', imageRole)
    form.append('is_primary', String(isPrimary))
    form.append('acknowledge_for_sale', String(acknowledgeForSale))
    return send('/api/images', { method: 'POST', body: form })
  },
  // A photograph for a sales lot, filed on no item; the lot's own save names
  // it (`image_ids`).
  uploadLotImage: (file) => {
    const form = new FormData()
    form.append('file', file)
    return send('/api/images', { method: 'POST', body: form })
  },
  // The server fetches the address, converts the picture and names it for
  // its place on the item (CC-000412_02.jpg).
  addImageFromUrl: (
    inventoryItemId,
    url,
    { imageRole, isPrimary = false, acknowledgeForSale = false } = {},
  ) =>
    send('/api/images/from-url', {
      method: 'POST',
      body: {
        url,
        inventory_item_id: inventoryItemId,
        image_role: imageRole || null,
        is_primary: isPrimary,
        acknowledge_for_sale: acknowledgeForSale,
      },
    }),
  listItemImages: (inventoryItemId) =>
    send(`/api/images?inventory_item_id=${inventoryItemId}`),
  listUnattachedImages: () => send('/api/images?unattached=true'),
  attachImage: (
    imageId,
    {
      inventoryItemId,
      imageRole,
      isPrimary = false,
      // Omitted, the server files it after the item's last photograph.
      sortOrder,
      acknowledgeForSale = false,
    },
  ) =>
    send(`/api/images/${imageId}/links`, {
      method: 'POST',
      body: {
        inventory_item_id: inventoryItemId,
        image_role: imageRole ?? null,
        is_primary: isPrimary,
        ...(sortOrder !== undefined && { sort_order: sortOrder }),
        acknowledge_for_sale: acknowledgeForSale,
      },
    }),
  // Only the fields the caller actually named. The API tells an omitted
  // field from an explicit null (`model_fields_set` in
  // `routers/image_links.py`): omitted leaves the role alone, null clears
  // it. Sending `image_role: imageRole ?? null` would erase that distinction:
  // "make primary" -- which names no role -- would arrive as an instruction
  // to clear the role, and promoting a photograph would wipe its
  // obverse/reverse.
  //
  // `!== undefined`, not a truthiness check: `setRole(row, null)` is how the
  // console's blank option clears a role, and that null must still be sent.
  updateImageLink: (linkId, { imageRole, isPrimary, acknowledgeForSale = false }) => {
    const body = { acknowledge_for_sale: acknowledgeForSale }
    if (imageRole !== undefined) body.image_role = imageRole
    if (isPrimary !== undefined) body.is_primary = isPrimary
    return send(`/api/image-links/${linkId}`, { method: 'PATCH', body })
  },
  // File a photograph on another item instead; the server places, promotes
  // and renames it for its new place.
  moveImageLink: (linkId, { inventoryItemId, acknowledgeForSale = false }) =>
    send(`/api/image-links/${linkId}/move`, {
      method: 'POST',
      body: {
        inventory_item_id: inventoryItemId,
        acknowledge_for_sale: acknowledgeForSale,
      },
    }),
  detachImage: (linkId, { acknowledgeForSale = false } = {}) =>
    send(`/api/image-links/${linkId}?acknowledge_for_sale=${acknowledgeForSale}`, {
      method: 'DELETE',
    }),

  // reports -- read-only answers from the whole collection
  // (`docs/specs/reporting-design.md`). The catalog names each report's
  // parameters; a report is run with them as its query string, and the
  // workbook is the same result as an .xlsx file, asked for with the same
  // parameters so the file matches what is on screen.
  listReports: () => send('/api/reports'),
  runReport: (id, params = {}) =>
    send(withQuery(`/api/reports/${encodeURIComponent(id)}`, params)),
  downloadReportWorkbook: (id, params = {}) =>
    send(withQuery(`/api/reports/${encodeURIComponent(id)}/workbook`, params), {
      binary: true,
    }),

  // orders -- every customer's, placed and revised for them, and moved on
  // One page of them, newest first, as `{rows, total}`: `status` narrows to
  // one status code, and `total` is how many match across every page (the
  // `X-Total-Count` header). Lines carry no `snapshot` in the list.
  // `attention` narrows to the orders carrying an attention note.
  listOrders: ({ status, limit, offset, attention } = {}) =>
    send(
      withQuery(
        '/api/orders',
        { status, limit, offset, attention },
        { dropFalse: true },
      ),
      {
        withTotal: true,
      },
    ),
  // Refund through PayPal against the order's capture. `amount` is a decimal
  // string, or null for all that is left; `version` is the one the page read.
  // Answers the order with `refunded_amount`, `asked_amount` and `refund_note`.
  refundOrder: (id, amount, version) =>
    send(`/api/orders/${id}/refund`, { method: 'POST', body: { amount, version } }),
  // Mark the order's attention note handled.
  clearOrderAttention: (id, version) =>
    send(`/api/orders/${id}/attention`, { method: 'PATCH', body: { version } }),
  // `version` is the version the page read: a status set over a change made
  // since is refused (409) rather than overwriting it.
  setOrderStatus: (id, status, version) =>
    send(`/api/orders/${id}`, { method: 'PATCH', body: { status, version } }),
  createOrderFor: (customerId, payload) =>
    send(`/api/customers/${customerId}/orders`, { method: 'POST', body: payload }),
  reviseOrder: (orderId, payload) =>
    send(`/api/orders/${orderId}`, { method: 'PUT', body: payload }),
  listOrderChanges: (orderId) => send(`/api/orders/${orderId}/changes`),

  // holder labels (holder-labels-design.md, section 4)
  // The label products, measures in inches (Decimals as strings).
  labelSheets: () => send('/api/labels/sheets'),
  // `source`: batch, unlabeled or stale. One run per sheet product, and the
  // batch items no longer labelable in `skipped`.
  labelRun: (source) => send(withQuery('/api/labels/run', { source })),
  labelBatch: () => send('/api/labels/batch'),
  // The installation's printer correction, `{across, down}` in percent
  // (Decimals as strings); 100 both ways when none is set.
  labelCorrection: () => send('/api/labels/correction'),
  // The address a scanned label opens, `{lookup_url}` with {item_code} and
  // {view} to fill in (LABEL_LOOKUP_URL).
  labelLookupUrl: () => send('/api/labels/lookup-url'),
  // 90 to 110, one decimal place; 100 both ways clears it.
  saveLabelCorrection: (correction) =>
    send('/api/labels/correction', { method: 'PUT', body: correction }),
  // Every labelable item an inventory search matches, on every page, into the
  // batch; `filters` are the search's own. `{matched, added, already,
  // not_labelable}`.
  addMatchesToLabelBatch: (view, filters) =>
    send(withQuery(`/api/inventory/${view}/label-batch`, filters), { method: 'POST' }),
  // All or none: an item not labelable is refused (422), naming it.
  addToLabelBatch: (itemIds) =>
    send('/api/labels/batch', { method: 'POST', body: { item_ids: itemIds } }),
  removeFromLabelBatch: (itemId) =>
    send(`/api/labels/batch/${itemId}`, { method: 'DELETE' }),
  // Empties the batch, recording nothing as printed: `{cleared}`.
  clearLabelBatch: () => send('/api/labels/batch', { method: 'DELETE' }),
  // `labels`: `{item_id, lines}` exactly as the run carried them -- the
  // server records what is on the sheet, not what the item reads now.
  recordPrintedLabels: (source, labels) =>
    send('/api/labels/printed', { method: 'POST', body: { source, labels } }),
  // Printed labels not yet on their holders: `{printed_at, sheet, labels}`
  // per Yes and sheet, newest first.
  labelsWaiting: () => send('/api/labels/waiting'),
  // `{done, not_waiting}`: items with no label waiting are named, untouched.
  markLabelsApplied: (itemIds) =>
    send('/api/labels/applied', { method: 'POST', body: { item_ids: itemIds } }),
  markLabelsUnused: (itemIds) =>
    send('/api/labels/unused', { method: 'POST', body: { item_ids: itemIds } }),

  // accounts -- who can sign in
  customerForUser: (userId) =>
    send(`/api/users/${userId}/customer`, { method: 'POST' }),
  listUsers: () => send('/api/users'),
  createUser: (payload) => send('/api/users', { method: 'POST', body: payload }),
  updateUser: (id, payload) =>
    send(`/api/users/${id}`, { method: 'PATCH', body: payload }),
  setUserPassword: (id, password) =>
    send(`/api/users/${id}/password`, { method: 'POST', body: { password } }),

  // customers -- who you ship to
  listCustomers: () => send('/api/customers'),
  updateCustomer: (id, payload) =>
    send(`/api/customers/${id}`, { method: 'PATCH', body: payload }),
  addCustomerAddress: (id, payload) =>
    send(`/api/customers/${id}/addresses`, { method: 'POST', body: payload }),
  // Everything held about one customer, as `{blob, filename}`.
  downloadCustomerData: (id) => send(`/api/customers/${id}/data`, { binary: true }),
  // Deletes the customer's data and sign-in; `{orders_kept, years}`.
  deleteCustomerData: (id) =>
    send(`/api/customers/${id}/delete-data`, { method: 'POST' }),

  // messages -- the buyers' conversations with the owner
  listConversations: () => send('/api/conversations'),
  // The newest page, or the one before message id `before`: the conversation
  // as its summary plus `{messages, older}`, messages oldest first.
  getConversation: (id, before) =>
    send(withQuery(`/api/conversations/${id}`, { before })),
  // `about` is `{listing_id}`, `{sales_order_id}` or `{buyer_offer_id}`, or
  // nothing; the sent message.
  sendConversationMessage: (id, body, about = {}) =>
    send(`/api/conversations/${id}/messages`, {
      method: 'POST',
      body: { body, ...about },
    }),
  markConversationRead: (id, through) =>
    send(`/api/conversations/${id}/read`, { method: 'POST', body: { through } }),
  // `{id}` of the customer's conversation, made if there was none; 409 for a
  // customer with no store account.
  openCustomerConversation: (customerId) =>
    send(`/api/customers/${customerId}/conversation`, { method: 'POST' }),
  // Blocking stops the buyer's messages; the owner may still write.
  setCustomerBlocked: (customerId, blocked) =>
    send(`/api/customers/${customerId}/blocked`, { method: 'PUT', body: { blocked } }),

  // buyers' offers on store listings, the owner's side (`routers/buyer_offers.py`)
  // One page as `{rows, total}`, open ones first, soonest to run out. `status`
  // is 'open', 'ended' or undefined for both; `listing_id`, `item_id` and
  // `offer_id` narrow it. Each answer below is the offer as it now stands,
  // steps oldest first; a refusal is thrown in the server's words.
  listBuyerOffers: ({ status, listing_id, item_id, offer_id, limit, offset } = {}) =>
    send(
      withQuery('/api/buyer-offers', {
        status,
        listing_id,
        item_id,
        offer_id,
        limit,
        offset,
      }),
      { withTotal: true },
    ),
  // `amount` is a decimal string, sent as typed.
  counterBuyerOffer: (id, amount) =>
    send(`/api/buyer-offers/${id}/counter`, { method: 'POST', body: { amount } }),
  // Places the order and charges the buyer the last step's total.
  acceptBuyerOffer: (id) => send(`/api/buyer-offers/${id}/accept`, { method: 'POST' }),
  declineBuyerOffer: (id) =>
    send(`/api/buyer-offers/${id}/decline`, { method: 'POST' }),
}
