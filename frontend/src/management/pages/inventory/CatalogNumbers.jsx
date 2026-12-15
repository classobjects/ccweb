// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { ReferenceSelect } from '../../../shared/reference'
import { useReference } from '../../../shared/reference-context'

/**
 * The item's catalog numbers in the editor: one row each, a catalog picked
 * from the `catalog` list and the number typed as that catalog prints it
 * (Criswell NC-125, KM 112). Rows are added and removed here and saved with
 * the item; a row left with no number is dropped when the save is sent
 * (`catalogNumbersCleaned`, in catalogNumberRows.js). A note's Friedberg
 * number is not one of these.
 *
 * `numbers` is the form's list of `{catalog, number}`; `onChange` takes the
 * whole new list.
 */
export default function CatalogNumbers({ numbers, onChange }) {
  const catalogs = useReference('catalog')
  const rows = numbers ?? []
  const update = (index, change) =>
    onChange(rows.map((row, i) => (i === index ? { ...row, ...change } : row)))

  return (
    <div data-help="catalog_numbers">
      {rows.map((row, index) => (
        // By position: two rows may hold the same catalog and number while
        // one is being typed.
        <div className="field" key={index}>
          <span>{index === 0 ? 'Catalog numbers' : ''}</span>
          <div className="catalog-number-input">
            <ReferenceSelect
              table="catalog"
              value={row.catalog}
              allowBlank={false}
              label={`Catalog of number ${index + 1}`}
              typeToFind
              onChange={(e) => update(index, { catalog: e.target.value })}
            />
            <input
              aria-label={`Catalog number ${index + 1}`}
              value={row.number}
              placeholder="NC-125"
              onChange={(e) => update(index, { number: e.target.value })}
            />
          </div>
          <button
            type="button"
            className="link"
            onClick={() => onChange(rows.filter((_, i) => i !== index))}
          >
            Remove
          </button>
        </div>
      ))}
      <div className="field">
        <span>{rows.length === 0 ? 'Catalog numbers' : ''}</span>
        <span>
          <button
            type="button"
            onClick={() =>
              onChange([...rows, { catalog: catalogs?.[0]?.code ?? '', number: '' }])
            }
          >
            Add catalog number
          </button>
        </span>
        <span />
      </div>
    </div>
  )
}
