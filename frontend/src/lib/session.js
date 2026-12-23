// The current conversion, kept for this browser tab so visiting the kit maker doesn't lose it.
const KEY = 'job'

export function loadJob(storage = globalThis.sessionStorage) {
  try {
    const job = JSON.parse(storage.getItem(KEY))
    return job?.id && job.key && job.video ? job : null
  } catch {
    return null
  }
}

export function saveJob(job, storage = globalThis.sessionStorage) {
  try {
    storage.setItem(KEY, JSON.stringify(job))
  } catch {
    // Storage is full or blocked. The page still works, it just won't remember.
  }
}

const LIST_KEY = 'list'

export function loadList(storage = globalThis.sessionStorage) {
  try {
    const items = JSON.parse(storage.getItem(LIST_KEY))
    return Array.isArray(items) ? items.filter((i) => i?.key && i.url && i.status) : []
  } catch {
    return []
  }
}

export function saveList(items, storage = globalThis.sessionStorage) {
  try {
    if (items.length) storage.setItem(LIST_KEY, JSON.stringify(items))
    else storage.removeItem(LIST_KEY)
  } catch {
    // Storage is full or blocked. The page still works, it just won't remember.
  }
}

export function clearJob(storage = globalThis.sessionStorage) {
  try {
    storage.removeItem(KEY)
  } catch {
    // Nothing was saved.
  }
}
