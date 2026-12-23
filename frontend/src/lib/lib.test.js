import assert from 'node:assert/strict'
import { test } from 'node:test'
import { describeFormat, formatDuration, formatSpeed } from './format.js'
import { addRecent } from './recents.js'
import { clearJob, loadJob, saveJob } from './session.js'
import { readLink } from './youtube.js'

const ID = 'aqz-KE-bpKQ'

test('video links are recognised', () => {
  for (const link of [
    `https://www.youtube.com/watch?v=${ID}`,
    `  youtube.com/watch?list=PL1&v=${ID}&t=5  `,
    `https://youtu.be/${ID}?si=x`,
    `https://m.youtube.com/shorts/${ID}`,
    `HTTPS://WWW.YOUTUBE.COM/live/${ID}`,
  ]) {
    assert.equal(readLink(link).url, `https://www.youtube.com/watch?v=${ID}`, link)
  }
})

test('other input explains what is wrong', () => {
  assert.match(readLink('hello there').error, /look like a link/)
  assert.match(readLink(`https://example.com/watch?v=${ID}`).error, /Only YouTube/)
  assert.match(readLink(`https://youtube.com.evil.com/watch?v=${ID}`).error, /Only YouTube/)
  assert.match(readLink('https://www.youtube.com/playlist?list=PL1').error, /playlist/)
  assert.match(readLink('https://www.youtube.com/watch?v=short').error, /point to a video/)
  assert.match(readLink('https://www.youtube.com/').error, /point to a video/)
})

test('durations, speeds and formats read naturally', () => {
  assert.equal(formatDuration(5), '0:05')
  assert.equal(formatDuration(635), '10:35')
  assert.equal(formatDuration(3725), '1:02:05')
  assert.equal(formatDuration(null), '')
  assert.equal(formatSpeed(3 * 1024 * 1024), '3.0 MB/s')
  assert.equal(formatSpeed(1024 * 200), '200 KB/s')
  assert.equal(formatSpeed(null), '')
  assert.equal(describeFormat('mp3', '192'), 'MP3, 192 kbps')
  assert.equal(describeFormat('mp4', '720'), 'MP4, 720p')
})

test('recent conversions are capped and never repeat', () => {
  const entry = (n) => ({ url: `u${n}`, format: 'mp3', quality: '192' })
  let list = []
  for (let n = 0; n < 12; n++) list = addRecent(list, entry(n))
  assert.equal(list.length, 8)
  list = addRecent(list, entry(8))
  assert.equal(list.length, 8)
  assert.equal(list[0].url, 'u8')
  assert.equal(list.filter((r) => r.url === 'u8').length, 1)
})

test('a conversion survives a visit to the other page', () => {
  const kept = new Map()
  const storage = {
    getItem: (k) => kept.get(k) ?? null,
    setItem: (k, v) => kept.set(k, v),
    removeItem: (k) => kept.delete(k),
  }
  assert.equal(loadJob(storage), null)
  const job = { key: 'k', id: 'i', video: { title: 'T' }, status: 'downloading' }
  saveJob(job, storage)
  assert.deepEqual(loadJob(storage), job)
  saveJob({ key: 'k', video: {}, status: 'starting' }, storage)
  assert.equal(loadJob(storage), null)
  kept.set('job', 'not json')
  assert.equal(loadJob(storage), null)
  clearJob(storage)
  assert.equal(kept.size, 0)
})
