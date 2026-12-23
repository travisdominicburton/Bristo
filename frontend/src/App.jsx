import { useCallback, useEffect, useRef, useState } from 'react'
import { createJob, deleteJob, fileExists, fileUrl, getMetadata, watchJob } from './api.js'
import FormatPicker from './components/FormatPicker.jsx'
import JobPanel from './components/JobPanel.jsx'
import ModeTabs from './components/ModeTabs.jsx'
import Rebuild from './components/Rebuild.jsx'
import RecentList from './components/RecentList.jsx'
import ThemeToggle from './components/ThemeToggle.jsx'
import Toasts from './components/Toasts.jsx'
import UrlInput from './components/UrlInput.jsx'
import VideoPreview from './components/VideoPreview.jsx'
import { FORMATS } from './lib/format.js'
import { addRecent, loadRecents, recentKey, saveRecents } from './lib/recents.js'
import { readLink } from './lib/youtube.js'

const IDLE = { status: 'idle' }
const TYPING_PAUSE_MS = 400

const readMode = () => (window.location.hash === '#rebuild' ? 'rebuild' : 'convert')

export default function App() {
  const [mode, setMode] = useState(readMode)
  const [text, setText] = useState('')
  const [lookup, setLookup] = useState(IDLE)
  const [attempt, setAttempt] = useState(0)
  const [format, setFormat] = useState('mp3')
  const [qualities, setQualities] = useState({ mp3: FORMATS.mp3.initial, mp4: FORMATS.mp4.initial })
  const [job, setJob] = useState(null)
  const [recents, setRecents] = useState(loadRecents)
  const [toasts, setToasts] = useState([])
  const input = useRef(null)
  const quality = qualities[format]

  const notify = useCallback((kind, message) => {
    // Replace a toast that says the same thing instead of stacking copies.
    setToasts((all) => [
      ...all.filter((t) => t.message !== message),
      { id: crypto.randomUUID(), kind, message },
    ].slice(-3))
  }, [])
  const dismiss = useCallback((id) => setToasts((all) => all.filter((t) => t.id !== id)), [])

  useEffect(() => saveRecents(recents), [recents])

  useEffect(() => {
    const follow = () => setMode(readMode())
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])

  function changeText(value) {
    setText(value)
    const link = value.trim() && readLink(value)
    setLookup(link?.url ? { status: 'loading' } : IDLE)
  }

  // Look the video up once typing pauses, dropping any answer for an older link.
  useEffect(() => {
    if (!text.trim()) return
    const abort = new AbortController()
    const timer = setTimeout(async () => {
      const link = readLink(text)
      if (link.error) {
        setLookup({ status: 'error', message: link.error })
        return
      }
      try {
        const video = await getMetadata(link.url, abort.signal)
        setLookup({ status: 'ready', url: link.url, video })
      } catch (error) {
        if (abort.signal.aborted) return
        setLookup({ status: 'error', message: error.message, canRetry: true })
        if (error.code === 'offline' || error.code === 'network') notify('error', error.message)
      }
    }, TYPING_PAUSE_MS)
    return () => {
      clearTimeout(timer)
      abort.abort()
    }
  }, [text, attempt, notify])

  function retryLookup() {
    setLookup({ status: 'loading' })
    setAttempt((n) => n + 1)
  }

  async function pasteFromClipboard() {
    try {
      const pasted = (await navigator.clipboard.readText()).trim()
      if (pasted) changeText(pasted)
      else notify('error', 'Your clipboard is empty. Copy a YouTube link first.')
    } catch {
      notify('error', "Your browser didn't allow clipboard access. Paste with Ctrl+V instead.")
    }
    input.current?.focus()
  }

  const stopWatching = useRef(() => {})
  useEffect(() => () => stopWatching.current(), [])

  async function startJob({ url, format, quality, video }) {
    const key = crypto.randomUUID()
    setJob({ key, url, format, quality, video, status: 'starting' })

    function update(change) {
      setJob((j) => (j?.key === key ? { ...j, ...change } : j))
      if (change.status === 'done') {
        const { title, thumbnail } = video
        setRecents((all) => addRecent(all, { url, format, quality, title, thumbnail }))
        notify('success', 'Your file is ready to download.')
      } else if (change.status === 'error') {
        notify('error', change.error.message)
      }
    }

    try {
      const id = await createJob(url, format, quality)
      update({ id })
      stopWatching.current = watchJob(id, update)
    } catch (error) {
      update({ status: 'error', error: { code: error.code, message: error.message } })
    }
  }

  function submit(event) {
    event.preventDefault()
    if (lookup.status === 'ready') {
      startJob({ url: lookup.url, format, quality, video: lookup.video })
    } else if (!text.trim()) {
      setLookup({ status: 'error', message: 'Paste a YouTube link first.' })
      input.current.focus()
    } else if (lookup.canRetry) {
      retryLookup()
    } else {
      input.current.focus()
    }
  }

  // Check first: following the link to a deleted file would replace the page with an error.
  async function download(event) {
    event.preventDefault()
    try {
      if (await fileExists(job.id)) {
        window.location.assign(fileUrl(job.id))
        return
      }
      const error = { code: 'expired', message: 'This file has been deleted. Convert it again to download it.' }
      setJob((j) => (j?.key === job.key ? { ...j, status: 'error', error } : j))
    } catch (error) {
      notify('error', error.message)
    }
  }

  function cancel() {
    stopWatching.current()
    // The job may have just finished or expired. Either way there is nothing left to stop.
    deleteJob(job.id).catch(() => {})
    setJob(null)
  }

  function reset() {
    setJob(null)
    changeText('')
  }

  function reuse(recent) {
    setJob(null)
    setFormat(recent.format)
    setQualities((q) => ({ ...q, [recent.format]: recent.quality }))
    changeText(recent.url)
    if (recent.url === text) retryLookup()
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const running = job && job.status !== 'done' && job.status !== 'error'
  const showPreview = lookup.status === 'loading' || lookup.status === 'ready'

  return (
    <div className="mx-auto flex min-h-dvh max-w-2xl flex-col px-4 sm:px-6">
      <header className="flex h-18 items-center justify-between">
        <p className="flex items-center gap-2.5 font-semibold tracking-tight">
          <img src="/favicon.svg" alt="" className="size-7" />
          <span className="max-sm:sr-only">YT2MP3</span>
        </p>
        <ModeTabs mode={mode} />
        <ThemeToggle />
      </header>

      {/* Both stay on the page, so switching doesn't lose a running job. */}
      <main hidden={mode !== 'rebuild'} className="flex-1 pt-10 pb-16 sm:pt-20">
        <Rebuild notify={notify} />
      </main>
      <main hidden={mode !== 'convert'} className="flex-1 pt-10 pb-16 sm:pt-20">
        <h1 className="mb-8 text-center text-3xl font-semibold tracking-tight text-balance sm:mb-10 sm:text-5xl">
          YouTube to MP3 or MP4
        </h1>

        {job ? (
          <JobPanel
            key={job.key}
            job={job}
            onDownload={download}
            onCancel={cancel}
            onRetry={() => startJob(job)}
            onReset={reset}
          />
        ) : (
          <form onSubmit={submit} noValidate>
            <UrlInput
              ref={input}
              value={text}
              onChange={changeText}
              onPasteClick={pasteFromClipboard}
              error={lookup.status === 'error' ? lookup.message : null}
              onRetry={lookup.canRetry ? retryLookup : null}
            />
            <div
              className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${
                showPreview ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'
              }`}
            >
              <div className="overflow-hidden">
                {showPreview && (
                  <div className="mt-4 rounded-2xl border border-line bg-surface p-4">
                    <VideoPreview video={lookup.video} />
                  </div>
                )}
              </div>
            </div>
            <div className="mt-6 space-y-6">
              <FormatPicker
                format={format}
                quality={quality}
                onFormat={setFormat}
                onQuality={(value) => setQualities((q) => ({ ...q, [format]: value }))}
              />
              <button type="submit" className="btn-primary" disabled={lookup.status === 'loading'}>
                {lookup.status === 'loading' ? 'Loading video' : 'Convert'}
              </button>
            </div>
          </form>
        )}

        <RecentList
          recents={recents}
          disabled={Boolean(running)}
          onReuse={reuse}
          onRemove={(r) => setRecents((all) => all.filter((x) => recentKey(x) !== recentKey(r)))}
          onClear={() => setRecents([])}
        />
      </main>

      <footer className="border-t border-line py-6 text-center text-sm text-muted">
        {mode === 'convert'
          ? 'Only convert videos you have the right to download.'
          : 'Only take apart instrumentals you own or have permission to use.'}
      </footer>
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
  )
}
