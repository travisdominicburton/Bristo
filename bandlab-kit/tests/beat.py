"""A made-up trap beat where every part is known, so separation can be measured."""

import numpy as np

SR = 44100
rng = np.random.default_rng(5)


def env(n, decay, attack=.002):
    t = np.arange(n) / SR
    return np.minimum(t / attack, 1) * np.exp(-t / decay)


def noise(n, low, high):
    f = np.fft.rfftfreq(n, 1 / SR)
    z = np.fft.rfft(rng.standard_normal(n))
    z[(f < low) | (f > high)] = 0
    y = np.fft.irfft(z, n)
    return y / np.abs(y).max()


def hz(m):
    return 440 * 2 ** ((np.asarray(m) - 69) / 12)


def tone(m, seconds, partials, decay, attack=.003):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    y = sum(a * np.sin(2 * np.pi * hz(m) * k * t) for k, a in partials)
    return y * np.minimum(t / attack, 1) * np.exp(-t / decay) * np.minimum((n - np.arange(n)) / 400, 1)


def make(bpm=140, bars=24, lead=.37):
    """Returns (parts, notes). notes holds (seconds from bar 1, pitch or None)."""
    s16 = 15 / bpm
    total = int((lead + bars * 16 * s16 + 1.5) * SR)
    names = ["Kick", "808", "Snare", "Closed_Hat", "Hat_Rolls", "Open_Hat", "Bells", "Pad"]
    parts = {k: np.zeros((total, 2), np.float32) for k in names}
    notes = {k: [] for k in names}

    def put(name, step, y, gain, pan=0.0, pitch=None):
        a = int((lead + step * s16) * SR)
        y = np.asarray(y)[:total - a]
        parts[name][a:a + len(y)] += (y[:, None] * gain * np.array([1 - max(pan, 0), 1 + min(pan, 0)])).astype(np.float32)
        notes[name].append((step * s16, pitch))

    n = int(.16 * SR)
    t = np.arange(n) / SR
    kick = np.sin(2 * np.pi * (52 * t + 6 * (1 - np.exp(-t / .018)))) * env(n, .05) + .25 * noise(n, 1500, 7000) * env(n, .004)
    snare = .55 * np.sin(2 * np.pi * 190 * t) * env(n, .05) + noise(n, 700, 9000) * env(n, .06)
    hat = noise(n, 7000, 16000) * env(n, .018)
    ring = noise(int(.45 * SR), 6000, 15000) * env(int(.45 * SR), .16)
    for b in range(bars):
        o = b * 16
        if b % 2 == 0:
            for shift, pad in ((0, [57, 60, 64]), (16, [53, 57, 60])):
                for m in pad:
                    y = tone(m, 16 * s16, [(1, 1), (2, .5), (3, .3), (4, .15)], 9, .12)
                    put("Pad", o + shift, y, .06, .3 * (m - 58) / 6, m)
        for step, m in ((0, 81), (3, 84), (6, 88), (10, 86), (12, 84)):
            put("Bells", o + step, tone(m, .9, [(1, 1), (2.76, .35), (5.4, .12)], .28), .11, -.25, m)
        if b < 4 or 16 <= b < 18:
            continue
        for step in (0, 6, 10):
            put("Kick", o + step, kick, .55)
        root = [33, 33, 29, 31][b % 4]
        for step, length in ((0, 5.5), (6, 3.6), (10, 5.5)):
            k = int(length * s16 * SR)
            u = np.arange(k) / SR
            pitch = np.full(k, float(root))
            if step == 10 and b % 4 == 3:  # slide up a fifth
                pitch += 7 * np.clip((u - .18) / .12, 0, 1)
            y = np.tanh(1.8 * np.sin(2 * np.pi * np.cumsum(hz(pitch)) / SR)) * np.exp(-u / .7) * np.minimum(u / .004, 1) * np.minimum((k - np.arange(k)) / 500, 1)
            put("808", o + step, y, .33, 0, root)
        put("Snare", o + 8, snare, .4)
        for step in range(0, 16, 2):
            if step == 14 and b % 2:
                put("Open_Hat", o + step, ring, .2, .15)
            elif step == 12 and b % 4 == 1:
                for k in range(4):
                    put("Hat_Rolls", o + 12 + k / 2, hat, .13 + .02 * k, .15)
            else:
                put("Closed_Hat", o + step, hat, .2, .15)
    return parts, notes, lead
