// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
// Its own module, apart from FriedbergLookup.jsx: a component module that
// also exports a plain function defeats Fast Refresh.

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
