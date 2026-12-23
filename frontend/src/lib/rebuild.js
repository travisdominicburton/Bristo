const AUDIO = /\.(mp3|wav|flac|m4a|aac|ogg|opus|aif|aiff|wma)$/i

export function checkFile(file) {
  if (!file) return 'Choose an instrumental first.'
  if (!file.type.startsWith('audio/') && !AUDIO.test(file.name)) {
    return "This isn't an audio file. Use an MP3, WAV, FLAC or M4A."
  }
  return null
}

/** Returns the tempo as text for the API, '' for automatic, or null when it can't be used. */
export function readTempo(text) {
  const value = text.trim().replace(',', '.')
  if (!value) return ''
  const bpm = Number(value)
  return bpm >= 40 && bpm <= 240 ? String(bpm) : null
}

const NAMES = { Bells_Plucks: 'Bells and plucks', Pads_Strings: 'Pads and strings', FX_Texture: 'FX and texture' }

export const stemName = (name) => NAMES[name] ?? name.replaceAll('_', ' ')

/**
 * Warn where another instrument is likely to be heard, or just say how much is played.
 * A low overlap doesn't prove that a stem is clean, so never claim that.
 */
export function describeStem({ kind, notes, overlap, under }) {
  if (overlap > 0.3) return { warn: true, text: `Expect ${stemName(under)} in it` }
  if (overlap >= 0.1) return { warn: true, text: `${stemName(under)} may bleed in` }
  if (!notes) return { warn: false, text: '' }
  const unit = kind === 'drums' ? 'hit' : 'note'
  return { warn: false, text: `${notes} ${unit}${notes === 1 ? '' : 's'}` }
}
