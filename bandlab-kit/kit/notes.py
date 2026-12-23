"""Note detection: many notes at once (Spotify's Basic Pitch model) and single bass lines."""

from functools import cache
from pathlib import Path

import numpy as np

from .audio import SR, Note, db, frame_rms, rms

RATE, HOP, WINDOW = 22050, 256, 43844
KEEP, EDGE = 142, 15  # frames used from the middle of each window
MODEL = Path(__file__).parent / "assets" / "basic_pitch.onnx"


@cache
def _session():
    import onnxruntime

    return onnxruntime.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def _activations(x: np.ndarray):
    import librosa

    mono = librosa.resample(x.mean(1), orig_sr=SR, target_sr=RATE).astype(np.float32)
    mono /= max(np.abs(mono).max(), 1e-6)
    count = int(np.ceil(len(mono) / (KEEP * HOP)))
    padded = np.pad(mono, (EDGE * HOP, WINDOW + KEEP * HOP))
    notes, onsets = [], []
    session = _session()
    for k in range(count):
        window = padded[k * KEEP * HOP:][:WINDOW][None, :, None]
        note, onset = session.run(
            ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
            {session.get_inputs()[0].name: window})
        notes.append(note[0, EDGE:EDGE + KEEP])
        onsets.append(onset[0, EDGE:EDGE + KEEP])
    return np.concatenate(notes), np.concatenate(onsets)


