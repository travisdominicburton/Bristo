import { useEffect, useRef } from 'react'
import { Download, RotateCw, X } from 'lucide-react'
import { fileUrl } from '../api.js'
import { isFinished } from '../lib/batch.js'
import { describeFormat } from '../lib/format.js'

function describe(item) {
  if (item.status === 'error') return item.error.message
  if (item.status === 'downloading') return item.percent ? `Downloading, ${Math.floor(item.percent)}%` : 'Finding the best stream'
  return { starting: 'Waiting to start', queued: 'Waiting for a free slot', converting: 'Converting', done: 'Ready' }[item.status]
}

function Row({ item, onDownload, onRetry, onRemove }) {
  const name = item.title ?? item.url.replace('https://www.', '')
  const failed = item.status === 'error'
  const progress = { done: 100, converting: 100, downloading: item.percent }[item.status] ?? 0
  return (
    <li className="py-3">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium" title={name}>{name}</p>
          <p className={`mt-0.5 text-sm tabular-nums ${failed ? 'text-danger' : 'text-muted'}`}>{describe(item)}</p>
        </div>
        {item.status === 'done' && (
          <a
            href={fileUrl(item.id)}
            download
            className="btn-icon text-accent-text"
            title="Download"
            aria-label={`Download ${name}`}
            onClick={(event) => {
              event.preventDefault()
              onDownload(item)
            }}
          >
            <Download size={18} />
          </a>
        )}
        {failed && (
          <button type="button" className="btn-icon" title="Try again" aria-label={`Try again: ${name}`} onClick={() => onRetry(item.key)}>
            <RotateCw size={18} />
          </button>
        )}
        <button
          type="button"
          className="btn-icon -ml-2"
          title={isFinished(item) ? 'Remove' : 'Cancel'}
          aria-label={`${isFinished(item) ? 'Remove' : 'Cancel'}: ${name}`}
          onClick={() => onRemove(item.key)}
        >
          <X size={18} />
        </button>
      </div>
      {!isFinished(item) && (
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-raised" aria-hidden="true">
          <div
            className="h-full rounded-full bg-accent transition-[width] duration-300 ease-out"
            style={{ width: `${progress}%` }}
          />
        </div>
      )}
    </li>
  )
}

export default function BatchPanel({ items, saving, onDownload, onDownloadAll, onRetry, onRemove, onReset }) {
  const panel = useRef(null)
  // The button that was pressed is gone by now, so move focus here for keyboard users.
  useEffect(() => panel.current.focus(), [])

  const ready = items.filter((item) => item.status === 'done').length
  const working = items.some((item) => !isFinished(item))
  return (
    <section
      ref={panel}
      tabIndex={-1}
      aria-label="Your list"
      className="animate-enter space-y-4 rounded-2xl border border-line bg-surface p-5 outline-none sm:p-6"
    >
      <div className="flex items-baseline justify-between gap-4">
        <p role="status" className="font-semibold">{ready} of {items.length} ready</p>
        <p className="text-sm text-muted">{describeFormat(items[0].format, items[0].quality)}</p>
      </div>
      <ul className="divide-y divide-line border-y border-line">
        {items.map((item) => (
          <Row key={item.key} item={item} onDownload={onDownload} onRetry={onRetry} onRemove={onRemove} />
        ))}
      </ul>
      {ready > 0 && (
        <button type="button" className="btn-primary" disabled={saving} onClick={onDownloadAll}>
          <Download size={20} aria-hidden="true" />
          {ready === 1 ? 'Download 1 file' : `Download all ${ready} files`}
        </button>
      )}
      <button type="button" className="btn-quiet w-full" onClick={onReset}>
        {working ? 'Cancel the rest and start over' : 'Convert more'}
      </button>
    </section>
  )
}
