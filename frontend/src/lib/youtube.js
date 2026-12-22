const HOSTS = new Set(['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'])
const SHORT_HOSTS = new Set(['youtu.be', 'www.youtu.be'])
const ID = /^[\w-]{11}$/

/**
 * Read a pasted link. Gives instant feedback only: the backend does the real validation.
 * Returns { url } for a video link, or { error } with a message to show.
 */
export function readLink(text) {
  const input = text.trim()
  let link
  try {
    link = new URL(/^https?:\/\//i.test(input) ? input : `https://${input}`)
  } catch {
    return { error: "That doesn't look like a link. Paste a YouTube video URL." }
  }

  const parts = link.pathname.split('/').filter(Boolean)
  let id = ''
  if (SHORT_HOSTS.has(link.hostname)) {
    if (parts.length === 1) id = parts[0]
  } else if (HOSTS.has(link.hostname)) {
    if (parts[0] === 'watch') id = link.searchParams.get('v') ?? ''
    else if (['shorts', 'live', 'embed'].includes(parts[0])) id = parts[1] ?? ''
    else if (parts[0] === 'playlist') {
      return { error: 'That link is a playlist. Paste a link to a single video.' }
    }
  } else {
    return { error: 'Only YouTube links work here.' }
  }

  if (!ID.test(id)) return { error: "That YouTube link doesn't point to a video." }
  return { url: `https://www.youtube.com/watch?v=${id}` }
}
