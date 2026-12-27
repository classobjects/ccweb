// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useState } from 'react'

import { AccessLabel } from '../AccessLabel'
import { api } from '../api'
import HelpScope from '../HelpScope'
import ModalDialog from '../ModalDialog'
import { SaveButton } from '../SaveButton'
import { accel, useSaveShortcut } from '../shortcuts'
import { useGuardedSave } from '../useGuardedSave'
import SalesDescriptionEditor from './inventory/SalesDescriptionEditor'
import { isMoney } from '../../shared/cents'
import LotPhotos from './LotPhotos'

/**
 * Alt+letter for the fields of the lot form, as every other console edit
 * window has (`docs/system-administration.md`). No letter is D, E or F:
 * Chrome and Edge keep those for the address bar and menus on Windows. Save
 * is Ctrl+S, not a letter (`SaveButton.jsx`).
 */
const KEYS = {
  title: 't',
  description: 'i',
  price: 'p',
  year: 'y',
}

/**
 * The window that starts a lot, and the window that edits one.
 *
 * A new lot is a title and a description: it starts empty, and what it is
 * sold by -- its price, sales description, year and photographs -- is asked
 * once it has pieces to price and picture.
 *
 * `onLateSaved` gets a save that lands after the window was closed
 * (`useGuardedSave`).
 */
export default function LotForm({ lot, onSaved, onLateSaved, onClose }) {
  const [form, setForm] = useState({
    title: lot?.title ?? '',
    description: lot?.description ?? '',
    price: lot?.asking_price ?? '',
    year: String(lot?.year_made ?? ''),
    sales: lot?.sales_description ?? '',
  })
  const [photos, setPhotos] = useState(lot?.photos ?? [])
  const { error, setError, saving, send } = useGuardedSave(onSaved, onLateSaved)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  // `save` is a function declaration below, hoisted for the whole component
  // scope. Disabled while a save is in flight, so holding Ctrl+S cannot start
  // a second lot behind the first.
  useSaveShortcut(save, !saving)

  /**
   * The ids of the lot's photographs in order, the added ones uploaded.
   *
   * Each upload replaces its entry as it lands, so a save refused afterwards
   * and pressed again does not send the files again.
   */
  async function storedPhotos() {
    const ids = []
    for (const photo of photos) {
      if (!photo.file) {
        ids.push(photo.image_id)
        continue
      }
      const stored = await api.uploadLotImage(photo.file)
      ids.push(stored.id)
      setPhotos((current) =>
        current.map((each) =>
          each.key === photo.key
            ? {
                key: photo.key,
                image_id: stored.id,
                thumbnail_url: stored.thumbnail_url,
                image_url: stored.image_url,
              }
            : each,
        ),
      )
    }
    return ids
  }

  async function save() {
    const title = form.title.trim()
    const price = form.price.trim()
    const year = form.year.trim()
    if (title === '') {
      // Said here rather than left to the API, whose refusal for a blank
      // title is a schema complaint about `min_length` -- true, and no help
      // to someone who cleared the field.
      setError('A lot needs a title: it is what the offer and the shop call it.')
      return
    }
    if (price !== '' && !isMoney(price)) {
      setError('Price must be an amount like 189.00, or empty.')
      return
    }
    if (year !== '' && !/^[1-9][0-9]{0,3}$/.test(year)) {
      setError('Year made must be a year like 1964, or empty.')
      return
    }
    await send(async () => {
      if (!lot) return api.createLot({ title, description: form.description })
      return api.updateLot(lot.id, {
        title,
        // Sent as typed, including empty. `description` is NOT NULL on
        // the row; an empty string is how the wording is cleared.
        description: form.description,
        sales_description: form.sales,
        asking_price: price === '' ? null : price,
        year_made: year === '' ? null : Number(year),
        image_ids: await storedPhotos(),
        // The version the form loaded, as a number: `SalesLotUpdate.version`
        // is an `int` and Pydantic v2 does not coerce "3".
        version: lot.version,
      })
    })
  }

  const label = lot ? `Edit the lot ${lot.title}` : 'Start a new lot'

  return (
    <ModalDialog label={label} onClose={onClose} wide={Boolean(lot)}>
      <h2>{label}</h2>
      {error && <p className="error">{error}</p>}
      <HelpScope>
        <div className="filter-grid">
          <label data-help="lot_edit_title">
            <AccessLabel text="Title" accessKey={KEYS.title} />
            <input value={form.title} onChange={set('title')} {...accel(KEYS.title)} />
          </label>
          {lot && (
            <>
              <label data-help="lot_price">
                <AccessLabel text="Price" accessKey={KEYS.price} />
                <input
                  inputMode="decimal"
                  value={form.price}
                  onChange={set('price')}
                  {...accel(KEYS.price)}
                />
              </label>
              <label data-help="lot_year">
                <AccessLabel text="Year made" accessKey={KEYS.year} />
                <input
                  inputMode="numeric"
                  value={form.year}
                  onChange={set('year')}
                  {...accel(KEYS.year)}
                />
              </label>
            </>
          )}
          <label data-help="lot_description">
            <AccessLabel text="Description" accessKey={KEYS.description} />
            <textarea
              rows={3}
              value={form.description}
              onChange={set('description')}
              {...accel(KEYS.description)}
            />
          </label>
        </div>
        {lot && (
          <>
            <p className="muted">
              Its {lot.members.length} item(s) cost {lot.cost_basis} together.
            </p>
            <div className="field sales-field" data-help="lot_sales_description">
              <span>Sales description</span>
              <SalesDescriptionEditor
                value={form.sales}
                onChange={(sales) => setForm((current) => ({ ...current, sales }))}
              />
            </div>
            <LotPhotos members={lot.members} photos={photos} onChange={setPhotos} />
          </>
        )}
      </HelpScope>
      <div className="row">
        <SaveButton saving={saving} disabled={saving} onClick={save} />
        <button className="link" onClick={onClose}>
          Cancel
        </button>
      </div>
    </ModalDialog>
  )
}
