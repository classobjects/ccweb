// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { api } from '../api'
import AddItem from './entry/AddItem'
import VendorField from '../VendorField'
import SellerField from './SellerField'
import ItemEditDialog from './inventory/ItemEditDialog'
import ModalDialog from '../ModalDialog'
import ReceiptPanel from './receiving/ReceiptPanel'
import PurchaseItems from './PurchaseItems'
import ChangeAllItems from './ChangeAllItems'
import DeletePurchase from './DeletePurchase'
import { isValidRate } from './tax-rate'
import HelpScope from '../HelpScope'
import { purchaseNumber } from '../purchase-number'
import { matchesFilter, sortPurchases } from '../purchase-list'
import { centsOrZero, fromCents } from '../../shared/cents'
import { date, money, todayLocal } from '../../shared/format'
import { orNull } from '../../shared/text'
import { SaveButton, SaveShortcut } from '../SaveButton'
import SortHeaders from '../SortHeaders'
import PurchaseHeading from '../PurchaseHeading'

/**
 * Recording an acquisition: a vendor and a purchase, then the items bought
 * on it.
 *
 * No item is ever entered outside a purchase -- a standalone buy is a
 * purchase holding one item -- so this page is the one door into the
 * console's item-creation path, and it is two steps on one page rather than
 * a wizard: pick or create the purchase, then the item form beneath it stays
 * open for as many items as the purchase actually had.
 */

/**
 * The tax boxes' values for a purchase whose lines were all taxed alike, or
 * null when it has none or they differ. A zero rate is "No sales tax
 * charged"; any other rate is entered as written.
 */
function sharedTax(lines) {
  if (lines.length === 0) return null
  const [first] = lines
  const alike = lines.every(
    (line) =>
      Number(line.tax_rate) === Number(first.tax_rate) &&
      line.tax_includes_shipping === first.tax_includes_shipping,
  )
  if (!alike) return null
  const zero = Number(first.tax_rate) === 0
  return {
    rateText: zero ? '' : String(first.tax_rate),
    noTax: zero,
    taxIncludesShipping: first.tax_includes_shipping ? 'true' : 'false',
  }
}

/** A seller picker's text as the API takes it: an id, or null for none. */
function sellerId(text) {
  return text ? Number(text) : null
}

//: The columns of the purchases table: heading, the field it shows, and the
//: direction a first click sorts in -- newest first for a date or a purchase
//: number, A to Z for text.
const PURCHASE_COLUMNS = [
  ['Order number', 'order_number', 'asc'],
  ['Date', 'ordered_on', 'desc'],
  ['Vendor', 'vendor', 'asc'],
  ['No.', 'id', 'desc'],
]

/**
 * The purchase orders to add to, as a table sorted by any of its columns --
 * newest first until another is chosen.
 *
 * The sort controls are buttons in the headers, and each row's order number
 * is the button that picks it, so the whole table works from the keyboard.
 *
 * `openOnly` keeps the purchases with an item still to arrive -- `ordered`
 * or `missing`, as the server counts `outstanding`.
 */
