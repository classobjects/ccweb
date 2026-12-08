// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useReference } from '../../../shared/reference-context'
import { withWords, zipWords } from './serialZipWords'

/**
 * The ZIP codes the serial starts or ends with, under the attributes: where
 * each lies, its Reserve Bank district, and whether that is the note's own
 * -- which earns District ZIP -- with a button that adds it to the
 * description. ZIP Code itself is never written there by the rules: more
 * than half of all notes carry one, so it is the person's choice.
 *
 * `zips` comes from the server (`serial_zips`), for the serial as shown;
 * `district` is the form's Reserve Bank letter.
 */
export default function SerialZipCodes({ zips, district, description, onDescribe }) {
  const districts = useReference('fed_district') ?? []
  if (!zips?.length) return null
  const named = (letter) =>
    districts.find((entry) => entry.code === letter)?.label ?? letter

  return (
    <div className="field" data-help="serial_zips">
      <span>Serial ZIP</span>
      <ul className="serial-zips">
        {zips.map((zip) => {
          const words = zipWords(zip)
          const own = Boolean(district) && zip.districts.includes(district)
          return (
            <li key={zip.code}>
              <strong>{zip.code}</strong> {zip.place}
              <span className="muted">
                {' - '}
                {[...zip.districts].map(named).join(' and ')}
                {own && ", the note's own district"}
              </span>{' '}
              <button
                type="button"
                className="link"
                disabled={(description ?? '').includes(zip.code)}
                onClick={() => onDescribe(withWords(description, words))}
              >
                Add to description
              </button>
            </li>
          )
        })}
      </ul>
      <span />
      <span />
    </div>
  )
}
