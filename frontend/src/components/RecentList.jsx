import { RotateCcw, X } from 'lucide-react'
import { describeFormat } from '../lib/format.js'
import { recentKey } from '../lib/recents.js'
import Thumbnail from './Thumbnail.jsx'

export default function RecentList({ recents, onReuse, onRemove, onClear, disabled }) {
  if (!recents.length) return null
  return (
    <section aria-labelledby="recent-heading" className="mt-14">
      <div className="mb-2 flex items-center justify-between">
        <h2 id="recent-heading" className="text-base font-semibold">Recent conversions</h2>
        <button type="button" className="btn-quiet -mr-3" onClick={onClear}>Clear all</button>
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {recents.map((recent) => (
          <li key={recentKey(recent)} className="flex items-center gap-3 py-3">
            <Thumbnail src={recent.thumbnail} className="w-20 rounded-lg" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{recent.title ?? 'Untitled video'}</p>
              <p className="mt-0.5 text-sm text-muted">
                {describeFormat(recent.format, recent.quality)}
              </p>
            </div>
            <button
              type="button"
              className="btn-icon disabled:opacity-40"
              disabled={disabled}
              title="Use again"
              aria-label={`Use again: ${recent.title}`}
              onClick={() => onReuse(recent)}
            >
              <RotateCcw size={18} />
            </button>
            <button
              type="button"
              className="btn-icon -ml-2"
              title="Remove"
              aria-label={`Remove from list: ${recent.title}`}
              onClick={() => onRemove(recent)}
            >
              <X size={18} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
