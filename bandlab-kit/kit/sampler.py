"""Pick up to 16 short, playable cuts from the finished tracks."""

import numpy as np

from .audio import SR, db, frame_rms, rms

PEAK = 10 ** (-3 / 20)


def finish(y, fade_in=.001, fade_out=.02):
    """Trim silence, fade the edges and set the peak to -3 dB."""
    env = frame_rms(y, 128, 32)
    loud = np.flatnonzero(env > env.max() * .003)
    if not len(loud) or env.max() < 1e-4:
        return None
    y = y[max(0, loud[0] * 32 - 48):min(len(y), loud[-1] * 32 + 64)].copy()
    if len(y) < .02 * SR:
        return None
    a, b = max(2, int(fade_in * SR)), min(int(fade_out * SR), len(y) // 3)
    y[:a] *= np.linspace(0, 1, a)[:, None]
    y[-b:] *= np.linspace(1, 0, b)[:, None]
    return y * (PEAK / np.abs(y).max())


def best_hits(track, mix, count=1, longest=.6):
    """The hits with the least other sound around them."""
    env = frame_rms(track.audio, 1024, 441)
    rest = frame_rms(mix - track.audio, 1024, 441)
    top = max(n.level for n in track.notes)
    scored = []
    for i, n in enumerate(track.notes):
        after = track.notes[i + 1].start if i + 1 < len(track.notes) else n.start + longest
        room = min(after - n.start, longest)
        a = int(n.start * 100)
        b = a + max(3, int(min(room, .2) * 100))
        clean = db(env[a:b].mean() + 1e-7) - db(rest[a:b].mean() + 1e-7)
        scored.append((clean + 20 * min(room / longest, 1) + .5 * db(n.level / top), n, room))
    scored.sort(key=lambda s: -s[0])
    out = []
    for _, n, room in scored:
        if all(abs(np.log2(n.level / m.level)) > .4 for m, _ in out):
            out.append((n, room))
        if len(out) == count:
            break
    return out


def cut(audio, start, length):
    a = max(0, int((start - .002) * SR))
    return audio[a:a + int(length * SR)]


def best_bars(track, mix, bar, bars, count):
    """The stretch where this part is loud and the rest is quiet."""
    n = round(bar * count * SR)
    best, where = -1e9, 0
    for b in range(0, max(1, bars - count + 1)):
        a = round(b * bar * SR)
        mine, all_ = rms(track.audio[a:a + n]), rms(mix[a:a + n])
        score = db(mine) * 1.0 + .7 * (db(mine) - db(all_ + 1e-7))
        if mine > 1e-4 and score > best:
            best, where = score, a
    return track.audio[where:where + n]


def make_samples(tracks, mix, bar, bars, limit=16):
    """Returns [(name, audio)], most useful first."""
    first, second = [], []
    kick = next((t for t in tracks if t.name == "Kick"), None)
    long_hit = {"Open_Hat": .8, "Crash": 2.5, "Ride": 1.5, "Percussion": .6}
    for t in tracks:
        if t.family == "drums" and t.notes:
            if t.name.endswith("Rolls"):
                # The longest unbroken run.
                runs, run = [], [t.notes[0]]
                for n in t.notes[1:]:
                    if n.start - run[-1].start < bar / 14:
                        run.append(n)
                    else:
                        runs.append(run)
                        run = [n]
                run = max(runs + [run], key=len)[:16]
                first.append((t.name, cut(t.audio, run[0].start, run[-1].start - run[0].start + .15), .02))
                continue
            picks = best_hits(t, mix, 2, long_hit.get(t.name, .5))
            for i, (n, room) in enumerate(picks):
                (second if i else first).append((t.name + ("_Alt" if i else ""), cut(t.audio, n.start, room), .02))
        elif t.family == "bass" and t.notes:
            # An 808's punch often lands in the kick track, so the bass cuts include it.
            def with_kick(n):
                y = cut(t.audio, n.start, min(n.end - n.start + .08, 3)).copy()
                if kick is not None and "808" in t.name:
                    k = cut(kick.audio, n.start, .12)[:len(y)]
                    y[:len(k)] += k * np.linspace(1, 0, len(k))[:, None] ** .5
                return y
            whole = sorted(t.notes, key=lambda n: n.level * min(n.end - n.start, bar / 2), reverse=True)
            low = whole[0]
            first.append((f"{t.name}_{note_name(low.pitch)}", with_kick(low), .04))
            other = next((n for n in whole if abs(n.pitch - low.pitch) >= 3), None)
            if other:
                second.insert(0, (f"{t.name}_{note_name(other.pitch)}", with_kick(other), .04))
        elif t.family == "melodic" or t.name == "Transition_FX":
            if t.name == "Transition_FX" and t.notes:
                n = max(t.notes, key=lambda n: n.level)
                first.append((t.name, cut(t.audio, n.start, n.end - n.start + .3), .05))
                continue
            first.append((t.name + "_2bar", best_bars(t, mix, bar, bars, 2), .005))
            alone = [n for n in t.notes if n.end - n.start > .15 and not any(
                m is not n and m.start < n.end and m.end > n.start for m in t.notes)]
            if alone:
                n = max(alone, key=lambda n: n.level * min(n.end - n.start, 1))
                second.append((f"{t.name}_{note_name(n.pitch)}", cut(t.audio, n.start, min(n.end - n.start + .1, 3)), .03))
    out = []
    for name, y, fade in first + second:
        done = finish(y, fade_out=fade)
        if done is not None:
            out.append((name, done))
        if len(out) == limit:
            break
    return out


def note_name(pitch):
    return ["C", "Cs", "D", "Eb", "E", "F", "Fs", "G", "Ab", "A", "Bb", "B"][pitch % 12] + str(pitch // 12 - 1)
