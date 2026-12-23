"""A made-up trap beat whose every stem is known, for measuring how well it is taken apart."""

import numpy as np

RATE = 44100
BPM = 140
BARS = 16


def _place(track, sound, seconds, gain=1.0):
    start = int(round(seconds * RATE))
    end = min(len(track), start + len(sound))
    track[start:end] += gain * sound[:end - start]


def _t(seconds):
    return np.arange(int(seconds * RATE)) / RATE


def _noise(seconds, low, high, seed):
    count = int(seconds * RATE)
    spectrum = np.fft.rfft(np.random.default_rng(seed).standard_normal(count))
    hz = np.fft.rfftfreq(count, 1 / RATE)
    spectrum[(hz < low) | (hz > high)] = 0
    out = np.fft.irfft(spectrum, count)
    return out / np.abs(out).max()


def _tone(pitches, seconds, partials, decay=None):
    """A note, or a glide when `pitches` is an array of MIDI numbers per sample."""
    t = _t(seconds)
    hz = 440 * 2 ** ((np.broadcast_to(pitches, t.shape) - 69) / 12)
    phase = 2 * np.pi * np.cumsum(hz) / RATE
    out = sum(g * np.sin(n * phase) for n, g in partials)
    shape = np.exp(-t / decay) if decay else np.ones_like(t)
    fade = np.minimum(1, np.minimum(t / 0.004, (seconds - t) / 0.02))
    return out * shape * fade


def make_beat(bars=BARS, lead=0.0):
    """Return ({stem: (2, n) audio}, {stem: [(seconds, pitch)]}), starting `lead` seconds in."""
    beat = 60 / BPM
    bar = 4 * beat
    count = int((lead + bars * bar + 1) * RATE)
    names = ("Kick", "Snare", "Closed_Hat", "Hat_Rolls", "Open_Hat",
             "808_Bass", "808_Slides", "Bells", "Pads")
    mono = {name: np.zeros(count) for name in names}
    truth = {name: [] for name in names}

    t = _t(0.25)
    kick = np.sin(2 * np.pi * (50 * t + 3.2 * (1 - np.exp(-t / 0.018)))) * np.exp(-t / 0.07)
    kick[:200] += 0.25 * _noise(200 / RATE, 1500, 6000, 1) * np.linspace(1, 0, 200)
    t = _t(0.25)
    snare = 0.6 * np.sin(2 * np.pi * 210 * t) * np.exp(-t / 0.05)
    snare += 0.6 * _noise(0.25, 500, 9000, 2) * np.exp(-t / 0.06)
    hat = _noise(0.06, 7500, 16000, 3) * np.exp(-_t(0.06) / 0.012)
    opened = _noise(0.4, 6500, 16000, 4) * np.exp(-_t(0.4) / 0.13)

    def hit(name, sound, when, gain=1.0, pitch=0):
        _place(mono[name], sound, lead + when, gain)
        truth[name].append((lead + when, pitch))

    roots = (33, 29, 36, 31)  # A F C G
    for b in range(bars):
        at = b * bar
        full = b >= 4  # four bars of melody first, like an intro
        root = roots[b % 4]
        chord = {33: (57, 60, 64), 29: (53, 57, 60), 36: (55, 60, 64), 31: (55, 59, 62)}[root]
        for pitch in chord:
            hit("Pads", _tone(pitch, bar, ((1, 0.05), (2, 0.02), (3, 0.008))), at, 1, pitch)
        for step, pitch in ((0, 76), (3, 79), (6, 72), (8, 76), (11, 74), (14, 71)):
            hit("Bells", _tone(pitch, 0.6, ((1, 0.12), (2.0, 0.04), (4.1, 0.03)), 0.2),
                at + step * beat / 4, 1, pitch)
        if not full:
            continue
        for step in (0, 6, 10):
            hit("Kick", kick, at + step * beat / 4, 0.75)
        hit("Snare", snare, at + 2 * beat, 0.6)
        rolling = b % 2 == 1
        for step in range(0, 16, 2):
            if step == 14 and not rolling:
                hit("Open_Hat", opened, at + step * beat / 4, 0.16)
            elif step == 12 and rolling:
                for n in range(6):
                    hit("Hat_Rolls", hat, at + 3 * beat + n * beat / 6, 0.12 + 0.02 * n)
            elif step < 12 or not rolling:
                hit("Closed_Hat", hat, at + step * beat / 4, 0.25 if step % 4 == 0 else 0.17)
        partials = ((1, 0.35), (2, 0.08), (3, 0.04))
        if b % 4 == 3:
            pitches = np.interp(_t(2 * beat), (0, beat, beat + 0.18, 2 * beat),
                                (root, root, root + 7, root + 7))
            hit("808_Slides", _tone(pitches, 2 * beat, partials, 2.5), at, 1, root)
            truth["808_Slides"].append((lead + at + beat, root + 7))
        else:
            hit("808_Bass", _tone(root, 2 * beat, partials, 1.2), at, 1, root)
        hit("808_Bass", _tone(root, 1.4 * beat, partials, 1.2), at + 2.5 * beat, 1, root)

    pan = {"Bells": 0.35, "Closed_Hat": 0.15, "Hat_Rolls": 0.15, "Open_Hat": -0.2}
    stems = {}
    for name, signal in mono.items():
        p = pan.get(name, 0)
        stems[name] = np.stack([signal * (1 - p), signal * (1 + p)]).astype(np.float32) * 0.8
    return stems, truth


def sdr(truth, estimate):
    """Signal-to-distortion ratio in dB: how far the wanted sound is above everything wrong."""
    wrong = np.sum((truth - estimate) ** 2) + 1e-12
    return 10 * np.log10(np.sum(truth**2) / wrong)


def onset_score(truth, found, tolerance=0.03):
    """F-measure of (seconds, pitch) lists."""
    left = list(found)
    hits = 0
    for when, pitch in truth:
        match = next((f for f in left if abs(f[0] - when) <= tolerance and f[1] == pitch), None)
        if match:
            left.remove(match)
            hits += 1
    return 2 * hits / max(1, len(truth) + len(found))
