"""Turn model stems into one track per sound. Every split shares out the audio it was given,
so the finished tracks always add back up to the recording."""

import numpy as np

from .audio import SR, Note, Track, db, frame_rms, istft, loudness, rms, stft
from .notes import bass_line, find_hits, polyphonic, slides
from .verify import noise_between


def gate_split(x, times, labels, groups):
    """Cut x at each hit and send the pieces to that hit's group, with 3 ms crossfades."""
    fade = int(.003 * SR)
    masks = np.zeros((len(groups), len(x)), np.float32)
    edges = [0] + [max(0, int(t * SR) - fade) for t in times[1:]] + [len(x)]
    for a, b, label in zip(edges, edges[1:], labels):
        masks[groups.index(label), a:b] = 1
    kernel = np.ones(fade) / fade
    out = {}
    for g, m in zip(groups[:-1], masks):
        smooth = np.convolve(m, kernel, "same").astype(np.float32)
        out[g] = x * smooth[:, None]
    out[groups[-1]] = x - sum(out.values()) if out else x
    return out


def describe_hit(x, t, end):
    """Tone, length and width of one hit."""
    a = int(t * SR)
    y = x[a:a + int(min(max(end - t, .03), .25) * SR)]
    y = np.pad(y, ((0, max(0, 2048 - len(y))), (0, 0)))
    mag = np.abs(np.fft.rfft(y.mean(1), 16384)) ** 2
    f = np.fft.rfftfreq(16384, 1 / SR)
    edges = [60, 200, 400, 800, 1600, 3200, 6400, 12000, 20000]
    bands = np.array([mag[(f >= l) & (f < h)].sum() for l, h in zip(edges, edges[1:])])
    bands /= bands.sum() + 1e-12
    env = frame_rms(y, 256, 64)
    after = env[env.argmax():]
    quiet = np.flatnonzero(after < env.max() * .1)
    decay = (quiet[0] if len(quiet) else len(after)) * 64 / SR
    peaky = mag.max() / (mag.sum() + 1e-12)
    side = rms(y[:, 0] - y[:, 1]) / (rms(y) + 1e-9)
    return bands, decay, peaky, side


def cluster(features, most=3, need=.32, apart=.45):
    """k-means, keeping one group unless the split is clear and the groups really differ."""
    from scipy.cluster.vq import kmeans2
    from scipy.spatial.distance import cdist

    n = len(features)
    best, best_score = np.zeros(n, int), need
    distance = cdist(features, features)
    for k in range(2, most + 1):
        if n < 6 * k:
            break
        centres, labels = kmeans2(features, k, minit="++", seed=3, iter=40)
        sizes = np.bincount(labels, minlength=k)
        if sizes.min() < max(4, .04 * n):
            continue
        if min(np.linalg.norm(centres[i] - centres[j]) for i in range(k) for j in range(i)) < apart:
            continue
        means = np.stack([distance[:, labels == j].sum(1) for j in range(k)], 1)
        own = means[np.arange(n), labels] / np.maximum(sizes[labels] - 1, 1)
        others = means / sizes
        others[np.arange(n), labels] = np.inf
        near = others.min(1)
        score = float(np.mean((near - own) / np.maximum(near, own)))
        if score > best_score:
            best, best_score = labels, score
    return best


def return_strays(kit):
    """Undo two habits of the drum model: kicks and snares echoed in the tom track, and hats in the ride."""
    ride, hats = find_hits(kit["ride"])[0], find_hits(kit["hh"], -26, .028)[0]
    if len(ride) and len(hats):
        same = np.mean([np.abs(hats - t).min() < .025 for t in ride])
        if same > .7 and loudness(kit["ride"]) < loudness(kit["hh"]) - 4:
            kit["hh"] = kit["hh"] + kit["ride"]
            kit["ride"] = np.zeros_like(kit["ride"])
    times, _ = find_hits(kit["toms"], -20, .05)
    if not len(times):
        return
    labels = []
    marks = {k: find_hits(kit[k])[0] for k in ("kick", "snare")}
    for t in times:
        near = [(np.abs(m - t).min(), k) for k, m in marks.items() if len(m)]
        gap, home = min(near, default=(1, "toms"))
        labels.append(home if gap < .025 else "toms")
    order = list(dict.fromkeys(labels))
    parts = gate_split(kit["toms"], times, labels, order)
    kit["toms"] = parts.pop("toms", np.zeros_like(kit["toms"]))
    for k, audio in parts.items():
        kit[k] = kit[k] + audio


