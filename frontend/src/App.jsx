import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { createJob, deleteJob, fileExists, fileUrl, getMetadata, watchJob } from './api.js'
import BatchPanel from './components/BatchPanel.jsx'
import FormatPicker from './components/FormatPicker.jsx'
import JobPanel from './components/JobPanel.jsx'
import LinkList from './components/LinkList.jsx'
import RecentList from './components/RecentList.jsx'
import ThemeToggle from './components/ThemeToggle.jsx'
import Tabs from './components/Tabs.jsx'
import Toasts from './components/Toasts.jsx'
import UrlInput from './components/UrlInput.jsx'
import VideoPreview from './components/VideoPreview.jsx'
import { createBatch } from './lib/batch.js'
import { FORMATS } from './lib/format.js'
import { addRecent, loadRecents, recentKey, saveRecents } from './lib/recents.js'
import { clearJob, loadJob, loadList, saveJob, saveList } from './lib/session.js'
import { readLink, readLinks } from './lib/links.js'

const IDLE = { status: 'idle' }
const TYPING_PAUSE_MS = 400
const DOWNLOAD_GAP_MS = 700 // browsers drop downloads that start at the same moment

const EXPIRED = { code: 'expired', message: 'This file has been deleted. Convert it again to download it.' }

const thumbnailOf = (url) =>
  url.includes('youtube.com') ? `https://i.ytimg.com/vi/${url.slice(-11)}/mqdefault.jpg` : null

function saveFile(id) {
  const link = document.createElement('a')
  link.href = fileUrl(id)
  link.download = ''
  link.click()
}

