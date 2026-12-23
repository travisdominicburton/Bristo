"""Take a drum track apart into single instruments.

Every hit is found and given a type first. Then one short spectrum per type is learned from all
of its hits (non-negative matrix factor deconvolution with known onsets), and each moment of the
drum track is shared out according to how much of each sound should be there.
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.cluster.vq import kmeans2
from scipy.ndimage import maximum_filter1d, uniform_filter1d

from services.rebuild.audio import EPS, RATE, frequencies, magnitude, split_by_masks
from services.rebuild.timing import flux

SIZE, HOP = 1024, 256
FPS = RATE / HOP

# Name: (longest sound in seconds, General MIDI drum note)
KIT = {
    "Kick": (0.40, 36),
    "Snare": (0.35, 38),
    "Clap": (0.35, 39),
    "Rimshot": (0.15, 37),
    "Closed_Hat": (0.12, 42),
    "Hat_Rolls": (0.12, 42),
    "Open_Hat": (0.50, 46),
    "Percussion": (0.35, 63),
}


@dataclass
class Hits:
    times: np.ndarray  # seconds
    velocities: np.ndarray  # 1 to 127
    clean: np.ndarray = field(default_factory=lambda: np.zeros(0))  # how alone each hit is, 0 to 1


def split_drums(audio: np.ndarray) -> dict[str, tuple[np.ndarray, Hits]]:
    """Return {instrument: (audio, hits)}. The audio adds up to the input."""
    spectrum = magnitude(audio, SIZE, HOP)
    events = _classify(spectrum)
    if not events:
        return {"Percussion": (audio, Hits(np.zeros(0), np.zeros(0)))}
    learned, gains = _learn(spectrum, events)

    names = [name for name in learned if name != "Percussion"] + ["Percussion"]
    # Whatever no template explains (room, shakers, bleed) goes with the percussion. Noisy
    # sounds vary from hit to hit, so being up to twice as loud as expected is still a match.
    unexplained = np.maximum(spectrum - 2 * sum(learned.values()), 0)
    learned["Percussion"] = learned.get("Percussion", 0) + unexplained
    power = {name: learned[name] ** 2 for name in names}
    total = sum(power.values()) + EPS
    parts = split_by_masks(audio, [power[name] / total for name in names], SIZE, HOP)

    result = {}
    for name, part in zip(names, parts):
        frames = events.get(name, np.zeros(0, int))
        result[name] = (part, _measure(part, frames, power[name] / total, spectrum))
    return result


def _peaks(novelty: np.ndarray, sensitivity: float) -> np.ndarray:
    gap = 2  # hits closer than about 25 ms are one hit
    local = uniform_filter1d(novelty, int(FPS * 0.25))
    floor = local + sensitivity * novelty.std()
    top = maximum_filter1d(novelty, 2 * gap + 1) == novelty
    return np.flatnonzero(top & (novelty > floor))


def _classify(spectrum: np.ndarray) -> dict[str, np.ndarray]:
    """Find hits and name them. A moment can hold several, such as a kick under a hat."""
    level = spectrum / (spectrum.max() + EPS)
    hz = frequencies(SIZE)
    ranges = {"low": (30, 130), "mid": (300, 5000), "high": (7000, 16000)}
    strikes = np.concatenate([
        _peaks(flux(level, hz, *span), sensitivity) for span, sensitivity in
        ((ranges["low"], 0.8), (ranges["mid"], 0.6), (ranges["high"], 0.4))
    ])
    if not len(strikes):
        return {}
    strikes = np.unique(strikes)
    frames = [strikes[0]]
    for frame in strikes[1:]:
        if frame - frames[-1] > 4:
            frames.append(frame)
    frames = np.array([f for f in frames if f < level.shape[1] - 4])
    if not len(frames):
        return {}

    # What each hit adds to the sound that was already there.
    before = np.stack([level[:, max(0, f - 4):max(1, f - 1)].mean(axis=1) for f in frames])
    after = np.stack([level[:, f:f + 6].mean(axis=1) for f in frames])
    added = np.maximum(after - before, 0)
    band = {name: (hz >= lo) & (hz < hi) for name, (lo, hi) in ranges.items()}
    energy = {name: np.sqrt((added[:, bins] ** 2).sum(axis=1)) for name, bins in band.items()}

    def loud(values: np.ndarray, share: float) -> np.ndarray:
        return values > share * np.percentile(values, 97)

    events: dict[str, np.ndarray] = {}
    kick = loud(energy["low"], 0.35)
    # A plain kick clicks a little. Only what is above that click counts as a second sound.
    click = _ratio(energy["mid"], energy["low"], kick)
    mid = np.maximum(energy["mid"] - 1.5 * click * energy["low"] * kick, 0)
    body = loud(mid, 0.3) & (mid > 0.25 * energy["high"])
    events["Kick"] = frames[kick]

    sizzle = _ratio(energy["high"], mid, body)
    high = np.maximum(energy["high"] - 1.3 * sizzle * mid * body, 0)
    hat = high > 0.12 * np.percentile(energy["high"], 90)

    _name_bodies(events, frames, body, added, level, hz)
    _name_hats(events, frames[hat], level[band["high"]].mean(axis=0))
    return {name: found for name, found in events.items() if len(found)}


def _ratio(top: np.ndarray, bottom: np.ndarray, where: np.ndarray) -> float:
    """The usual top:bottom ratio of one sound, judged by its hits that have the least on top."""
    return float(np.percentile(top[where] / (bottom[where] + EPS), 30)) if where.any() else 0.0


def _decay(level: np.ndarray, frame: int, limit: int = 60) -> int:
    """Frames until a sound has dropped to a quarter of its peak."""
    tail = level[frame:frame + limit]
    top = int(np.argmax(tail[:6]))
    below = np.flatnonzero(tail[top:] < 0.25 * tail[top])
    return int(below[0]) if len(below) else len(tail) - top


def _name_bodies(events, frames, body, added, level, hz) -> None:
    """Group the snare-like hits by sound, then name each group by its spectrum."""
    index = np.flatnonzero(body)
    if not len(index):
        return
    use = (hz > 160) & (hz < 12000)
    edges = np.geomspace(160, 12000, 19)
    shape = np.stack([
        added[index][:, (hz >= lo) & (hz < hi + 45)].mean(axis=1)
        for lo, hi in zip(edges[:-1], edges[1:])
    ], axis=1)
    shape = np.log10(shape / (np.linalg.norm(shape, axis=1, keepdims=True) + EPS) + 0.02)
    groups = _cluster(shape)

    body_level = level[use].mean(axis=0)
    taken: dict[str, list] = {}
    order = sorted(set(groups), key=lambda g: -np.sum(groups == g))
    for group in order:
        members = index[groups == group]
        average = added[members].mean(axis=0) ** 2
        total = average[use].sum() + EPS
        thump = average[(hz > 160) & (hz < 450)].sum() / total
        centre = (average[use] * hz[use]).sum() / total
        peak = average[use].max() / total
        length = np.median([_decay(body_level, frames[m]) for m in members]) / FPS
        if length < 0.05 and peak > 0.15:
            name = "Rimshot"
        elif thump > 0.2 and peak < 0.6:
            name = "Snare"
        elif 700 < centre < 4500 and peak < 0.3:
            name = "Clap"
        else:
            name = "Percussion"
        # Two groups with one name: the bigger one keeps it.
        if name in taken:
            name = "Percussion"
        taken.setdefault(name, []).extend(frames[members])
    for name, found in taken.items():
        events[name] = np.sort(np.array(found))


def _cluster(shape: np.ndarray) -> np.ndarray:
    """Split into up to three groups, but only where the groups are clearly apart."""
    best = np.zeros(len(shape), dtype=int)
    if len(shape) < 6:
        return best
    best_score = 0.45
    for count in (2, 3):
        _, labels = kmeans2(shape, count, minit="++", seed=7)
        sizes = np.bincount(labels, minlength=count)
        centres = [shape[labels == g].mean(axis=0) for g in range(count) if sizes[g]]
        apart = min(np.linalg.norm(a - b) for i, a in enumerate(centres) for b in centres[:i]) \
            if len(centres) == count else 0
        if sizes.min() < 2 or apart < 0.9:  # about 4 dB in every band
            continue
        distance = np.linalg.norm(shape[:, None] - shape[None], axis=2)
        scores = []
        for i, label in enumerate(labels):
            inside = distance[i][labels == label].sum() / (sizes[label] - 1)
            outside = min(distance[i][labels == o].mean() for o in range(count) if o != label)
            scores.append((outside - inside) / (max(inside, outside) + EPS))
        if np.mean(scores) > best_score:
            best, best_score = labels, float(np.mean(scores))
    return best


def _name_hats(events, frames: np.ndarray, level: np.ndarray) -> None:
    if not len(frames):
        return
    length = np.array([_decay(level, f) for f in frames]) / FPS
    gaps = np.diff(frames, append=frames[-1] + int(FPS)) / FPS
    opened = (length > 0.09) & (gaps > 0.09) & (length > 1.8 * np.median(length))
    events["Open_Hat"] = frames[opened]
    closed = frames[~opened]

    # A roll is at least four hits, clearly faster than the usual pattern.
    rolling = np.zeros(len(closed), dtype=bool)
    if len(closed) > 6:
        steps = np.diff(closed)
        fast = steps < 0.75 * np.median(steps)
        start = None
        for i, quick in enumerate([*fast, False]):
            if quick and start is None:
                start = i
            elif not quick and start is not None:
                if i - start >= 3:
                    rolling[start:i + 1] = True
                start = None
    events["Closed_Hat"] = closed[~rolling]
    events["Hat_Rolls"] = closed[rolling]


def _plausible(name: str, template: np.ndarray) -> None:
    """Drums only fade after they are struck, and hats have no low end.

    Without this, a hat that always comes just before a kick would learn the kick too.
    """
    # A kick drops in pitch, so its lowest part peaks last.
    attack = 22 if name == "Kick" else 7
    np.minimum.accumulate(template[:, attack:], axis=1, out=template[:, attack:])
    if name in ("Closed_Hat", "Hat_Rolls", "Open_Hat"):
        template[frequencies(SIZE) < 2000] = 1e-7


def _learn(spectrum: np.ndarray, events: dict[str, np.ndarray]):
    """Fit one short spectrum per instrument, and how hard each hit is."""
    bins, count = spectrum.shape
    lead = 2  # windows see a hit slightly before it happens
    padded = np.pad(spectrum, ((0, 0), (lead, 80))) + 1e-7
    # Rolls are the same hat, so they learn together and are only separated at the end.
    shared = {"Hat_Rolls": "Closed_Hat"} if "Closed_Hat" in events else {}
    voices: dict[str, np.ndarray] = {}
    for name, frames in events.items():
        voices.setdefault(shared.get(name, name), []).append(frames)
    voices = {name: np.concatenate(frames) for name, frames in voices.items()}

    templates, gains = {}, {}
    for name, frames in voices.items():
        length = lead + int(KIT[name][0] * FPS)
        cuts = np.stack([padded[:, f:f + length] for f in frames])
        # Start from the quietest third at each point: other sounds only ever add.
        templates[name] = np.percentile(cuts, 30, axis=0) + 1e-6
        gains[name] = np.ones(len(frames))
        _plausible(name, templates[name])

    def model(name: str, frames=None, strengths=None) -> np.ndarray:
        frames = voices[name] if frames is None else frames
        strengths = gains[name] if strengths is None else strengths
        out = np.zeros_like(padded)
        length = templates[name].shape[1]
        for frame, gain in zip(frames, strengths):
            out[:, frame:frame + length] += gain * templates[name]
        return out

    parts = {name: model(name) for name in voices}
    for _ in range(12):
        for name, frames in voices.items():
            ratio = padded / (sum(parts.values()) + 1e-7)
            template, gain = templates[name], gains[name]
            length = template.shape[1]
            weighted = np.zeros_like(template)
            for i, frame in enumerate(frames):
                piece = ratio[:, frame:frame + length]
                weighted += gain[i] * piece
                gain[i] *= float((template * piece).sum() / template.sum())
            template *= weighted / (gain.sum() + EPS)
            _plausible(name, template)
            scale = np.median(gain) + EPS
            template *= scale
            gain /= scale
            parts[name] = model(name)

    learned = {}
    for name in events:
        voice = shared.get(name, name)
        if voice in shared.values():
            own = np.isin(voices[voice], events[name])
            learned[name] = model(voice, voices[voice][own], gains[voice][own])
        else:
            learned[name] = parts[voice]
    return {name: part[:, lead:lead + count] for name, part in learned.items()}, gains


def _measure(part: np.ndarray, frames: np.ndarray, mask: np.ndarray, spectrum: np.ndarray) -> Hits:
    if not len(frames):
        return Hits(np.zeros(0), np.zeros(0), np.zeros(0))
    peaks, times, clean = [], [], []
    mono = np.abs(part).max(axis=0)
    for frame in frames:
        start = max(0, frame * HOP - 256)
        piece = mono[start:frame * HOP + 1400]
        top = float(piece.max()) if len(piece) else 0.0
        peaks.append(top)
        # The hit starts where it first reaches a third of its peak.
        times.append((start + (int(np.argmax(piece >= top / 3)) if len(piece) else 0)) / RATE)
        window = slice(frame, frame + 12)
        loudness = spectrum[:, window]
        clean.append(float((mask[:, window] * loudness).sum() / (loudness.sum() + EPS)))
    peaks = np.array(peaks)
    loudest = np.percentile(peaks, 95) + EPS
    velocities = np.clip(np.rint(112 * np.sqrt(peaks / loudest)), 1, 127)
    keep = peaks > 0.03 * loudest
    return Hits(np.array(times)[keep], velocities[keep], np.array(clean)[keep])
