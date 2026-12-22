const KEY = 'recent-conversions'
const LIMIT = 8

export function loadRecents() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY))
    return Array.isArray(saved) ? saved.filter((r) => r?.url && r.format && r.quality) : []
  } catch {
    return []
  }
}

export function saveRecents(recents) {
  try {
    localStorage.setItem(KEY, JSON.stringify(recents))
  } catch {
    // Storage can be full or turned off. The list still works until the page closes.
  }
}

export const recentKey = (r) => `${r.url}|${r.format}|${r.quality}`

/** Newest first, without repeats. */
export const addRecent = (recents, entry) =>
  [entry, ...recents.filter((r) => recentKey(r) !== recentKey(entry))].slice(0, LIMIT)
