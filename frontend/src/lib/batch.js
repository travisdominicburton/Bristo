// Several conversions submitted together. The API runs them a few at a time and queues the rest.

// Browsers allow about six connections to one address, and each followed job holds one open.
const MAX_WATCHED = 3
const RATE_LIMIT_PAUSE_MS = 5000
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export const isFinished = (item) => item.status === 'done' || item.status === 'error'

/**
 * Keeps the list and moves it along. `createJob`, `deleteJob` and `watchJob` are the ones in api.js.
 * onChange gets the new list after every change, and onDone each item that finishes.
 */
export function createBatch({ createJob, deleteJob, watchJob, onChange, onDone = () => {}, wait = pause, items = [] }) {
  const watched = new Map() // item key -> function that stops following it
  let running = false
  let submitting = false

  const find = (key) => items.find((item) => item.key === key)

  function set(next) {
    items = next
    onChange(items)
  }

  function update(key, change) {
    set(items.map((item) => (item.key === key ? { ...item, ...change } : item)))
  }

  function follow() {
    if (!running) return
    for (const { key, id } of items.filter((item) => item.id && !isFinished(item) && !watched.has(item.key))) {
      if (watched.size >= MAX_WATCHED) return
      watched.set(key, watchJob(id, (change) => {
        if (!find(key)) return
        // Keep a title that is already known when an update comes without one.
        update(key, { ...change, title: change.title ?? find(key).title })
        if (!isFinished(change)) return
        watched.delete(key)
        if (change.status === 'done') onDone(find(key))
        follow()
      }))
    }
  }

  async function submit() {
    if (submitting) return
    submitting = true
    let item
    while (running && (item = items.find((i) => i.status === 'starting'))) {
      const { key } = item
      try {
        const id = await createJob(item.url, item.format, item.quality)
        if (find(key)) update(key, { id, status: 'queued' })
        else deleteJob(id).catch(() => {}) // removed from the list in the meantime
        follow()
      } catch (error) {
        if (error.code === 'rate_limited') await wait(RATE_LIMIT_PAUSE_MS)
        else if (find(key)) update(key, { status: 'error', error: { code: error.code, message: error.message } })
      }
    }
    submitting = false
  }

  function remove(key) {
    const item = find(key)
    if (!item) return
    watched.get(key)?.()
    watched.delete(key)
    if (item.id) deleteJob(item.id).catch(() => {})
    set(items.filter((i) => i.key !== key))
    follow()
  }

  return {
    /** Start, or carry on with a list that was saved. */
    resume() {
      running = true
      follow()
      return submit()
    },
    /** Stop following, without cancelling anything. */
    stop() {
      running = false
      for (const stopWatching of watched.values()) stopWatching()
      watched.clear()
    },
    start(urls, format, quality) {
      set(urls.map((url) => ({ key: crypto.randomUUID(), url, format, quality, status: 'starting' })))
      return submit()
    },
    retry(key) {
      update(key, { id: undefined, status: 'starting', percent: 0, error: null })
      return submit()
    },
    fail: (key, error) => update(key, { status: 'error', error }),
    remove,
    /** Cancel what hasn't finished and forget the list. Finished files expire by themselves. */
    clear() {
      for (const item of items) if (!isFinished(item)) remove(item.key)
      set([])
    },
  }
}
