import { useEffect, useRef, useState } from 'react'
import { CircleAlert, FileAudio, Upload } from 'lucide-react'
import { createRebuild, deleteJob, fileExists, fileUrl, getRebuild, watchJob } from '../api.js'
import { checkFile, readTempo } from '../lib/rebuild.js'
import DownloadButton from './DownloadButton.jsx'
import ProgressBar from './ProgressBar.jsx'
import RebuildResult from './RebuildResult.jsx'

const KIND = 'rebuilds'

export default function Rebuild({ notify }) {
  const [file, setFile] = useState(null)
  const [tempo, setTempo] = useState('')
  const [owned, setOwned] = useState(false)
  const [error, setError] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [job, setJob] = useState(null)
  const picker = useRef(null)
  const panel = useRef(null)
  const stop = useRef(() => {})
  useEffect(() => () => stop.current(), [])

  const phase = job && (job.status === 'done' || job.status === 'error' ? job.status : 'running')
  // The button that was pressed is gone by now, so move focus here for keyboard users.
  useEffect(() => {
    if (phase) panel.current?.focus()
  }, [phase])

  function choose(chosen) {
    if (!chosen) return
    const problem = checkFile(chosen)
    setError(problem)
    setFile(problem ? null : chosen)
  }

  function fail(key, message) {
    setJob((j) => (j?.key === key ? { ...j, status: 'error', message } : j))
    notify('error', message)
  }

  async function start(event) {
    event?.preventDefault()
    const bpm = readTempo(tempo)
    const problem = checkFile(file)
      ?? (bpm === null ? 'Enter a tempo from 40 to 240, or leave it empty.' : null)
      ?? (owned ? null : 'Confirm that you own this instrumental first.')
    setError(problem)
    if (problem) return

    const key = crypto.randomUUID()
    const upload = new AbortController()
    stop.current = () => upload.abort()
    setJob({ key, status: 'uploading', name: file.name })
    try {
      const id = await createRebuild(file, bpm, upload.signal)
      setJob((j) => (j?.key === key ? { ...j, id, status: 'queued' } : j))
      stop.current = watchJob(id, async (update) => {
        if (update.status === 'error') {
          fail(key, update.error.message)
        } else if (update.status === 'done') {
          try {
            const summary = await getRebuild(id)
            setJob((j) => (j?.key === key ? { ...j, status: 'done', percent: 100, summary } : j))
            notify('success', 'Your stems are ready to download.')
          } catch (problem) {
            fail(key, problem.message)
          }
        } else {
          setJob((j) => (j?.key === key ? { ...j, ...update } : j))
        }
      }, KIND)
    } catch (problem) {
      if (!upload.signal.aborted) fail(key, problem.message)
    }
  }

  function cancel() {
    stop.current()
    if (job.id) deleteJob(job.id, KIND).catch(() => {})
    setJob(null)
  }

  // Check first: following the link to a deleted file would replace the page with an error.
  async function download(event) {
    event.preventDefault()
    try {
      if (await fileExists(job.id, KIND)) window.location.assign(fileUrl(job.id, KIND))
      else fail(job.key, 'This file has been deleted. Run it again to download it.')
    } catch (problem) {
      notify('error', problem.message)
    }
  }

  function reset() {
    setJob(null)
    setFile(null)
    setTempo('')
    setOwned(false)
  }

  return (
    <>
      <h1 className="text-center text-3xl font-semibold tracking-tight text-balance sm:text-5xl">
        Rebuild a beat in BandLab
      </h1>
      <p className="mx-auto mt-4 mb-8 max-w-md text-center text-muted text-balance sm:mb-10">
        Get every instrument on its own track, sounds for the Sampler, and the notes as MIDI.
      </p>

      {job ? (
        <section
          ref={panel}
          tabIndex={-1}
          aria-label={`Rebuilding ${job.name}`}
          className="animate-enter space-y-6 rounded-2xl border border-line bg-surface p-5 outline-none sm:p-6"
        >
          <p className="flex items-center gap-3 font-medium">
            <FileAudio size={22} className="shrink-0 text-muted" aria-hidden="true" />
            <span className="min-w-0 truncate">{job.name}</span>
          </p>
          {phase === 'running' && (
            <>
              <ProgressBar status={job.status} percent={job.percent} />
              <div className="flex items-center justify-between gap-4">
                <p className="text-sm text-muted">
                  The first one takes longer, because the model has to download.
                </p>
                <button type="button" className="btn-quiet -mr-3" onClick={cancel}>Cancel</button>
              </div>
            </>
          )}
          {phase === 'error' && (
            <>
              <p role="alert" className="flex items-start gap-2 text-danger">
                <CircleAlert size={20} className="mt-0.5 shrink-0" aria-hidden="true" />
                {job.message}
              </p>
              <div className="space-y-2">
                <button type="button" className="btn-primary" onClick={() => start()}>Try again</button>
                <button type="button" className="btn-quiet w-full" onClick={reset}>Use a different file</button>
              </div>
            </>
          )}
          {phase === 'done' && (
            <>
              <RebuildResult summary={job.summary} />
              <div className="space-y-2">
                <DownloadButton href={fileUrl(job.id, KIND)} format="zip" onClick={download} />
                <button type="button" className="btn-quiet w-full" onClick={reset}>Rebuild another beat</button>
              </div>
            </>
          )}
        </section>
      ) : (
        <form onSubmit={start} noValidate className="space-y-6">
          <div
            onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); choose(e.dataTransfer.files[0]) }}
          >
            <input
              ref={picker}
              type="file"
              accept="audio/*,.flac,.m4a,.aif,.aiff"
              className="hidden"
              aria-hidden="true"
              tabIndex={-1}
              onChange={(e) => { choose(e.target.files[0]); e.target.value = '' }}
            />
            <button
              type="button"
              onClick={() => picker.current.click()}
              className={`flex min-h-40 w-full flex-col items-center justify-center gap-2 rounded-2xl border border-dashed bg-surface p-6 text-center transition ${
                dragging ? 'border-accent-text' : 'border-muted/50 hover:border-muted'
              }`}
            >
              {file
                ? <FileAudio size={26} className="text-accent-text" aria-hidden="true" />
                : <Upload size={26} className="text-muted" aria-hidden="true" />}
              <span className="max-w-full font-medium break-words">
                {file ? file.name : 'Choose your instrumental'}
              </span>
              <span className="text-sm text-muted">
                {file ? `${(file.size / 1024 / 1024).toFixed(1)} MB. Click to change it.` : 'or drop an MP3, WAV, FLAC or M4A here'}
              </span>
            </button>
          </div>

          <div>
            <label htmlFor="tempo" className="text-sm font-medium text-muted">Tempo in BPM (optional)</label>
            <input
              id="tempo"
              type="text"
              inputMode="decimal"
              autoComplete="off"
              placeholder="Found automatically"
              value={tempo}
              onChange={(e) => setTempo(e.target.value)}
              className="mt-2 h-12 w-full rounded-xl border border-line bg-surface px-4 outline-none transition placeholder:text-muted focus:border-accent-text focus:ring-4 focus:ring-accent/15"
            />
          </div>

          <label className="flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              checked={owned}
              onChange={(e) => setOwned(e.target.checked)}
              className="mt-0.5 size-5 shrink-0 accent-accent"
            />
            <span>I own this instrumental, or have permission to take it apart.</span>
          </label>

          <div role="alert">
            {error && (
              <p className="flex items-start gap-2 text-sm text-danger">
                <CircleAlert size={18} className="mt-px shrink-0" aria-hidden="true" />
                {error}
              </p>
            )}
          </div>
          <button type="submit" className="btn-primary">Take it apart</button>
        </form>
      )}
    </>
  )
}
