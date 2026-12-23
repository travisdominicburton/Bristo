const HOSTS = new Set(['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'])
const SHORT_HOSTS = new Set(['youtu.be', 'www.youtu.be'])
const ID = /^[\w-]{11}$/
const TIKTOK_HOSTS = new Set(['tiktok.com', 'www.tiktok.com', 'm.tiktok.com'])
const TIKTOK_SHORT_HOSTS = new Set(['vm.tiktok.com', 'vt.tiktok.com'])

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
    return { error: "That doesn't look like a link. Paste a YouTube or TikTok video URL." }
  }

  const parts = link.pathname.split('/').filter(Boolean)
  if (TIKTOK_HOSTS.has(link.hostname) || TIKTOK_SHORT_HOSTS.has(link.hostname)) {
    return readTikTok(link.hostname, parts)
  }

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
    return { error: 'Only YouTube and TikTok links work here.' }
  }

  if (!ID.test(id)) return { error: "That YouTube link doesn't point to a video." }
  return { url: `https://www.youtube.com/watch?v=${id}` }
}

function readTikTok(host, parts) {
  if (parts[0]?.startsWith('@') && parts[1] === 'photo') {
    return { error: 'That TikTok is a photo post. Paste a link to a video.' }
  }
  if (parts.length === 3 && parts[0].startsWith('@') && parts[1] === 'video' && /^\d{15,20}$/.test(parts[2])) {
    return { url: `https://www.tiktok.com/@/video/${parts[2]}` }
  }
  // Share links hold a code, which the backend turns into a video.
  const path = parts.join('/')
  if (TIKTOK_SHORT_HOSTS.has(host) && /^[a-z\d]{5,20}$/i.test(path)) return { url: `https://${host}/${path}/` }
  if (TIKTOK_HOSTS.has(host) && /^t\/[a-z\d]{5,20}$/i.test(path)) return { url: `https://www.tiktok.com/${path}/` }
  return { error: "That TikTok link doesn't point to a video." }
}
