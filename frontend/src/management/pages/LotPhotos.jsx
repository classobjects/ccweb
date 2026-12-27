// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import EnlargeableImage from '../EnlargeableImage'
import { useImageDrop } from '../useImageDrop'

/**
 * The photographs of a sales lot: chosen from its pieces' own, or added here.
 *
 * `photos` is the lot's list in order, the first the main one. An entry is
 * `{image_id, thumbnail_url, image_url}` for a stored photograph, or
 * `{key, file}` for one added here, which the form uploads on Save. Nothing
 * here writes: every change goes to `onChange`, which takes the new list or
 * a function of the current one.
 */
export default function LotPhotos({ members, photos, onChange }) {
  const chosen = new Set(photos.map((photo) => photo.image_id))
  // One photograph may be filed on two pieces: it is offered once.
  const seen = new Set()
  const pieces = members
    .map((member) => ({
      member,
      photos: (member.photos ?? []).filter((photo) => {
        if (seen.has(photo.image_id)) return false
        seen.add(photo.image_id)
        return true
      }),
    }))
    .filter((piece) => piece.photos.length > 0)

  const drop = useImageDrop({
    onImages: (files) =>
      onChange((current) => [
        ...current,
        ...files.map((file, index) => ({ key: `${Date.now()}-${index}`, file })),
      ]),
  })

  const takeOff = (index) => onChange(photos.filter((_, place) => place !== index))

  function moveTo(index, place) {
    const next = [...photos]
    const [photo] = next.splice(index, 1)
    next.splice(place, 0, photo)
    onChange(next)
  }

  function tick(photo, checked) {
    onChange(
      checked
        ? [...photos, photo]
        : photos.filter((each) => each.image_id !== photo.image_id),
    )
  }

  return (
    <div className="photos-panel lot-photos" data-help="lot_photos">
      <h3>Photographs of the lot</h3>
      {photos.length === 0 && (
        <p className="muted">
          None chosen. A marketplace takes no listing without one.
        </p>
      )}
      <ol className="photo-list">
        {photos.map((photo, index) => {
          const name = `photo ${index + 1}`
          return (
            <li key={photo.key ?? photo.image_id}>
              {photo.file ? (
                <span>{photo.file.name} -- not saved yet</span>
              ) : (
                <EnlargeableImage
                  src={photo.thumbnail_url}
                  largeSrc={photo.image_url}
                  alt={`Lot ${name}`}
                />
              )}
              {index === 0 ? (
                <span className="primary-marker">Main</span>
              ) : (
                <>
                  <button type="button" onClick={() => moveTo(index, 0)}>
                    Make main ({name})
                  </button>
                  <button type="button" onClick={() => moveTo(index, index - 1)}>
                    Earlier ({name})
                  </button>
                </>
              )}
              <button type="button" onClick={() => takeOff(index)}>
                Take off ({name})
              </button>
            </li>
          )
        })}
      </ol>
      <div
        className={`photo-drop${drop.dragActive ? ' photo-drop-active' : ''}`}
        // A click focuses the area, so a paste lands in it.
        tabIndex={-1}
        aria-label="Add an image: drag one here, or paste one with Ctrl+V"
        {...drop.target}
      >
        <label>
          Add photographs{/* */}
          <input type="file" accept="image/*" multiple onChange={drop.onFileInput} />
        </label>
        <p className="muted">
          Choose files, drag them here, or paste an image (Ctrl+V).
        </p>
        {drop.pickError && <p className="error">{drop.pickError}</p>}
      </div>
      {pieces.length > 0 && <h3>From its pieces</h3>}
      {pieces.map(({ member, photos: own }) => (
        <div key={member.inventory_item_id}>
          <p>
            <span className="mono">{member.item_code}</span> {member.title}
          </p>
          <ul className="photo-list">
            {own.map((photo, index) => {
              const name = `${member.item_code} photo ${index + 1}`
              return (
                <li key={photo.image_id}>
                  <EnlargeableImage
                    src={photo.thumbnail_url}
                    largeSrc={photo.image_url}
                    alt={name}
                  />
                  <label className="checkbox">
                    <input
                      type="checkbox"
                      checked={chosen.has(photo.image_id)}
                      onChange={(e) => tick(photo, e.target.checked)}
                    />
                    Use {name}
                  </label>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </div>
  )
}
