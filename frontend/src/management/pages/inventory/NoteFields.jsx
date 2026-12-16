// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { Fragment } from 'react'

import {
  BANK_FIELDS,
  BEARER_BOND,
  PRINTING_FACILITIES,
  bankFieldsOfType,
  noteFieldAsked,
} from '../../../shared/kinds'
import { ReferenceSelect } from '../../../shared/reference'
import { AccessLabel } from '../../AccessLabel'
import { FIELD_HELP } from '../../fieldHelp'
import { faceFromDenomination, fancyCheckerUrl, starLookupUrl } from '../../mcc-links'
import { accel } from '../../shortcuts'

//: A note's own classifiers. Letters are scarce by here: only Reserve
//: Bank's label holds one that is still free.
const NOTE_CLASSIFIERS = [
  ['Note type', 'note_type', 'note_type', null],
  ['Seal color', 'seal_color', 'seal_color', null],
  ['Signatures', 'signature_combination', 'signature_combination', null],
  ['Reserve Bank', 'fed_district', 'fed_district', 'b'],
]

const NOTE_TEXT_FIELDS = [
  ['Series year', 'series_year', 'number'],
  ['Series letter', 'series_letter', 'text'],
  ['Serial number', 'serial_number', 'text'],
  // `E82`, `153`, or `FW E82` for a Fort Worth note; the server stores it
  // one way and reads the printing location from it (app.plates).
  ['Face plate', 'face_plate_number', 'text'],
  ['Back plate', 'back_plate_number', 'text'],
]

//: What the owner reads off mycurrencycollection.com and types in, each
//: beside the lookup it is read from: the Coolness Index (0 to 100, two
//: decimal places) from Check serial, a star run's size from Star note lookup.
const NOTE_RECORDED_FIELDS = {
  coolness_index: ['Coolness index', { min: 0, max: 100, step: 0.01 }],
  star_run_size: ['Star run size', { min: 1, step: 1 }],
}

//: A National Bank Note's bank, typed as PMG's cert page names it ("The
//: First NB Adairville Kentucky"): the charter is a number, the bank and its
//: town free text, each as long as the server keeps.
const BANK_BOXES = {
  charter_number: ['Charter number', { type: 'number', min: 1, max: 99999, step: 1 }],
  bank_name: ['Bank name', { type: 'text', maxLength: 200 }],
  bank_town: ['Bank town', { type: 'text', maxLength: 100 }],
}

const isSet = (v) => v !== '' && v != null

/**
 * The bank boxes the form shows. A National Bank Note is asked its charter,
 * bank and town; a Federal Reserve Bank Note its bank and town. A note with
 * no type yet is asked all three once it is given a brown seal, as the 1929
 * Nationals and Federal Reserve Bank Notes carry -- a brown-seal Hawaii
 * Federal Reserve Note has its type and is not. A box that holds a value
 * is shown whatever the type, so one recorded before the type was corrected
 * can be seen and cleared.
 */
function bankFieldsFor(value) {
  const type = value('note_type')
  const asked =
    !isSet(type) && value('seal_color') === 'brown'
      ? BANK_FIELDS
      : bankFieldsOfType(type)
  return BANK_FIELDS.filter((key) => asked.includes(key) || isSet(value(key)))
}

/**
 * The row under the serial: the two mycurrencycollection.com lookups, as
 * links styled as buttons that open a new tab -- Check serial for a serial
 * with eight digits, Star note lookup for one with a star; neither is shown
 * when it has nothing to look up -- each followed by the box for what is read
 * there: the Coolness index after Check serial, the Star run size after Star
 * note lookup. The boxes are there whether or not a lookup is.
 */
