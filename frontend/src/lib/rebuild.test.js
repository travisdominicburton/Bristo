import assert from 'node:assert/strict'
import test from 'node:test'
import { checkFile, describeStem, readTempo } from './rebuild.js'

test('accepts audio by type or by name', () => {
  assert.equal(checkFile({ name: 'beat', type: 'audio/mpeg' }), null)
  assert.equal(checkFile({ name: 'Beat.FLAC', type: '' }), null)
  assert.match(checkFile({ name: 'beat.pdf', type: 'application/pdf' }), /isn't an audio file/)
  assert.match(checkFile(null), /Choose/)
})

test('reads a tempo', () => {
  assert.equal(readTempo('  '), '')
  assert.equal(readTempo('140'), '140')
  assert.equal(readTempo('133,5'), '133.5')
  for (const bad of ['fast', '0', '39', '500']) assert.equal(readTempo(bad), null)
})

test('warns about bleed but never promises a clean stem', () => {
  const stem = { kind: 'drums', notes: 1, overlap: 0.02, under: 'Kick' }
  assert.deepEqual(describeStem(stem), { warn: false, text: '1 hit' })
  assert.equal(describeStem({ ...stem, kind: 'bass', notes: 21 }).text, '21 notes')
  assert.equal(describeStem({ ...stem, overlap: 0.2, under: '808_Bass' }).text, '808 Bass may bleed in')
  assert.equal(describeStem({ ...stem, overlap: 0.5, under: 'Pads_Strings' }).text, 'Expect Pads and strings in it')
})
