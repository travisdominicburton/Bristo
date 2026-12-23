import { formatDuration, formatSpeed } from '../lib/format.js'

const LABELS = {
  starting: 'Starting',
  queued: 'Waiting for a free slot',
  downloading: 'Downloading',
  converting: 'Converting',
  done: 'Done',
  uploading: 'Uploading',
  reading: 'Finding the tempo',
  separating: 'Separating instruments',
  drums: 'Splitting the drums',
  instruments: 'Splitting bass and melodies',
  notes: 'Writing out the notes',
  packing: 'Packing the files',
  checking: 'Checking every file',
}
const MEASURED = ['downloading', 'separating', 'drums', 'instruments', 'notes', 'packing', 'checking']

export default function ProgressBar({ status, percent = 0, speed, eta }) {
  const looking = status === 'downloading' && percent === 0
  const label = looking ? 'Finding the best stream' : LABELS[status]
  const indeterminate = looking || !MEASURED.includes(status)
  const showPercent = status === 'done' || !indeterminate
  const details = status === 'downloading' && !looking
    ? [formatSpeed(speed), eta != null && `${formatDuration(eta)} left`].filter(Boolean)
    : []

  return (
    <div>
      <div className="mb-3 flex items-end justify-between gap-4">
        <div>
          <p role="status" className="text-sm font-medium text-muted">{label}</p>
          <p className="mt-1 text-4xl leading-none font-semibold tracking-tight tabular-nums">
            {showPercent ? `${Math.floor(percent)}%` : <span className="text-muted">···</span>}
          </p>
        </div>
        <p className="flex flex-col text-right text-sm text-muted tabular-nums">
          {details.map((detail) => <span key={detail}>{detail}</span>)}
        </p>
      </div>
      <div
        role="progressbar"
        aria-label="Conversion progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={showPercent ? Math.floor(percent) : undefined}
        aria-valuetext={showPercent ? undefined : label}
        className="h-2.5 overflow-hidden rounded-full bg-raised"
      >
        {status !== 'done' && indeterminate ? (
          <div className="h-full w-2/5 animate-sweep rounded-full bg-accent" />
        ) : (
          <div
            className="h-full rounded-full bg-accent transition-[width] duration-300 ease-out"
            style={{ width: `${percent}%` }}
          />
        )}
      </div>
    </div>
  )
}