function SerialLookups({ serial, denomination, seriesYear, recorded }) {
  const fancy = fancyCheckerUrl(serial)
  const star = starLookupUrl({
    face: faceFromDenomination(denomination),
    seriesYear,
    serial,
  })
  return (
    <span className="lookup-links">
      {fancy && (
        <a
          className="button-link"
          href={fancy}
          target="_blank"
          rel="noopener noreferrer"
          data-help="check_serial_link"
          title={FIELD_HELP.check_serial_link.text}
        >
          Check serial
        </a>
      )}
      {recorded('coolness_index')}
      {star && (
        <a
          className="button-link"
          href={star}
          target="_blank"
          rel="noopener noreferrer"
          data-help="star_lookup_link"
          title={FIELD_HELP.star_lookup_link.text}
        >
          Star note lookup
        </a>
      )}
      {recorded('star_run_size')}
    </span>
  )
}

/**
 * The item editor's rows for a banknote's own fields: what identifies it
 * first -- series, serial, plates, where it was printed -- then what follows
 * from those facts: its note type, seal, signatures and Reserve Bank.
 *
 * `value(key)` is a field's value as the form shows it; `set(key)` is a text
 * box's change handler, `setNumber(key)` a number box's, and
 * `setField(key, value)` sets one outright. `side(key, column)` is the
 * editor's third grid cell: what the lot claimed, and whether the facts
 * filled the value in.
 */
export default function NoteFields({ value, set, setNumber, setField, side }) {
  // A field the note's type is not asked for -- a bond's seal -- is shown
  // only while it holds a value, so one recorded before can be cleared.
  const shown = (key) => noteFieldAsked(value('note_type'), key) || isSet(value(key))
  // A bond's number is not a federal serial: no lookup reads it.
  const lookups =
    value('note_type') !== BEARER_BOND ||
    isSet(value('coolness_index')) ||
    isSet(value('star_run_size'))
  // Typed from mycurrencycollection.com's lookups; never filled in.
  const recorded = (key) => {
    const [label, props] = NOTE_RECORDED_FIELDS[key]
    return (
      <label className="lookup-field" data-help={key}>
        <span>{label}</span>
        <input type="number" {...props} value={value(key)} onChange={setNumber(key)} />
        {side(key, key)}
      </label>
    )
  }
  return (
    <>
      {NOTE_TEXT_FIELDS.filter(([, key]) => shown(key)).map(([label, key, type]) => (
        <Fragment key={key}>
          <label className="field" data-help={key}>
            <span>{label}</span>
            <input
              type={type}
              value={value(key)}
              onChange={type === 'number' ? setNumber(key) : set(key)}
            />
            {side(key, key)}
            <span />
          </label>
          {/* Outside the label: a link inside it would join the box's name. */}
          {key === 'serial_number' && lookups && (
            <SerialLookups
              serial={value('serial_number')}
              denomination={value('denomination')}
              seriesYear={value('series_year')}
              recorded={recorded}
            />
          )}
        </Fragment>
      ))}
      {/* Read from the face plate when there is one -- FW before it is
          Fort Worth -- so set here only for a note with none. */}
      {shown('printing_facility') && (
        <label className="field" data-help="printing_facility">
          <span>Printed at</span>
          <select
            value={value('printing_facility') || ''}
            onChange={(e) => setField('printing_facility', e.target.value || null)}
          >
            <option value="">--</option>
            {PRINTING_FACILITIES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
          {side('printing_facility', 'printing_facility')}
          <span />
        </label>
      )}
      {NOTE_CLASSIFIERS.filter(([, key]) => shown(key)).map(
        ([label, key, table, letter]) => (
          <label key={key} className="field" data-help={key}>
            <AccessLabel text={label} accessKey={letter} />
            <ReferenceSelect
              table={table}
              value={value(key)}
              onChange={set(key)}
              allowAdd={false}
              {...accel(letter)}
            />
            {side(key, `${key}_id`)}
            <span />
          </label>
        ),
      )}
      {/* After the classifiers: the note type among them is what asks. */}
      {bankFieldsFor(value).map((key) => {
        const [label, props] = BANK_BOXES[key]
        return (
          <label key={key} className="field" data-help={key}>
            <span>{label}</span>
            <input
              {...props}
              value={value(key)}
              onChange={props.type === 'number' ? setNumber(key) : set(key)}
            />
            {side(key, key)}
            <span />
          </label>
        )
      })}
    </>
  )
}
