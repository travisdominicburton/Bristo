// The built page is served by the API itself, so its requests go to the same address.
const BASE = import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? 'http://localhost:8000' : '')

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

export const deleteJob = (id) => request(`/api/jobs/${id}`, { method: 'DELETE' })

export const fileUrl = (id) => `${BASE}/api/jobs/${id}/file`

/** Finished files are deleted after a while, and when the backend restarts. */
export async function fileExists(id) {
  let response
  try {
    response = await fetch(fileUrl(id), { method: 'HEAD' })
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
export function watchJob(id, onUpdate) {
  const source = new EventSource(`${BASE}/api/jobs/${id}/progress`)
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
