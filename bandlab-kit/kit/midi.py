"""One multitrack MIDI file. Notes keep their detected timing instead of being quantized."""

import mido
import numpy as np

PPQ = 960
BEND_RANGE = 12


def velocities(notes, floor=18):
    if not notes:
        return []
    level = np.array([n.level for n in notes])
    top = np.percentile(level, 95) + 1e-9
    return np.clip(np.round(108 * np.minimum(level / top, 1.17) ** .6), floor, 127).astype(int).tolist()


def write_midi(path, title, tracks, bpm, sections):
    file = mido.MidiFile(type=1, ticks_per_beat=PPQ)

    def ticks(seconds):
        return max(0, round(seconds * bpm / 60 * PPQ))

    lead = [(0, 0, mido.MetaMessage("track_name", name=title.encode("latin-1", "replace").decode("latin-1"))),
            (0, 1, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm))),
            (0, 2, mido.MetaMessage("time_signature", numerator=4, denominator=4))]
    lead += [((bar - 1) * 4 * PPQ, 3, mido.MetaMessage("marker", text=label)) for bar, label in sections]
    chunks = [lead]
    channels = [c for c in range(16) if c != 9]
    used = 0
    for number, t in enumerate(tracks, 1):
        drum = t.family == "drums"
        channel = 9 if drum else channels[used % 15]
        used += not drum
        events = [(0, 0, mido.MetaMessage("track_name", name=f"{number:02d} {t.name.replace('_', ' ')}"))]
        if not drum:
            events.append((0, 1, mido.Message("program_change", channel=channel, program=t.program)))
        bends = any(abs(v) > .3 for n in t.notes for _, v in n.bend)
        if bends:
            for control, value in ((101, 0), (100, 0), (6, BEND_RANGE), (38, 0)):
                events.append((0, 2, mido.Message("control_change", channel=channel, control=control, value=value)))
        ends = {}
        for n, v in sorted(zip(t.notes, velocities(t.notes)), key=lambda p: p[0].start):
            key = t.drum_note if drum else n.pitch
            a, b = ticks(n.start), max(ticks(n.start) + 10, ticks(n.end))
            if a < ends.get(key, 0):  # never overlap the same key
                a = ends[key]
                if b <= a:
                    continue
            ends[key] = b
            if bends:
                last = None
                for when, amount in [(n.start, n.bend[0][1] if n.bend else 0)] + n.bend:
                    value = int(np.clip(round(amount / BEND_RANGE * 8192), -8192, 8191))
                    if last is None or abs(value - last) > 25:
                        events.append((min(ticks(when), b - 1), 4, mido.Message("pitchwheel", channel=channel, pitch=value)))
                        last = value
            events.append((a, 5, mido.Message("note_on", channel=channel, note=key, velocity=v)))
            events.append((b, 3, mido.Message("note_off", channel=channel, note=key, velocity=0)))
        chunks.append(events)
    for events in chunks:
        track = mido.MidiTrack()
        now = 0
        for when, _, message in sorted(events, key=lambda e: (e[0], e[1])):
            track.append(message.copy(time=when - now))
            now = when
        file.tracks.append(track)
    file.save(path)
