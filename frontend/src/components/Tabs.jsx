import { useEffect, useState } from 'react'

const TAB = 'rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap transition sm:px-3.5'

/** Links to the kit maker's pages. Hidden when the converter runs on its own. */
export default function Tabs() {
  const [hasKits, setHasKits] = useState(false)

  useEffect(() => {
    const abort = new AbortController()
    fetch('/api/kits', { signal: abort.signal })
      .then((r) => setHasKits(r.ok && r.headers.get('content-type')?.includes('json') === true))
      .catch(() => {})
    return () => abort.abort()
  }, [])

  if (!hasKits) return null
  return (
    <nav aria-label="Pages" className="order-last flex w-full gap-1 rounded-xl sm:order-none sm:w-auto border border-line bg-surface p-1">
      <a href="/" aria-current="page" className={`${TAB} bg-raised text-text`}>
        MP3 / MP4
      </a>
      <a href="/kits" className={`${TAB} text-muted hover:text-text`}>
        BandLab kits
      </a>
      <a href="/songs" className={`${TAB} text-muted hover:text-text`}>
        Kit to song
      </a>
    </nav>
  )
}
