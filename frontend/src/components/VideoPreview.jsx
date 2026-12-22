import { formatDuration } from '../lib/format.js'
import Thumbnail from './Thumbnail.jsx'

const ROW = 'flex gap-4 max-sm:flex-col sm:items-center'
const THUMB = 'w-full rounded-xl sm:w-52'

function Skeleton() {
  return (
    <div className={ROW} role="status">
      <span className="sr-only">Loading video details</span>
      <div className={`aspect-video shrink-0 animate-pulse bg-raised ${THUMB}`} />
      <div className="flex-1 space-y-3">
        <div className="h-5 w-full animate-pulse rounded bg-raised" />
        <div className="h-5 w-3/5 animate-pulse rounded bg-raised" />
        <div className="h-4 w-1/3 animate-pulse rounded bg-raised" />
      </div>
    </div>
  )
}

export default function VideoPreview({ video }) {
  if (!video) return <Skeleton />
  const duration = formatDuration(video.duration)
  return (
    <div className={`${ROW} animate-enter`}>
      <Thumbnail src={video.thumbnail} className={THUMB}>
        {duration && (
          <span className="absolute right-2 bottom-2 rounded-md bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white tabular-nums">
            <span className="sr-only">Duration </span>
            {duration}
          </span>
        )}
      </Thumbnail>
      <div className="min-w-0">
        <h2 className="line-clamp-2 text-lg leading-snug font-semibold break-words">
          {video.title ?? 'Untitled video'}
        </h2>
        {video.uploader && <p className="mt-1.5 truncate text-sm text-muted">{video.uploader}</p>}
      </div>
    </div>
  )
}
