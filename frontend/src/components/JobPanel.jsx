import { useEffect, useRef } from 'react'
import { CircleAlert, RotateCw } from 'lucide-react'
import { fileUrl } from '../api.js'
import { describeFormat } from '../lib/format.js'
import DownloadButton from './DownloadButton.jsx'
import ProgressBar from './ProgressBar.jsx'
import VideoPreview from './VideoPreview.jsx'

export default function JobPanel({ job, onDownload, onCancel, onRetry, onReset }) {
  const panel = useRef(null)
  const failed = job.status === 'error'
  // The button that was pressed is gone by now, so move focus here for keyboard users.
  useEffect(() => panel.current.focus(), [failed])

  const done = job.status === 'done'
  return (
    <section
      ref={panel}
      tabIndex={-1}
      aria-label={`Converting to ${describeFormat(job.format, job.quality)}`}
      className="animate-enter space-y-6 rounded-2xl border border-line bg-surface p-5 outline-none sm:p-6"
    >
      <VideoPreview video={job.video} />
      {failed ? (
        <p role="alert" className="flex items-start gap-2 text-danger">
          <CircleAlert size={20} className="mt-0.5 shrink-0" aria-hidden="true" />
          {job.error.message}
        </p>
      ) : (
        <ProgressBar status={job.status} percent={job.percent} speed={job.speed} eta={job.eta} />
      )}

      {done && (
        <div className="space-y-2">
          <DownloadButton href={fileUrl(job.id)} format={job.format} onClick={onDownload} />
          <button type="button" className="btn-quiet w-full" onClick={onReset}>Convert another</button>
        </div>
      )}
      {failed && (
        <div className="space-y-2">
          <button type="button" className="btn-primary" onClick={onRetry}>
            <RotateCw size={18} aria-hidden="true" />
            Try again
          </button>
          <button type="button" className="btn-quiet w-full" onClick={onReset}>Use a different link</button>
        </div>
      )}
      {!done && !failed && (
        <div className="flex items-center justify-between">
          <p className="text-sm text-muted">{describeFormat(job.format, job.quality)}</p>
          <button type="button" className="btn-quiet -mr-3" disabled={!job.id} onClick={onCancel}>
            Cancel
          </button>
        </div>
      )}
    </section>
  )
}
