import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createBatch } from './batch.js'
import { readLinks } from './links.js'
import { loadList, saveList } from './session.js'

const settle = () => new Promise((resolve) => setImmediate(resolve))

/** A batch with a stand-in API. `send(id, change)` plays the part of a progress event. */
function setup(overrides = {}) {
  const watching = new Map()
  const t = { deleted: [], created: [], done: [], watching, most: 0, items: [] }
  t.send = (id, change) => watching.get(id)(change)
  t.batch = createBatch({
    createJob: async (url) => (t.created.push(url), `job-${url}`),
    deleteJob: async (id) => t.deleted.push(id),
    watchJob: (id, onUpdate) => {
      watching.set(id, (change) => {
        if (change.status === 'done' || change.status === 'error') watching.delete(id)
        onUpdate(change)
      })
      t.most = Math.max(t.most, watching.size)
      return () => watching.delete(id)
    },
    onChange: (items) => (t.items = items),
    onDone: (item) => t.done.push(item.title),
    wait: settle,
    ...overrides,
  })
  t.batch.resume()
  return t
}

test('a list is read without repeats, and problems are named', () => {
  const a = 'https://www.youtube.com/watch?v=aqz-KE-bpKQ'
  const { links, problems } = readLinks(`${a}\nhttps://youtu.be/aqz-KE-bpKQ, https://vm.tiktok.com/ZTR45GpSF/\r\n\nhttps://example.com/x`)
  assert.deepEqual(links, [a, 'https://vm.tiktok.com/ZTR45GpSF/'])
  assert.equal(problems.length, 1)
  assert.equal(problems[0].text, 'https://example.com/x')
  const many = Array.from({ length: 21 }, (_, n) => `https://youtu.be/aaaaaaaaa${String(n).padStart(2, '0')}`)
  assert.match(readLinks(many.join('\n')).problems[0].error, /most at once is 20/)
  assert.equal(readLinks(many.slice(1).join('\n')).problems.length, 0)
})

test('every link is converted, following only a few at a time', async () => {
  const t = setup()
  const urls = ['a', 'b', 'c', 'd', 'e', 'f']
  await t.batch.start(urls, 'mp3', '192')
  assert.deepEqual(t.created, urls)
  for (const url of urls) {
    t.send(`job-${url}`, { status: 'downloading', percent: 5, title: url.toUpperCase() })
    t.send(`job-${url}`, { status: 'done', percent: 100, title: null })
  }
  assert.ok(t.items.every((i) => i.status === 'done'))
  assert.deepEqual(t.done, ['A', 'B', 'C', 'D', 'E', 'F'])
  assert.equal(t.most, 3)
})

test('one failure leaves the others alone and can be tried again', async () => {
  const t = setup()
  await t.batch.start(['a', 'b'], 'mp3', '192')
  t.send('job-a', { status: 'error', error: { code: 'private', message: 'Private.' } })
  t.send('job-b', { status: 'done' })
  assert.deepEqual(t.items.map((i) => i.status), ['error', 'done'])
  await t.batch.retry(t.items[0].key)
  t.send('job-a', { status: 'done' })
  assert.deepEqual(t.items.map((i) => i.status), ['done', 'done'])
})

test('the rate limit is waited out, and other refusals are shown', async () => {
  let calls = 0
  const t = setup({
    createJob: async (url) => {
      calls += 1
      if (calls === 1) throw Object.assign(new Error('slow down'), { code: 'rate_limited' })
      if (url === 'b') throw Object.assign(new Error('Bad link.'), { code: 'invalid_url' })
      return `job-${url}`
    },
  })
  await t.batch.start(['a', 'b'], 'mp3', '192')
  assert.equal(calls, 3)
  assert.deepEqual(t.items.map((i) => i.status), ['queued', 'error'])
  assert.equal(t.items[1].error.message, 'Bad link.')
})

test('a removed item is cancelled, even while it is being submitted', async () => {
  let release
  const t = setup({ createJob: (url) => new Promise((resolve) => (release = () => resolve(`job-${url}`))) })
  const started = t.batch.start(['a'], 'mp3', '192')
  t.batch.remove(t.items[0].key)
  release()
  await started
  assert.deepEqual(t.items, [])
  assert.deepEqual(t.deleted, ['job-a'])
  assert.equal(t.watching.size, 0)
})

test('starting over cancels only what is unfinished', async () => {
  const t = setup()
  await t.batch.start(['a', 'b'], 'mp3', '192')
  t.send('job-a', { status: 'done' })
  t.batch.clear()
  assert.deepEqual(t.items, [])
  assert.deepEqual(t.deleted, ['job-b'])
})

test('a saved list carries on after a visit to the other page', async () => {
  const kept = new Map()
  const storage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) }
  assert.deepEqual(loadList(storage), [])
  saveList([{ key: '1', url: 'a', id: 'job-a', status: 'queued' }, { key: '2', url: 'b', status: 'starting' }], storage)
  const t = setup({ items: loadList(storage) })
  await settle()
  assert.deepEqual(t.created, ['b'])
  assert.deepEqual([...t.watching.keys()], ['job-a', 'job-b'])
  saveList([], storage)
  assert.equal(kept.size, 0)
})
