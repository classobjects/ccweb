// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0

/**
 * A picture, or the place one would be, with a SOLD band across it when the
 * entry has sold. The band is drawn over the picture rather than in place of
 * it, so a buyer still sees what sold; screen readers hear "Sold" once.
 */
export default function SoldFrame({ sold, className = '', children }) {
  return (
    <div className={`sold-frame ${className}`.trim()}>
      {children}
      {sold && <span className="sold-band">Sold</span>}
    </div>
  )
}