def as_notes(times, levels, end, longest=.25):
    stops = np.append(times[1:], end)
    return [Note(float(t), float(min(t + longest, max(s, t + .02))), 0, float(v))
            for t, s, v in zip(times, stops, levels)]


def roll_flags(times, step, need=3):
    """Hits that belong to a run played faster than sixteenths."""
    flags = np.zeros(len(times), bool)
    if len(times) < need:
        return flags
    fast = np.diff(times) < step * .8
    i = 0
    while i < len(fast):
        if fast[i]:
            j = i
            while j < len(fast) and fast[j]:
                j += 1
            if j - i + 1 >= need:
                flags[i:j + 1] = True
            i = j
        i += 1
    return flags


SNARES = {
    "Snare": (38, "The main snare."),
    "Clap": (39, "Hand clap, with little low body."),
    "Rimshot": (37, "Short, woody hit."),
}


def name_snare(bands, decay, peaky):
    body = bands[:3].sum()
    if decay < .06 and (peaky > .012 or bands[3:5].sum() > .5):
        return "Rimshot"
    return "Snare" if body > .16 else "Clap"


def split_snare(x, step):
    times, levels = find_hits(x, floor_db=-20)
    if not len(times):
        return []
    end = len(x) / SR
    stops = np.append(times[1:], end)
    info = [describe_hit(x, t, s) for t, s in zip(times, stops)]
    features = np.array([np.r_[np.sqrt(b) * 3, np.log2(d + .02), min(p * 8, 1)] for b, d, p, _ in info])
    groups = cluster(features)
    names, kinds = {}, {}
    for g in sorted(set(groups), key=lambda g: -np.sum(groups == g)):
        mine = [info[i] for i in np.flatnonzero(groups == g)]
        name = name_snare(*(np.median([m[k] for m in mine], axis=0) for k in range(3)))
        body = float(np.median([m[0][:3].sum() for m in mine]))
        kinds[g] = [name, body]
    if not any(k == "Snare" for k, _ in kinds.values()):
        # Bright recordings make snares look like claps. The one with the most body is the snare.
        claps = [g for g in kinds if kinds[g][0] == "Clap"]
        g = max(claps, key=lambda g: kinds[g][1], default=None)
        if g is not None and (kinds[g][1] > .05 or len(claps) > 1):
            kinds[g][0] = "Snare"
    for g, (name, _) in kinds.items():
        same = sum(n.split("_")[0] == name for n in names.values())
        names[g] = name + (f"_{same + 1}" if same else "")
    labels = [names[g] for g in groups]
    rolls = roll_flags(times, step)
    if rolls.sum() >= 3:
        labels = ["Snare_Rolls" if r else l for r, l in zip(rolls, labels)]
    out = []
    order = list(dict.fromkeys(labels))
    for name, audio in gate_split(x, times, labels, order).items():
        pick = np.array([l == name for l in labels])
        note, about = SNARES.get(name.split("_")[0], (38, ""))
        if name == "Snare_Rolls":
            note, about = 40, "Fast runs of the snare or clap."
        elif "_" in name:
            about = "A second sound with a different tone from the first."
        out.append(Track(name, "drums", audio, [n for n, p in zip(as_notes(times, levels, end), pick) if p], note, about=about))
    return out