export default function App() {
  const [text, setText] = useState('')
  const [lookup, setLookup] = useState(IDLE)
  const [attempt, setAttempt] = useState(0)
  const [format, setFormat] = useState('mp3')
  const [qualities, setQualities] = useState({ mp3: FORMATS.mp3.initial, mp4: FORMATS.mp4.initial })
  const [job, setJob] = useState(loadJob)
  const [recents, setRecents] = useState(loadRecents)
  const [toasts, setToasts] = useState([])
  const [listText, setListText] = useState(null) // null while the form takes a single link
  const [items, setItems] = useState(loadList)
  const [saving, setSaving] = useState(false)
  const batch = useRef(null)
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

  const showItems = useEffectEvent((next) => {
    setItems(next)
    saveList(next)
  })
  const addToRecents = useEffectEvent(({ url, format, quality, title }) =>
    setRecents((all) => addRecent(all, { url, format, quality, title: title ?? url, thumbnail: thumbnailOf(url) })))

  useEffect(() => {
    batch.current = createBatch({
      createJob, deleteJob, watchJob, items: loadList(),
      onChange: (next) => showItems(next),
      onDone: (item) => addToRecents(item),
    })
    batch.current.resume()
    return () => batch.current.stop()
  }, [])

  const list = readLinks(listText ?? '')

  /** Several links pasted at once turn the form into a list. */
  function openIfList(pasted) {
    if (readLinks(pasted).links.length < 2) return false
    openList(pasted)
    return true
  }

  function openList(value) {
    changeText('')
    setListText(value)
  }

  function submitList() {
    if (!list.links.length || list.problems.length) {
      if (!listText.trim()) notify('error', 'Paste at least one YouTube or TikTok link first.')
      input.current.focus()
      return
    }
    setListText(null)
    batch.current.start(list.links, format, quality)
  }

  /** Returns false when the converter can't be reached. */
  async function downloadItem(item) {
    try {
      if (await fileExists(item.id)) saveFile(item.id)
      else batch.current.fail(item.key, EXPIRED)
      return true
    } catch (error) {
      notify('error', error.message)
      return false
    }
  }

  async function downloadAll() {
    setSaving(true)
    for (const item of items.filter((i) => i.status === 'done')) {
      if (!(await downloadItem(item))) break
      await new Promise((resolve) => setTimeout(resolve, DOWNLOAD_GAP_MS))
    }
    setSaving(false)
  }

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
      if (openIfList(pasted)) return
      if (pasted) changeText(pasted)
      else notify('error', 'Your clipboard is empty. Copy a YouTube or TikTok link first.')
    } catch {
      notify('error', "Your browser didn't allow clipboard access. Paste with Ctrl+V instead.")
    }
    input.current?.focus()
  }

  const stopWatching = useRef(() => {})
  useEffect(() => () => stopWatching.current(), [])

  // Keep the job across visits to the other page.
  useEffect(() => (job ? saveJob(job) : clearJob()), [job])

  function follow(key, id, details) {
    stopWatching.current()
    stopWatching.current = watchJob(id, (change) => updateJob(key, details, change))
  }

  const resume = useEffectEvent(() => {
    if (job?.id && job.status !== 'done' && job.status !== 'error') follow(job.key, job.id, job)
  })
  useEffect(() => resume(), [])

  function updateJob(key, { url, format, quality, video }, change) {
    setJob((j) => (j?.key === key ? { ...j, ...change } : j))
    if (change.status === 'done') {
      const { title, thumbnail } = video
      setRecents((all) => addRecent(all, { url, format, quality, title, thumbnail }))
      notify('success', 'Your file is ready to download.')
    } else if (change.status === 'error') {
      notify('error', change.error.message)
    }
  }

  async function startJob({ url, format, quality, video }) {
    const key = crypto.randomUUID()
    setJob({ key, url, format, quality, video, status: 'starting' })

    const details = { url, format, quality, video }
    try {
      const id = await createJob(url, format, quality)
      updateJob(key, details, { id })
      follow(key, id, details)
    } catch (error) {
      updateJob(key, details, { status: 'error', error: { code: error.code, message: error.message } })
    }
  }

  function submit(event) {
    event.preventDefault()
    if (listText != null) {
      submitList()
    } else if (lookup.status === 'ready') {
      startJob({ url: lookup.url, format, quality, video: lookup.video })
    } else if (!text.trim()) {
      setLookup({ status: 'error', message: 'Paste a YouTube or TikTok link first.' })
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
      setJob((j) => (j?.key === job.key ? { ...j, status: 'error', error: EXPIRED } : j))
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
    setListText(null)
    setFormat(recent.format)
    setQualities((q) => ({ ...q, [recent.format]: recent.quality }))
    changeText(recent.url)
    if (recent.url === text) retryLookup()
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const running = items.length > 0 || (job && job.status !== 'done' && job.status !== 'error')
  const showPreview = lookup.status === 'loading' || lookup.status === 'ready'

  return (
    <div className="mx-auto flex min-h-dvh max-w-2xl flex-col px-4 sm:px-6">
      <header className="flex min-h-18 flex-wrap items-center justify-between gap-x-3">
        <p className="flex items-center gap-2.5 font-semibold tracking-tight">
          <img src="/favicon.svg" alt="" className="size-7" />
          YT2MP3
        </p>
        <Tabs />
        <ThemeToggle />
      </header>

      <main className="flex-1 pt-10 pb-16 sm:pt-20">
        <h1 className="mb-8 text-center text-3xl font-semibold tracking-tight text-balance sm:mb-10 sm:text-5xl">
          YouTube and TikTok to MP3 or MP4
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
        ) : items.length > 0 ? (
          <BatchPanel
            items={items}
            saving={saving}
            onDownload={downloadItem}
            onDownloadAll={downloadAll}
            onRetry={(key) => batch.current.retry(key)}
            onRemove={(key) => batch.current.remove(key)}
            onReset={() => batch.current.clear()}
          />
        ) : (
          <form onSubmit={submit} noValidate>
            {listText != null ? (
              <LinkList
                ref={input}
                value={listText}
                onChange={setListText}
                count={list.links.length}
                problems={list.problems}
              />
            ) : (
              <UrlInput
                ref={input}
                value={text}
                onChange={changeText}
                onPaste={(event) => {
                  if (openIfList(event.clipboardData.getData('text'))) event.preventDefault()
                }}
                onPasteClick={pasteFromClipboard}
                error={lookup.status === 'error' ? lookup.message : null}
                onRetry={lookup.canRetry ? retryLookup : null}
              />
            )}
            <button
              type="button"
              className="btn-quiet mx-auto mt-2"
              onClick={() => (listText != null ? setListText(null) : openList(text ? `${text.trim()}\n` : ''))}
            >
              {listText != null ? 'Use a single link' : 'Convert several videos at once'}
            </button>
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
                {lookup.status === 'loading' ? 'Loading video' : list.links.length > 1 ? `Convert ${list.links.length} videos` : 'Convert'}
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
        Only convert videos you have the right to download.
      </footer>
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </div>
  )
}
