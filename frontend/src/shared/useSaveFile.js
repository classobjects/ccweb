// (c) Copyright 2026 Nathaniel Mills
// Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
// SPDX-License-Identifier: Apache-2.0
import { useCallback, useEffect, useRef } from 'react'

/**
 * Hands a fetched file to the browser to save: `saveFile(blob, filename)`.
 *
 * A file that needs the session's token cannot be a plain link, so the page
 * fetches it (`binary` in `send`) and gives it here. The object URL is
 * released on the next save or on leaving -- not at once, which some browsers
 * do before the save has read it.
 */
export function useSaveFile() {
  const url = useRef(null)

  useEffect(
    () => () => {
      if (url.current) URL.revokeObjectURL(url.current)
    },
    [],
  )

  return useCallback((blob, filename) => {
    if (url.current) URL.revokeObjectURL(url.current)
    url.current = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url.current
    link.download = filename
    document.body.append(link)
    link.click()
    link.remove()
  }, [])
}