def split_hats(x, step):
    times, levels = find_hits(x, floor_db=-26, gap=.028)
    if not len(times):
        return []
    end = len(x) / SR
    stops = np.append(times[1:], end)
    env = frame_rms(x, 256, 64)
    decay = []
    for t, s in zip(times, stops):
        e = env[int(t * SR / 64):int(min(s, t + .6) * SR / 64) + 1]
        after = e[e.argmax():]
        low = np.flatnonzero(after < e.max() * .13)
        decay.append((low[0] if len(low) else len(after)) * 64 / SR)
    decay = np.array(decay)
    labels = np.full(len(times), "Closed_Hat", object)
    typical = np.median(decay)
    is_open = decay > max(.11, typical * 2.0)
    for i in range(1, len(times)):
        # A short hat on top of a ringing one looks long. The ring was there before the hit.
        a = int(times[i] * SR / 64)
        before, late = env[max(0, a - 6):a - 1], env[a + 40:a + 70]
        if times[i] - times[i - 1] < .4 and len(before) and len(late) and late.mean() <= before.mean() * 1.1:
            is_open[i] = False
    if is_open.sum() >= 2:
        labels[is_open] = "Open_Hat"
    rolls = roll_flags(times, step) & ~is_open
    if rolls.sum() >= 3:
        labels[rolls] = "Hat_Rolls"
    about = {"Closed_Hat": (42, "The steady ticking hats."), "Hat_Rolls": (42, "Runs faster than sixteenth notes."),
             "Open_Hat": (46, "Longer, ringing hats.")}
    order = list(dict.fromkeys(labels))
    notes = as_notes(times, levels, end)
    return [Track(name, "drums", audio, [n for n, l in zip(notes, labels) if l == name], about[name][0], about=about[name][1])
            for name, audio in gate_split(x, times, list(labels), order).items()]


def single_drum(name, x, note, about, longest=.25, floor=-20, gap=.05):
    times, levels = find_hits(x, floor, gap)
    return Track(name, "drums", x, as_notes(times, levels, len(x) / SR, longest), note, about=about)


def split_bass(x):
    notes = bass_line(x)
    if not notes:
        return [Track("Bass", "bass", x, [], program=38, about="Low end. No clear notes were found.")]
    weights = np.array([(n.end - n.start) * n.level for n in notes])
    pitches = np.array([n.pitch for n in notes])
    middle = pitches[np.argsort(pitches)][np.searchsorted(np.cumsum(weights[np.argsort(pitches)]), weights.sum() / 2)]
    deep = middle <= 38
    main = "808_Bass" if deep else "Bass_Guitar"
    labels = []
    for n in notes:
        if slides(n):
            labels.append("808_Slides" if deep else "Bass_Slides")
        elif deep and n.pitch >= max(45, middle + 12):
            labels.append("Bass_Melody")
        else:
            labels.append(main)
    for rare in ("Bass_Melody", "808_Slides", "Bass_Slides"):
        if 0 < labels.count(rare) < (4 if rare == "Bass_Melody" else 1):
            labels = [main if l == rare else l for l in labels]
    if main not in labels:
        labels = [main] * len(labels)
    text = {"808_Bass": "The sustained 808 notes.", "808_Slides": "808 notes that glide to another pitch.",
            "Bass_Guitar": "The bass line. It sits higher than an 808.", "Bass_Slides": "Bass notes that glide.",
            "Bass_Melody": "Higher bass notes above the 808."}
    order = list(dict.fromkeys(labels))
    parts = gate_split(x, [n.start for n in notes], labels, order)
    return [Track(name, "bass", audio, [n for n, l in zip(notes, labels) if l == name],
                  program=33 if name == "Bass_Guitar" else 38, about=text[name]) for name, audio in parts.items()]