def polyphonic(x: np.ndarray, low: int = 33, high: int = 103) -> list[Note]:
    if rms(x) < 1e-4:
        return []
    note, onset = _activations(x)
    fps = RATE / HOP
    rise = np.maximum(note - np.vstack([np.zeros((2, 88)), note[:-2]]), 0)
    onset = np.maximum(onset, rise * onset.max() / max(rise.max(), 1e-6))
    found = []
    level = frame_rms(x, 2048, SR // 100)
    for p in range(low - 21, high - 20):
        o, n = onset[:, p], note[:, p]
        peaks = np.flatnonzero((o[1:-1] > .4) & (o[1:-1] >= o[:-2]) & (o[1:-1] > o[2:])) + 1
        # A new start inside a note that is still sounding needs to be a strong one.
        peaks = np.array([a for a in peaks if n[max(0, a - 3)] < .3 or o[a] > .58], int)
        for i, a in enumerate(peaks):
            stop = peaks[i + 1] if i + 1 < len(peaks) else len(n)
            # Quiet or fast-fading notes, like bells, start clearly but read weakly afterwards.
            low_mark = min(.27, .5 * n[a:min(a + 10, stop)].max())
            quiet, b = 0, a + 1
            while b < stop and quiet < 10:
                quiet = quiet + 1 if n[b] < low_mark else 0
                b += 1
            b -= quiet
            if b - a < 6 or low_mark < .06 or (low_mark < .25 and o[a] < .6):
                continue
            loud = level[int(a / fps * 100):int(a / fps * 100) + 10]
            found.append(Note(a / fps, b / fps, p + 21,
                              float(n[a:b].mean() * (loud.max() if len(loud) else 0))))
    top = max((n.level for n in found), default=0)
    return sorted((n for n in found if n.level > top * .04), key=lambda n: (n.start, n.pitch))


def find_hits(x: np.ndarray, floor_db: float = -24, gap: float = .035, window: int = 256, back: int = 5):
    """Drum hits: start times in seconds and peak levels."""
    hop = 128
    env = frame_rms(x, window, hop)
    if env.max() < 1e-4:
        return np.zeros(0), np.zeros(0)
    top = np.percentile(env[env > env.max() * .05], 90)
    level = np.maximum(db(env), db(top) - 50)
    rise = level - np.minimum.reduce([np.roll(level, k) for k in range(1, back + 1)])
    rise[:back] = level[:back] - level.min()
    peak = np.maximum.reduce([np.roll(env, -k) for k in range(back)])
    ok = ((rise > 5) & (rise >= np.roll(rise, 1)) & (rise > np.roll(rise, -1))
          & (db(peak) > db(top) + floor_db))
    times, levels = [], []
    for i in np.flatnonzero(ok):
        high = env[i:i + back].max()
        j = i
        while j > max(0, i - back - 3) and env[j] > high * .15:
            j -= 1
        t = j * hop / SR
        if times and t - times[-1] < gap:
            if high > levels[-1] * 1.5 and t - times[-1] < gap / 2:
                levels[-1] = high
            continue
        times.append(t)
        levels.append(high)
    return np.array(times), np.array(levels)


def bass_line(x: np.ndarray) -> list[Note]:
    """Single notes with pitch curves, so 808 slides survive as pitch bends."""
    import librosa

    rate, hop = SR // 5, 88
    if rms(x) < 1e-4:
        return []
    mono = librosa.resample(x.mean(1), orig_sr=SR, target_sr=rate)
    f0, _, sure = librosa.pyin(mono, fmin=26, fmax=330, sr=rate, frame_length=1024, hop_length=hop)
    pitch = 69 + 12 * np.log2(np.nan_to_num(f0, nan=440.0) / 440)
    level = np.interp(np.arange(len(f0)) * hop / rate,
                      np.arange(0, len(x), 441) / SR, frame_rms(x, 1764, 441))
    top = np.percentile(level, 98)
    live = ~np.isnan(f0) & (level > top * .06)
    dt = hop / rate
    # Longer windows than for drums, or the bass wave itself looks like a string of hits.
    starts, _ = find_hits(x, floor_db=-20, gap=.07, window=1764, back=14)
    starts = starts + .012
    cut = set((starts / dt).round().astype(int))

    # Short dropouts in the pitch reading don't end a note.
    edges = np.flatnonzero(np.diff(np.r_[False, live, False].astype(int)))
    runs = [list(r) for r in edges.reshape(-1, 2)]
    joined = []
    for r in runs:
        if joined and r[0] - joined[-1][1] <= 5 and not any(joined[-1][1] - 2 <= c <= r[0] + 2 for c in cut):
            joined[-1][1] = r[1]
        else:
            joined.append(r)

    out = []
    for a, b in joined:
        p = pitch[a:b].copy()
        good = live[a:b]
        p = np.interp(np.arange(b - a), np.flatnonzero(good), p[good])
        # Median filter removes single wrong readings but keeps slides.
        pad = np.pad(p, 3, mode="edge")
        p = np.median(np.lib.stride_tricks.sliding_window_view(pad, 7), axis=1)
        breaks = {0, b - a} | {c - a for c in cut if a + 6 < c < b - 6}
        # A jump that completes within 40 ms is a new note, anything slower is a slide.
        for i in range(4, len(p) - 6):
            if abs(p[i + 2] - p[i - 2]) > .7 and np.ptp(p[i + 2:i + 6]) < .3 and np.ptp(p[max(0, i - 5):i - 1]) < .3:
                if min(abs(i - k) for k in breaks) > 5:
                    breaks.add(i)
        marks = sorted(breaks)
        for s, e in zip(marks, marks[1:]):
            if e - s < 6:
                continue
            q = p[s:e]
            settle = min(6, len(q) // 3)  # skip the punch at the start
            body = q[settle:]
            base = int(round(float(np.median(body[:max(4, len(body) // 3)]))))
            bend = [((a + s + i) * dt, float(q[i] - base)) for i in range(settle, len(q), 2)]
            out.append(Note((a + s) * dt, (a + e) * dt, base, float(level[a + s:a + e].max()), bend))
    return out


def slides(note: Note) -> bool:
    """True when the pitch travels a semitone or more and stays there for a moment."""
    v = np.array([b for _, b in note.bend])
    if len(v) < 8:
        return False
    third = max(3, len(v) // 4)
    return bool(abs(np.median(v[-third:]) - np.median(v[:third])) >= .8)
