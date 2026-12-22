export function formatDuration(seconds) {
  if (seconds == null) return ''
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = String(total % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`
}

export function formatSpeed(bytesPerSecond) {
  if (!bytesPerSecond) return ''
  const mb = bytesPerSecond / 1024 / 1024
  return mb >= 1 ? `${mb.toFixed(1)} MB/s` : `${Math.max(1, Math.round(mb * 1024))} KB/s`
}

export const FORMATS = {
  mp3: { label: 'MP3', kind: 'Audio', qualities: ['128', '192', '320'], unit: ' kbps', initial: '192' },
  mp4: { label: 'MP4', kind: 'Video', qualities: ['480', '720', '1080'], unit: 'p', initial: '720' },
}

export const describeFormat = (format, quality) =>
  `${FORMATS[format].label}, ${quality}${FORMATS[format].unit}`