def split_melody(x, beat):
    """Share the leftover melodic audio between layers, following the harmonics of detected notes."""
    notes = polyphonic(x)
    if len(notes) < 8:
        return [Track("Synth", "melodic", x, notes, program=81, about="All the melodic sound that isn't piano or guitar.")]
    size, hop = 4096, 1024
    z = stft(x, size)
    mag = np.abs(z).mean(0)
    side = np.abs(z[0] - z[1])
    bins, frames = mag.shape
    fps, width = SR / hop, SR / size

    def comb(n, count):
        f = 440 * 2 ** ((n.pitch - 69) / 12) * np.arange(1, count + 1)
        return f[f < 15000]

    rows = []
    for n in notes:
        a, b = int(n.start * fps), max(int(n.end * fps), int(n.start * fps) + 3)
        i = np.clip((comb(n, 8) / width).round().astype(int), 1, bins - 2)
        curve = mag[i, a:b]
        early, late = curve[:, :max(2, (b - a) // 4)].sum(0).mean(), curve[:, -max(1, (b - a) // 4):].sum(0).mean()
        bright = curve[2:].sum() / (curve.sum() + 1e-9)
        wide = side[i, a:b].sum() / (curve.sum() + 1e-9)
        rows.append([(n.pitch - 60) / 9, np.log2((n.end - n.start) / beat + .05) / 1.3,
                     np.clip(late / (early + 1e-9), 0, 1.5) * 1.2, bright * 1.5, np.clip(wide, 0, 1.5)])
    rows = np.array(rows)
    groups = cluster(rows, most=4, need=.2)

    # Name each group by how it behaves.
    names, info = {}, {}
    for g in sorted(set(groups), key=lambda g: -np.sum(groups == g)):
        mine = [n for n, k in zip(notes, groups) if k == g]
        pitch = np.median([n.pitch for n in mine])
        length = np.median([n.end - n.start for n in mine]) / beat
        hold = np.median(rows[groups == g, 2]) / 1.2
        if length > 1.5:
            name, info_ = "Synth_Pad", (89, "Long, held notes or chords.")
        elif pitch >= 76 and hold < .75:
            name, info_ = "Bells", (14, "High notes that ring and fade.")
        elif pitch >= 72:
            name, info_ = "High_Synth", (80, "The higher melody.")
        elif hold < .6:
            name, info_ = "Plucks", (45, "Short notes that fade quickly.")
        elif pitch < 55:
            name, info_ = "Low_Synth", (87, "Lower notes under the melody.")
        else:
            name, info_ = "Lead_Synth", (81, "The middle melody.")
        same = sum(n.rstrip("_23456") == name for n in names.values())
        names[g] = name + (f"_{same + 1}" if same else "")
        info[names[g]] = info_

    claims = {g: np.full((bins, frames), 0, np.float32) for g in names}
    f = np.arange(bins) * width
    for n, g in zip(notes, groups):
        a = max(0, int(n.start * fps) - 1)
        b = min(frames, int(n.end * fps) + 1)
        tail = min(frames, b + int(.25 * fps))
        shape = np.ones(tail - a, np.float32)
        shape[b - a:] = np.linspace(1, 0, tail - b + 1)[1:]
        for h, freq in enumerate(comb(n, 16), 1):
            # Claim what is really there near each harmonic, trusting the low ones more.
            spread = width * 1.6 + freq * .006
            lo, hi = np.searchsorted(f, [freq - 3 * spread, freq + 3 * spread])
            bump = np.exp(-.5 * ((f[lo:hi] - freq) / spread) ** 2) / h ** .7
            here = mag[lo:hi, a:tail]
            claims[g][lo:hi, a:tail] += (bump[:, None] * here.max(0) * shape).astype(np.float32)
    total = sum(claims.values())
    floor = mag * .03 + 1e-7
    out, used = [], np.zeros_like(x)
    for g, name in names.items():
        audio = istft(z * (claims[g] / (total + floor)), len(x), size)
        used += audio
        out.append(Track(name, "melodic", audio, [n for n, k in zip(notes, groups) if k == g],
                         program=info[name][0], about=info[name][1]))
    rest = x - used
    if loudness(rest) < loudness(x) - 26:
        out[0].audio = out[0].audio + rest
    else:
        out.append(Track("Ambient_Texture", "fx", rest, program=99,
                         about="Reverb, noise and quiet layers that don't follow a clear note."))
    return out


def split_transitions(track, bar, bars):
    """Pull risers, reverses and impacts out of a texture layer. Returns extra tracks and a log."""
    x = track.audio
    per_beat = 4
    env = frame_rms(x, 4410, 441)
    usual = np.median(env[env > env.max() * .01]) if env.max() > 0 else 0
    events = []

    def noisy(a, b):
        """Risers and impacts are mostly noise. Chords and notes are a few strong peaks."""
        y = x[int(max(a, 0) * SR):int(b * SR)].mean(1)
        if len(y) < 4096:
            return False
        frames = np.lib.stride_tricks.sliding_window_view(y, 2048)[::1024] * np.hanning(2048)
        power = (np.abs(np.fft.rfft(frames)) ** 2).mean(0)[20:400] + 1e-12
        return np.exp(np.log(power).mean()) / power.mean() > .12

    for b in range(1, bars + 1):
        t = b * bar
        i = int(t * 100)
        if i + 40 >= len(env):
            break
        q = [env[max(0, i - int(bar * 100 * k / per_beat)):max(1, i - int(bar * 100 * (k - 1) / per_beat))].mean()
             for k in range(4, 0, -1)]
        after = env[i:i + 30].max()
        if q[3] > usual * 2 and q[3] > q[2] * 1.25 and q[2] > q[1] * 1.15 and noisy(t - bar / 2, t):
            events.append((t - bar * 3 / 4, t, "riser or reverse"))
        elif after > usual * 3.2 and after > q[3] * 3 and noisy(t, t + .4):
            events.append((t - .02, min(t + bar / 2, len(x) / SR), "impact"))
    if not events:
        return [track], []
    mask = np.zeros(len(x), np.float32)
    for a, b, _ in events:
        mask[int(max(a, 0) * SR):int(b * SR)] = 1
    fade = int(.02 * SR)
    mask = np.convolve(mask, np.ones(fade) / fade, "same").astype(np.float32)
    fx = Track("Transition_FX", "fx", x * mask[:, None],
               [Note(max(a, 0), b, 60, float(env[int(max(a, 0) * 100):int(b * 100) + 1].max())) for a, b, _ in events],
               program=119, about="Risers, reverses and impacts around bar lines.")
    track.audio = x - fx.audio
    return [fx, track], [(int(round(b / bar)) + (k == "impact"), k) for _, b, k in events]


def activity(x, beat):
    """Stretches where a part without clear notes is playing, as notes."""
    n = max(1, round(beat * SR))
    level = frame_rms(x, n, n)
    on = level > level.max() * .1
    edges = np.flatnonzero(np.diff(np.r_[False, on, False].astype(int))).reshape(-1, 2)
    return [Note(max(0, (a - .5) * beat), min((b - .5) * beat, len(x) / SR), 60, float(level[a:b].max())) for a, b in edges]


RELATIVES = {"Crash": "Hat", "Ride": "Hat", "Open_Hat": "Hat", "Hat_Rolls": "Hat", "Closed_Hat": "Ride",
             "Rimshot": "Snare Clap", "Clap": "Snare", "Snare": "Clap", "Snare_Rolls": "Snare Clap",
             "Piano": "Melody", "Guitar": "Melody", "Vocal_Chop": "Melody"}


def fold_quiet(tracks, mix_level, margin=36):
    """Merge parts too quiet to use into their closest relative, so nothing is lost.

    A faint drum track with sound between its hits is mostly leakage, so it goes too.
    """
    def usable(t):
        level = loudness(t.audio)
        if level <= mix_level - margin:
            return False
        gap = noise_between(t) if t.family == "drums" and level < mix_level - 24 else None
        return gap is None or gap < -20

    kept = [t for t in tracks if usable(t)] or tracks[:1]
    for t in tracks:
        if any(t is k for k in kept):
            continue
        close = RELATIVES.get(t.name.rstrip("_23456"), "").split()
        family = ([k for k in kept if any(word in k.name for word in close)]
                  or [k for k in kept if k.family == t.family] or kept)
        home = max(family, key=lambda k: loudness(k.audio))
        home.audio = home.audio + t.audio
    return kept
