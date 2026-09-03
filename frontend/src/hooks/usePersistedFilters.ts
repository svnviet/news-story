import { useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'

/**
 * Wraps useSearchParams so filter selections survive a full page reload or
 * a fresh visit (via localStorage), not just SPA back-navigation (which
 * already preserves them through browser history). `page` is deliberately
 * never persisted -- restoring straight to a stale page number could land
 * on an empty page for the newly-restored filters.
 *
 * storageKey should be unique per page (e.g. "dashboard-filters") so
 * different filtered lists don't clobber each other's cache.
 */
export function usePersistedFilters(storageKey: string) {
  const [params, setParams] = useSearchParams()
  const initializedRef = useRef(false)

  // Restore once on mount, before anything gets saved -- only when the URL
  // itself carries no filters (a direct/shared link with query params
  // already present always wins over whatever was cached before).
  useEffect(() => {
    if (initializedRef.current) return
    if ([...params].length === 0) {
      const saved = localStorage.getItem(storageKey)
      if (saved) {
        const next = new URLSearchParams(saved)
        next.delete('page')
        setParams(next, { replace: true })
        return // wait for the resulting re-render before marking initialized
      }
    }
    initializedRef.current = true
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  useEffect(() => {
    if (!initializedRef.current) return
    const toSave = new URLSearchParams(params)
    toSave.delete('page')
    localStorage.setItem(storageKey, toSave.toString())
  }, [params, storageKey])

  // react-router always renders the root route ("/") under a basename as
  // "<basename>/" -- e.g. "/news-story/?date_from=...", not
  // "/news-story?date_from=...". Cosmetic only (both resolve to the same
  // route), but visible in the address bar and shared links. Strip it via
  // history.replaceState directly, bypassing react-router's own navigation
  // so this never fights the SPA router or adds a history entry.
  useEffect(() => {
    const { pathname, search, hash } = window.location
    if (pathname.length > 1 && pathname.endsWith('/')) {
      window.history.replaceState(window.history.state, '', pathname.slice(0, -1) + search + hash)
    }
  }, [params])

  return [params, setParams] as const
}
