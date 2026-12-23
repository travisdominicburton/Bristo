const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export class ApiError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
  }
}

const offline = () =>
  new ApiError('offline', "Can't reach the converter. Check that the backend is running.")

async function request(path, options) {
  let response
  let body
  try {
    response = await fetch(`${BASE}${path}`, options)
    body = response.status === 204 ? null : await response.json()
  } catch (error) {
    if (error.name === 'AbortError') throw error
    // No connection, or a proxy answered with something that isn't the API's JSON.
    throw offline()
  }
  if (!response.ok) {
    throw new ApiError(
      body?.error?.code ?? 'failed',
      body?.error?.message ?? 'Something went wrong. Try again.',
    )
  }
  return body
}

export const getMetadata = (url, signal) =>
  request(`/api/metadata?url=${encodeURIComponent(url)}`, { signal })

export const createJob = async (url, format, quality) => {
  const body = await request('/api/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url, format, quality }),
  })
  return body.job_id
}

/** Upload an instrumental. The file is the whole body, so nothing has to be unpacked. */
export const createRebuild = async (file, bpm, signal) => {
  const query = new URLSearchParams({ name: file.name, owned: 'true' })
  if (bpm) query.set('bpm', bpm)
  const body = await request(`/api/rebuilds?${query}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
    signal,
  })
  return body.job_id
}

export const getRebuild = (id) => request(`/api/rebuilds/${id}`)

// Conversions live under /api/jobs and rebuilds under /api/rebuilds, with the same routes.
export const deleteJob = (id, kind = 'jobs') => request(`/api/${kind}/${id}`, { method: 'DELETE' })

export const fileUrl = (id, kind = 'jobs') => `${BASE}/api/${kind}/${id}/file`

/** Finished files are deleted after a while, and when the backend restarts. */
export async function fileExists(id, kind) {
  let response
  try {
    response = await fetch(fileUrl(id, kind), { method: 'HEAD' })
  } catch {
    throw offline()
  }
  if (!response.ok && response.status !== 404) throw offline()
  return response.ok
}

const MAX_RECONNECTS = 3

/**
 * Follow a job's progress. Returns a function that stops following it.
 * EventSource reconnects by itself, so give up only when the job is gone or it keeps failing.
 */
export function watchJob(id, onUpdate, kind = 'jobs') {
  const source = new EventSource(`${BASE}/api/${kind}/${id}/progress`)
  let failures = 0

  source.onmessage = (event) => {
    failures = 0
    const update = JSON.parse(event.data)
    if (update.status === 'done' || update.status === 'error') source.close()
    onUpdate(update)
  }
  source.onerror = () => {
    failures += 1
    if (source.readyState !== EventSource.CLOSED && failures < MAX_RECONNECTS) return
    source.close()
    const message = 'Lost the connection to this conversion. Start it again.'
    onUpdate({ status: 'error', error: { code: 'offline', message } })
  }
  return () => source.close()
}
