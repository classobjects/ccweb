// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from 'vitest'

import { pmgCertNumber, pmgCertUrl } from './pmgCert'

const pmg = (more) => ({
  grading_service: 'PMG',
  cert_numbers: ['1234567001'],
  ...more,
})

describe('pmgCertUrl', () => {
  it("opens PMG's page for the certificate and grade on the holder", () => {
    expect(pmgCertUrl(pmg({ grade: 'N30' }))).toBe(
      'https://www.pmgnotes.com/certlookup/1234567-001/30/',
    )
  })

  it('takes the number as typed: a dash already in it, or spaces', () => {
    expect(pmgCertUrl(pmg({ grade: 'N64', cert_numbers: ['1234567-001'] }))).toBe(
      'https://www.pmgnotes.com/certlookup/1234567-001/64/',
    )
    expect(pmgCertUrl(pmg({ grade: 'N64', cert_numbers: [' 1234567 001 '] }))).toBe(
      'https://www.pmgnotes.com/certlookup/1234567-001/64/',
    )
  })

  it('has no address without a grade: PMG shows no page for the cert alone', () => {
    expect(pmgCertUrl(pmg({ grade: null }))).toBe(null)
    expect(pmgCertUrl(pmg({ grade: '' }))).toBe(null)
    expect(pmgCertNumber(pmg({ grade: null }))).toBe('1234567-001')
  })

  it("is offered only for a PMG holder's certificate", () => {
    expect(pmgCertUrl(pmg({ grading_service: 'PCGS', grade: 'N58' }))).toBe(null)
    expect(pmgCertUrl(pmg({ cert_numbers: [] }))).toBe(null)
    expect(pmgCertUrl(pmg({ cert_numbers: ['PMG-123'] }))).toBe(null)
    expect(pmgCertUrl(undefined)).toBe(null)
    expect(pmgCertNumber(pmg({ grading_service: 'PCGS' }))).toBe(null)
    expect(pmgCertNumber(pmg({ cert_numbers: '' }))).toBe(null)
  })
})