function ExistingPurchasePicker({ orders, filterText, openOnly, onPick }) {
  const [sort, setSort] = useState({ key: 'ordered_on', desc: true })
  if (orders.length === 0) {
    return <p className="muted">No purchases recorded yet.</p>
  }
  const open = openOnly ? orders.filter((order) => order.outstanding > 0) : orders
  if (open.length === 0) {
    return <p className="muted">No purchase has an item not yet received.</p>
  }
  const shown = sortPurchases(
    open.filter((order) => matchesFilter(order, filterText)),
    sort,
  )
  if (shown.length === 0) {
    return <p className="muted">No purchases match "{filterText}".</p>
  }

  return (
    // On a phone each row stacks into a card, a line per labeled cell.
    <table className="table purchase-table stacks" aria-label="Purchases">
      <thead>
        <SortHeaders columns={PURCHASE_COLUMNS} sort={sort} onSort={setSort} />
      </thead>
      <tbody>
        {shown.map((order) => (
          <tr key={order.id} className="purchase-row" onClick={() => onPick(order.id)}>
            <td data-label="Order number" className="whole-id">
              <button
                type="button"
                className="link"
                onClick={(e) => {
                  // The row picks it too; once is enough.
                  e.stopPropagation()
                  onPick(order.id)
                }}
              >
                {order.order_number || 'no order number'}
              </button>
            </td>
            <td data-label="Date">{date(order.ordered_on)}</td>
            <td data-label="Vendor">
              <div className="cell-scroll">{order.vendor}</div>
            </td>
            <td data-label="No." className="mono">
              {purchaseNumber(order.id)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const BLANK_PURCHASE = {
  vendor_id: '',
  order_number: '',
  ordered_on: '',
  source_url: '',
  seller_id: '',
  notes: '',
}

/** A purchase's editable details as form text: absent is ''. */
function detailsOf(purchase) {
  return {
    order_number: purchase.order_number ?? '',
    ordered_on: purchase.ordered_on ?? '',
    source_url: purchase.source_text ?? '',
    seller_id: purchase.seller_id == null ? '' : String(purchase.seller_id),
    notes: purchase.notes ?? '',
  }
}

/**
 * A purchase's number, date, web address, seller and notes, shown and changed.
 *
 * Sends only what changed. An order number cleared is given the next
 * generated one by the server (`Order-0001`, ...), never left blank.
 */
function PurchaseDetails({ purchase, onSaved }) {
  const [draft, setDraft] = useState(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  if (draft === null) {
    return (
      <p className="row">
        <button
          type="button"
          className="link"
          data-help="edit_purchase"
          onClick={() => {
            setError('')
            setDraft(detailsOf(purchase))
          }}
        >
          Edit details
        </button>
      </p>
    )
  }

  // Each change is made to the draft as it stands when it lands: adding a
  // seller answers later, and must not put back what was typed meanwhile.
  const set = (key) => (e) => {
    const { value } = e.target
    setDraft((current) => ({ ...current, [key]: value }))
  }

  // From the form's submit, or from Ctrl+S, which has no event to stop.
  async function save(e) {
    e?.preventDefault()
    const was = detailsOf(purchase)
    const changes = Object.fromEntries(
      Object.entries(draft)
        .filter(([key, value]) => value !== was[key])
        .map(([key, value]) => [
          key,
          key === 'seller_id' ? sellerId(value) : orNull(value),
        ]),
    )
    // A purchase recorded with no number is given one on any save, even
    // with the box left blank: that is what finding it again needs.
    if (!purchase.order_number && !('order_number' in changes)) {
      changes.order_number = null
    }
    setSaving(true)
    try {
      const updated =
        Object.keys(changes).length > 0
          ? await api.updatePurchaseOrder(purchase.id, changes)
          : purchase
      setDraft(null)
      onSaved(updated)
    } catch (err) {
      // Kept open as typed: a 409 (that vendor already has the number) or a
      // 422 is corrected here.
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    // noValidate: a stored web address may be free text ("Gift"), and the
    // browser would refuse to submit the form at all over a box not being
    // changed. Only a changed value is sent, and the server checks it.
    <form className="admin-form" onSubmit={save} noValidate>
      {error && <p className="error">{error}</p>}
      <div className="form-grid">
        <label data-help="order_number">
          Order number{/* */}
          <input
            value={draft.order_number}
            onChange={set('order_number')}
            placeholder="blank: the next Order-0001, ..."
          />
        </label>
        <label data-help="ordered_on">
          Order date{/* */}
          <input type="date" value={draft.ordered_on} onChange={set('ordered_on')} />
        </label>
        <label data-help="source_url">
          Web address{/* */}
          <input
            type="url"
            placeholder="https://"
            value={draft.source_url}
            onChange={set('source_url')}
          />
        </label>
        <label data-help="seller_id">
          Seller{/* */}
          <SellerField
            value={draft.seller_id}
            onChange={(id) => setDraft((current) => ({ ...current, seller_id: id }))}
          />
        </label>
      </div>
      <label data-help="purchase_notes">
        Notes{/* */}
        <textarea rows={2} value={draft.notes} onChange={set('notes')} />
      </label>
      <div className="row">
        <SaveButton
          type="submit"
          label="Save details"
          saving={saving}
          disabled={saving}
        />
        {/* The form stays mounted while closed, so the key is held only
            while it is open. */}
        <SaveShortcut onSave={save} enabled={!saving} />
        <button type="button" className="link" onClick={() => setDraft(null)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

/** Each line's `field`, in cents, added up. */
function sumOf(lines, field) {
  return lines.reduce((sum, line) => sum + centsOrZero(line[field]), 0)
}

/**
 * The purchase's total, under its items: what they cost, their shipping and tax,
 * and what was paid in all -- the same figure Order lookup shows as the
 * purchase's Cost. Summed in cents, so no float rounding creeps in.
 */
function PurchaseTotal({ lines }) {
  const items = sumOf(lines, 'item_cost')
  const shipping = sumOf(lines, 'shipping_cost')
  const tax = sumOf(lines, 'sales_tax')
  const total = sumOf(lines, 'total_cost')
  return (
    <p className="purchase-total" data-help="purchase_total">
      {lines.length === 1 ? '1 item' : `${lines.length} items`}:{' '}
      {money(fromCents(items))} + shipping {money(fromCents(shipping))} + tax{' '}
      {money(fromCents(tax))} = <strong>{money(fromCents(total))}</strong>
    </p>
  )
}

/**
 * The Purchases page, in its two steps.
 *
 * With no purchase open it offers a choice: pick an existing purchase from
 * a filtered list, or fill in a new one. With one open -- created, picked,
 * or named by `?order=<id>` in the address -- it shows that purchase's
 * details, the tax defaults for items entered on it, the items so far, each
 * opening in the item editor, and the form that adds the next. "Start
 * another purchase" clears all of it and returns to the choice.
 */
export default function NewPurchase() {
  const rateId = useId()
  const [mode, setMode] = useState('new')
  const [vendors, setVendors] = useState(null)
  const [vendorsError, setVendorsError] = useState('')
  const [orders, setOrders] = useState(null)
  const [ordersError, setOrdersError] = useState('')
  const [orderFilter, setOrderFilter] = useState('')
  const [openOnly, setOpenOnly] = useState(false)
  const [form, setForm] = useState(BLANK_PURCHASE)
  const [creating, setCreating] = useState(false)
  const [purchaseError, setPurchaseError] = useState('')
  //: Create was pressed with no vendor; said until one is picked.
  const [askedNoVendor, setAskedNoVendor] = useState(false)
  const [purchase, setPurchase] = useState(null)
  //: Bumped to re-run the order-list effect. See `startAnother`.
  const [ordersEpoch, setOrdersEpoch] = useState(0)
  const [pickError, setPickError] = useState('')
  const [reloadError, setReloadError] = useState('')
  //: Guards against a stale `getPurchaseOrder` response: only the response
  //: matching the most recently requested pick is ever applied, so the
  //: older of two racing picks cannot overwrite the newer one just because
  //: its response happens to arrive last.
  const pickToken = useRef(0)

  /**
   * Read purchase `id` and show it, unless a later pick, reload or "Start
   * another purchase" has moved on by the time it answers. A failure is
   * handed to `onError`, under the same guard.
   */
  const fetchPurchase = useCallback((id, onError, onAnswered) => {
    const token = ++pickToken.current
    api
      .getPurchaseOrder(id)
      .then((body) => {
        if (pickToken.current === token) setPurchase(body)
      })
      .catch((err) => {
        if (pickToken.current === token) onError(err.message)
      })
      // Whether or not it was still wanted: the question is no longer open.
      .finally(() => onAnswered?.())
  }, [])

  // Tax defaults for every item entered on this purchase. The rate box
  // starts empty, meaning "use the configured default" (`tax_rate: null`);
  // ticking "No sales tax charged" is what actually sends a zero rate.
  const [rateText, setRateText] = useState('')
  const [noTax, setNoTax] = useState(false)
  //: '' (as configured, sends null), 'true' or 'false' -- a plain checkbox
  //: cannot say "not taxed" separately from "use the configured default",
  //: and the configured default here is true.
  const [taxIncludesShipping, setTaxIncludesShipping] = useState('')

  useEffect(() => {
    let canceled = false
    api
      .listVendors()
      .then((body) => {
        if (!canceled) {
          setVendors(body)
          setVendorsError('')
        }
      })
      .catch((err) => {
        if (!canceled) setVendorsError(err.message)
      })
    return () => {
      canceled = true
    }
  }, [])

  const loadOrders = useCallback(() => {
    let canceled = false
    api
      .listPurchaseOrders()
      .then((body) => {
        if (!canceled) {
          setOrders(body)
          setOrdersError('')
        }
      })
      .catch((err) => {
        if (!canceled) setOrdersError(err.message)
      })
    return () => {
      canceled = true
    }
  }, [])

  useEffect(loadOrders, [loadOrders, ordersEpoch])

  // `?order=<id>` opens that purchase: the item editor, the inventory lists'
  // Order column and Order lookup all link here.
  const [searchParams] = useSearchParams()
  const linkedOrder = Number(searchParams.get('order')) || null
  //: The linked purchase whose read has answered, well or badly. Until it
  //: has, the page says it is loading rather than showing an empty form as
  //: though no purchase had been asked for.
  const [answeredLink, setAnsweredLink] = useState(null)
  useEffect(() => {
    if (linkedOrder === null) return undefined
    fetchPurchase(linkedOrder, setPickError, () => setAnsweredLink(linkedOrder))
    return () => {
      pickToken.current += 1
    }
  }, [linkedOrder, fetchPurchase])
  const linkLoading = linkedOrder !== null && answeredLink !== linkedOrder

  // Each change is made to the form as it stands when it lands: adding a
  // vendor or a seller answers later, and must not put back what was typed
  // meanwhile.
  function set(key) {
    return (e) => {
      const { value } = e.target
      setForm((current) => ({ ...current, [key]: value }))
    }
  }

  function pickExisting(id) {
    setPickError('')
    fetchPurchase(id, setPickError)
  }

  // The purchases already entered with the order number typed, in any
  // case and spacing: working down a list of orders, one entered before is
  // opened rather than entered twice.
  const typedNumber = form.order_number.trim().toLowerCase()
  const enteredOrders = typedNumber
    ? (orders ?? []).filter(
        (order) => (order.order_number ?? '').trim().toLowerCase() === typedNumber,
      )
    : []

  /**
   * Open the purchase the order number names, once the box is left or
   * Enter pressed: the one, or the chosen vendor's of several (an order
   * number is one vendor's). Several and no vendor chosen: each is offered.
   */
  function openEnteredOrder() {
    const vendor = vendors?.find((v) => String(v.id) === String(form.vendor_id))?.name
    const mine = vendor ? enteredOrders.filter((o) => o.vendor === vendor) : []
    const only = enteredOrders.length === 1 ? enteredOrders : mine
    if (only.length === 1) pickExisting(only[0].id)
  }

  async function createPurchase(e) {
    e.preventDefault()
    // Create stays live: a press with no vendor says so and sends nothing.
    if (!form.vendor_id) {
      setAskedNoVendor(true)
      return
    }
    setCreating(true)
    try {
      const payload = {
        vendor_id: Number(form.vendor_id),
        order_number: orNull(form.order_number),
        ordered_on: form.ordered_on || null,
        source_url: orNull(form.source_url),
        seller_id: sellerId(form.seller_id),
        notes: orNull(form.notes),
      }
      const created = await api.createPurchaseOrder(payload)
      setPurchase(created)
      setPurchaseError('')
    } catch (err) {
      // Kept in place: a 409 (duplicate order for that vendor) or a 422
      // shows here with the form exactly as typed, ready to correct.
      setPurchaseError(err.message)
    } finally {
      setCreating(false)
    }
  }

  // The item open in the editor, from the items table: an entry fixed where
  // it was made rather than found again on the inventory screens.
  const [editing, setEditing] = useState(null)
  // The item last opened here, from the table or entered below: the one "Add
  // another like it" starts from. An id of another purchase's item is not
  // among this one's lines, and `AddItem` then goes by the latest.
  const [lastOpened, setLastOpened] = useState(null)

  function openItem(id) {
    setLastOpened(id)
    setEditing(id)
  }

  // Saved or only closed, the purchase is read again: a save that wrote only
  // part of its changes, or a split, leaves the editor open, and the table
  // must show the item as it stands when the editor closes.
  function closeEditor() {
    setEditing(null)
    reloadPurchase()
  }

  // Receive all, here as on Receiving: the lines still ordered, received in
  // one dialog and one all-or-nothing request. Held with the purchase it was
  // opened on, so the dialog shows only while that purchase is the one on
  // screen. What the last receipt used seeds the next, as on Receiving.
  const [receivingAll, setReceivingAll] = useState(null)
  const [lastReceipt, setLastReceipt] = useState({})

  // Done or only closed, the purchase is read again: the lines received
  // leave "ordered", and one whose photograph failed was recorded anyway.
  function closeReceiveAll(used) {
    if (used) setLastReceipt(used)
    setReceivingAll(null)
    reloadPurchase()
  }

  // Change all items: which purchase it is open for, and which one it last
  // changed, so neither the dialog nor its report shows on another.
  const [changingAll, setChangingAll] = useState(null)
  const [changedAll, setChangedAll] = useState(null)

  // Items added after a tax set on them all are taxed the same way.
  function closeChangeAll(changes) {
    setChangingAll(null)
    if (changes.tax_rate !== undefined) {
      const none = Number(changes.tax_rate) === 0
      setNoTax(none)
      setRateText(none ? '' : changes.tax_rate)
    }
    setChangedAll(purchase.id)
    reloadPurchase()
  }

  // Guarded by the same token a pick takes: a reload landing after "Start
  // another purchase", another pick, or a later reload must not put an old
  // answer back on screen.
  function reloadPurchase() {
    if (!purchase) return
    fetchPurchase(purchase.id, setReloadError)
  }

  // Delete purchase: which one it is open for, and the last one deleted, said
  // on the page it leaves for.
  const [deletingFor, setDeletingFor] = useState(null)
  const [deleted, setDeleted] = useState('')

  function closeDeleted() {
    setDeletingFor(null)
    startAnother()
    setDeleted(purchase.order_number ?? purchaseNumber(purchase.id))
  }

  // Clone this purchase: a repeat order under the number typed beside it.
  const [cloneNumber, setCloneNumber] = useState('')
  const [cloning, setCloning] = useState(false)
  const [cloneError, setCloneError] = useState('')

  async function clonePurchase(e) {
    e.preventDefault()
    const number = cloneNumber.trim()
    if (!number || cloning || !purchase) return
    setCloning(true)
    try {
      const created = await api.clonePurchaseOrder(purchase.id, {
        order_number: number,
        ordered_on: todayLocal(),
      })
      // Any reload still in flight is for the purchase being left.
      pickToken.current += 1
      setPurchase(created)
      // Items added to the repeat order are taxed as the copied ones were.
      const tax = sharedTax(created.lines ?? [])
      if (tax) {
        setRateText(tax.rateText)
        setNoTax(tax.noTax)
        setTaxIncludesShipping(tax.taxIncludesShipping)
      }
      setEditing(null)
      setLastOpened(null)
      setReceivingAll(null)
      setReloadError('')
      setCloneNumber('')
      setCloneError('')
      setOrdersEpoch((n) => n + 1)
    } catch (err) {
      // Kept in place with the number as typed: a 409 says it is entered.
      setCloneError(err.message)
    } finally {
      setCloning(false)
    }
  }

  function startAnother() {
    // Any reload still in flight is for the purchase being left.
    pickToken.current += 1
    setCloneNumber('')
    setCloneError('')
    setDeleted('')
    setPurchase(null)
    setReceivingAll(null)
    setPurchaseError('')
    setForm(BLANK_PURCHASE)
    setAskedNoVendor(false)
    setPickError('')
    setReloadError('')
    setOrderFilter('')
    setRateText('')
    setNoTax(false)
    setTaxIncludesShipping('')
    setMode('new')
    // The purchase just finished is not on the list this page fetched when it
    // first loaded. Re-run the effect rather than calling `loadOrders()` here:
    // it returns a cancel function, and only an effect will actually call it,
    // so an imperative call leaves a fetch able to set state after unmount.
    setOrdersEpoch((n) => n + 1)
  }

  // Both derived, never stored: a remembered error and the text it was about
  // drift apart. Ticking "No sales tax charged" disables the rate box, and a
  // rate the user can no longer reach must not go on blocking saves -- so
  // `noTax` settles the question before the text is looked at.
  const rateInvalid = !noTax && rateText.trim() !== '' && !isValidRate(rateText)
  const rateError = rateInvalid
    ? 'Enter a rate between 0 and 1, with up to 4 decimal places.'
    : ''

  // What every item entered below is created with: an explicit rate wins,
  // "No sales tax charged" forces zero, and otherwise the server's own
  // configured default is used -- there is no endpoint that exposes it here.
  // An invalid rate is never passed down at all: saving is disabled instead
  // (see `itemDisabledReason`), so this only has to describe a valid state.
  const typedRate = rateInvalid ? null : orNull(rateText)
  const itemDefaults = {
    tax_rate: noTax ? '0' : typedRate,
    tax_includes_shipping:
      taxIncludesShipping === '' ? null : taxIncludesShipping === 'true',
  }

  const itemDisabledReason = rateInvalid
    ? 'Fix the tax rate above before saving items.'
    : ''

  if (purchase) {
    const stillOrdered = (purchase.lines ?? []).filter(
      (line) => line.status === 'ordered',
    )
    const openAll = receivingAll?.purchaseId === purchase.id ? receivingAll.ids : null
    return (
      <section>
        <h1>Purchases</h1>
        <HelpScope>
          <div className="admin-form">
            <PurchaseHeading purchase={purchase} />
            <PurchaseDetails
              // Its own key, not the bare id the item form below also takes:
              // two siblings with one key leave the first on screen when the
              // purchase changes.
              key={`details-${purchase.id}`}
              purchase={purchase}
              onSaved={(updated) => {
                setPurchase(updated)
                // The list shows the number: fetch it again for the picker.
                setOrdersEpoch((n) => n + 1)
              }}
            />
            {reloadError && <p className="error">{reloadError}</p>}

            <div className="filter-grid">
              <div data-help="tax_rate">
                <label htmlFor={rateId}>Tax rate</label>
                <input
                  id={rateId}
                  type="text"
                  inputMode="decimal"
                  value={rateText}
                  onChange={(e) => setRateText(e.target.value)}
                  disabled={noTax}
                  placeholder="leave blank for the configured rate"
                />
                <p className="muted">
                  Leave blank to use the configured default rate. Enter a decimal such
                  as 0.0635 for 6.35%.
                </p>
                {rateError && <p className="error">{rateError}</p>}
              </div>
              <label data-help="no_sales_tax" className="checkbox">
                <input
                  type="checkbox"
                  checked={noTax}
                  onChange={(e) => setNoTax(e.target.checked)}
                />
                {/* */}
                No sales tax charged
              </label>
              <label data-help="tax_includes_shipping">
                Tax on shipping{/* */}
                <select
                  value={taxIncludesShipping}
                  onChange={(e) => setTaxIncludesShipping(e.target.value)}
                >
                  <option value="">As configured</option>
                  <option value="true">Taxed</option>
                  <option value="false">Not taxed</option>
                </select>
              </label>
            </div>

            {/* Listed as Coins and Currency list them, so each line says
              what the item is; its code opens it in the editor. */}
            {(purchase.lines ?? []).length === 0 ? (
              <p className="muted">No items entered yet.</p>
            ) : (
              <>
                <PurchaseItems purchase={purchase} onOpen={openItem} />
                <PurchaseTotal lines={purchase.lines} />
                <p>
                  <button
                    type="button"
                    data-help="change_all_items"
                    onClick={() => {
                      setChangedAll(null)
                      setChangingAll(purchase.id)
                    }}
                  >
                    Change all items...
                  </button>{' '}
                  {changedAll === purchase.id && (
                    <output className="status-line">All items changed.</output>
                  )}
                </p>
              </>
            )}

            {/* As on Receiving: the parcel that arrived whole. A split
                shipment is received line by line there ("Receive these"). */}
            {stillOrdered.length > 1 && (
              <p>
                <button
                  type="button"
                  onClick={() =>
                    setReceivingAll({
                      purchaseId: purchase.id,
                      ids: stillOrdered.map((line) => line.id),
                    })
                  }
                >
                  Receive all {stillOrdered.length} still ordered
                </button>
              </p>
            )}

            {changingAll === purchase.id && (
              <ChangeAllItems
                purchase={purchase}
                onChanged={closeChangeAll}
                onClose={() => setChangingAll(null)}
              />
            )}

            {deletingFor === purchase.id && (
              <DeletePurchase
                purchase={purchase}
                onDeleted={closeDeleted}
                onClose={() => setDeletingFor(null)}
              />
            )}

            {openAll && (
              <ModalDialog
                label={`Receive ${openAll.length} items on ${purchaseNumber(purchase.id)}`}
                onClose={() => closeReceiveAll()}
              >
                <h2>
                  All {openAll.length} items still ordered on{' '}
                  {purchaseNumber(purchase.id)}
                </h2>
                <ReceiptPanel
                  itemIds={openAll}
                  initial={lastReceipt}
                  onDone={closeReceiveAll}
                />
                <button
                  type="button"
                  className="link"
                  onClick={() => closeReceiveAll()}
                >
                  Close
                </button>
              </ModalDialog>
            )}

            {editing && (
              <ItemEditDialog
                key={editing}
                itemId={editing}
                onSaved={closeEditor}
                onChanged={reloadPurchase}
                onClose={closeEditor}
              />
            )}

            <AddItem
              // A purchase's own: a title typed for one is not the next one's.
              key={`items-${purchase.id}`}
              purchaseOrderId={purchase.id}
              // The server's rule (`listing_links.lot_page`): a lot's page,
              // never a marketplace's order or a shop's location page.
              orderUrl={purchase.lot_page ?? null}
              defaults={itemDefaults}
              defaultKind={purchase.default_item_kind ?? 'coin'}
              items={purchase.lines ?? []}
              likeId={lastOpened}
              onEntered={setLastOpened}
              onChanged={reloadPurchase}
              disabledReason={itemDisabledReason}
            />

            <div className="row purchase-actions">
              {/* A routed link, not a hard-coded shop path: the console mounts
                under basename "/management" (management/main.jsx), and a plain
                `href="/receiving?..."` would send the browser to the shop at
                the site root instead. */}
              <Link to={`/receiving?order=${purchase.id}`}>Receive these</Link>
              <button type="button" className="link" onClick={startAnother}>
                Start another purchase
              </button>
              <button
                type="button"
                className="link"
                data-help="delete_purchase"
                onClick={() => setDeletingFor(purchase.id)}
              >
                Delete purchase...
              </button>
              <form className="row" onSubmit={clonePurchase} data-help="clone_purchase">
                <label>
                  New order number{' '}
                  <input
                    value={cloneNumber}
                    onChange={(e) => setCloneNumber(e.target.value)}
                    maxLength={128}
                  />
                </label>
                <button type="submit" disabled={!cloneNumber.trim() || cloning}>
                  {cloning ? 'Cloning...' : 'Clone this purchase'}
                </button>
              </form>
            </div>
            {cloneError && <p className="error">{cloneError}</p>}
          </div>
        </HelpScope>
      </section>
    )
  }

  return (
    <section>
      <h1>Purchases</h1>
      <HelpScope>
        {/* Above the choice, not under one side of it: a linked purchase is
            asked for whichever side is showing. */}
        {deleted && <p role="status">Purchase {deleted} deleted.</p>}
        {pickError && <p className="error">{pickError}</p>}
        {linkLoading && (
          <p className="muted">Loading purchase {purchaseNumber(linkedOrder)}...</p>
        )}
        {/* The choice the page opens on comes first. */}
        <div className="filter-grid" data-help="purchase_mode">
          <label className="checkbox">
            <input
              type="radio"
              name="purchase-mode"
              value="new"
              checked={mode === 'new'}
              onChange={() => setMode('new')}
            />
            {/* */}
            Start a new purchase
          </label>
          <label className="checkbox">
            <input
              type="radio"
              name="purchase-mode"
              value="existing"
              checked={mode === 'existing'}
              onChange={() => setMode('existing')}
            />
            {/* */}
            Add to an existing purchase
          </label>
        </div>

        {mode === 'existing' && (
          <div className="admin-form">
            {ordersError && <p className="error">{ordersError}</p>}
            {!ordersError && !orders && <p className="muted">Loading...</p>}
            {orders && orders.length > 0 && (
              <label data-help="purchase_filter">
                Filter{/* */}
                <input
                  type="text"
                  value={orderFilter}
                  onChange={(e) => setOrderFilter(e.target.value)}
                  placeholder="Order number, vendor or seller"
                />
              </label>
            )}
            {orders && orders.length > 0 && (
              <label data-help="purchase_open_only" className="checkbox">
                <input
                  type="checkbox"
                  checked={openOnly}
                  onChange={(e) => setOpenOnly(e.target.checked)}
                />
                {/* */}
                Only purchases with items not yet received
              </label>
            )}
            {orders && (
              <ExistingPurchasePicker
                orders={orders}
                filterText={orderFilter}
                openOnly={openOnly}
                onPick={pickExisting}
              />
            )}
          </div>
        )}

        {mode === 'new' && (
          <form className="admin-form" onSubmit={createPurchase}>
            {purchaseError && <p className="error">{purchaseError}</p>}
            {vendorsError && <p className="error">{vendorsError}</p>}
            <div className="form-grid">
              <label data-help="vendor">
                Vendor{/* */}
                {vendors ? (
                  <VendorField
                    vendors={vendors}
                    value={form.vendor_id}
                    onChange={(id) =>
                      setForm((current) => ({ ...current, vendor_id: id }))
                    }
                    onVendorAdded={(created) =>
                      setVendors((v) =>
                        [...v, created].sort((a, b) => a.name.localeCompare(b.name)),
                      )
                    }
                  />
                ) : (
                  <span className="muted">Loading...</span>
                )}
              </label>
              <label data-help="order_number">
                Order number{/* */}
                <input
                  value={form.order_number}
                  onChange={set('order_number')}
                  onBlur={openEnteredOrder}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' || enteredOrders.length === 0) return
                    // Enter opens the purchase entered already: it does not
                    // create a second one.
                    e.preventDefault()
                    openEnteredOrder()
                  }}
                  placeholder="blank: the next Order-0001, ..."
                />
                {enteredOrders.length > 0 && (
                  <span className="notice">
                    Already entered:{' '}
                    {enteredOrders.map((order) => (
                      <button
                        key={order.id}
                        type="button"
                        className="link"
                        onClick={() => pickExisting(order.id)}
                      >
                        Open {order.order_number}, {order.vendor}
                        {order.ordered_on ? `, ${date(order.ordered_on)}` : ''}
                      </button>
                    ))}
                  </span>
                )}
              </label>
              <label data-help="ordered_on">
                Order date{/* */}
                <input
                  type="date"
                  value={form.ordered_on}
                  onChange={set('ordered_on')}
                />
              </label>
              <label data-help="source_url">
                Web address{/* */}
                <input
                  type="url"
                  placeholder="https://"
                  value={form.source_url}
                  onChange={set('source_url')}
                />
              </label>
              <label data-help="seller_id">
                Seller{/* */}
                <SellerField
                  value={form.seller_id}
                  onChange={(id) =>
                    setForm((current) => ({ ...current, seller_id: id }))
                  }
                />
              </label>
            </div>
            <label data-help="purchase_notes">
              Notes{/* */}
              <textarea rows={2} value={form.notes} onChange={set('notes')} />
            </label>
            <div className="row">
              <button type="submit" disabled={creating}>
                {creating ? 'Creating...' : 'Create purchase'}
              </button>
            </div>
            {askedNoVendor && !form.vendor_id && (
              <p className="error">Pick a vendor first: every purchase is from one.</p>
            )}
          </form>
        )}
      </HelpScope>
    </section>
  )
}
