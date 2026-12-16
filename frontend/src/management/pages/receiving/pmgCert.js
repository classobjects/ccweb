// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Its own module, apart from FriedbergLookup.jsx: a component module that
// also exports a plain function defeats Fast Refresh.
import { isCurrencyKind } from '../../../shared/kinds'

//: PMG's page for one certificate, which the owner reads in the browser.
//: Nothing is fetched from it here (`docs/reference-data.md`).
const CERT_LOOKUP = 'https://www.pmgnotes.com/certlookup/'

//: A PMG certificate: seven digits and three, written with or without the
//: dash PMG's page puts between them (1234567-001).
const CERT = /^(\d{7})-?(\d{3})$/

//: PCGS's page for one banknote certificate: the number alone, no grade.
const PCGS_BANKNOTE_CERT = 'https://www.pcgs.com/banknotes/cert/'

/**
 * The address of PCGS's banknote page for the note's certificate, or null
 * when the note is not in a PCGS holder with a certificate of digits.
 */
export function pcgsCertUrl(item) {
  if (item?.grading_service !== 'PCGS') return null
  const numbers = Array.isArray(item.cert_numbers) ? item.cert_numbers : []
  const cert = numbers
    .map((number) => number.replace(/\s/g, ''))
    .find((number) => /^\d+$/.test(number))
  return cert ? `${PCGS_BANKNOTE_CERT}${cert}` : null
}

/**
 * The note's PMG certificate as PMG writes it (1234567-001), or null when
 * the note is not in a PMG holder with a certificate number.
 */
export function pmgCertNumber(item) {
  if (item?.grading_service !== 'PMG') return null
  const numbers = Array.isArray(item.cert_numbers) ? item.cert_numbers : []
  const cert = numbers
    .map((number) => CERT.exec(number.replace(/\s/g, '')))
    .find(Boolean)
  return cert ? `${cert[1]}-${cert[2]}` : null
}

/**
 * The address of PMG's verification page for the note's certificate, or
 * null when there is no PMG certificate or no grade.
 *
 * The page needs the grade in its address: a note grade's number
 * (`N30` -> 30). PMG shows nothing for the certificate alone.
 */
export function pmgCertUrl(item) {
  const cert = pmgCertNumber(item)
  const grade = /\d+/.exec(item?.grade ?? '')?.[0]
  return cert && grade ? `${CERT_LOOKUP}${cert}/${grade}/` : null
}

//: PCGS's page for one coin certificate: the number alone, no grade.
const PCGS_COIN_CERT = 'https://www.pcgs.com/cert/'

//: NGC's page for one coin certificate, which needs the grade as PMG's does.
const NGC_CERT_LOOKUP = 'https://www.ngccoin.com/certlookup/'

//: An NGC certificate: seven digits and three, or six and three on an older
//: holder, with or without the dash (app.ngc_cert).
const NGC_CERT = /^(\d{6,7})-?(\d{3})$/

/**
 * The address of PCGS's page for a coin's certificate, or null when the
 * coin is not in a PCGS holder with a certificate of digits.
 */
export function pcgsCoinCertUrl(item) {
  const banknote = pcgsCertUrl(item)
  return banknote ? banknote.replace(PCGS_BANKNOTE_CERT, PCGS_COIN_CERT) : null
}

/**
 * The address of NGC's page for a coin's certificate, or null when there is
 * no NGC certificate or no grade. The grade's number (`69+` -> 69) is part
 * of the address.
 */
export function ngcCertUrl(item) {
  if (item?.grading_service !== 'NGC') return null
  const numbers = Array.isArray(item.cert_numbers) ? item.cert_numbers : []
  const cert = numbers
    .map((number) => NGC_CERT.exec(number.replace(/\s/g, '')))
    .find(Boolean)
  const grade = /\d+/.exec(item.grade ?? '')?.[0]
  return cert && grade ? `${NGC_CERT_LOOKUP}${cert[1]}-${cert[2]}/${grade}/` : null
}

/**
 * The address of the grader's own page for the item's certificate, or null
 * when its grader has none known here: PMG's or PCGS's for a note, PCGS's
 * or NGC's for anything else.
 */
export function graderCertUrl(item) {
  return isCurrencyKind(item.item_kind)
    ? (pmgCertUrl(item) ?? pcgsCertUrl(item))
    : (pcgsCoinCertUrl(item) ?? ngcCertUrl(item))
}
