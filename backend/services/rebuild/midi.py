"""One MIDI file with a track per instrument. Timing is kept as played, not snapped to a grid."""

import io

import mido

from services.rebuild.drums import KIT, Hits
from services.rebuild.notes import Note
from services.rebuild.timing import Grid

TICKS = 960
DRUM_CHANNEL = 9
# General MIDI instruments (counted from 0), so a player without samples still sounds close.
PROGRAMS = {
    "808_Bass": 38, "808_Slides": 38, "Piano": 0, "Guitar": 25, "Bells_Plucks": 10,
    "Synth": 81, "Pads_Strings": 89, "FX_Texture": 99, "Vocals": 53,
}


def build_midi(title: str, grid: Grid, key: str, seconds: float,
               parts: list[tuple[str, Hits | list[Note]]]) -> bytes:
    file = mido.MidiFile(type=1, ticks_per_beat=TICKS, charset="utf-8")
    end = _ticks(seconds, grid)
    head = mido.MidiTrack([
        mido.MetaMessage("track_name", name=title),
        mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(grid.bpm)),
        mido.MetaMessage("time_signature", numerator=4, denominator=4),
    ])
    root, _, mode = key.partition(" ")
    if mode:
        head.append(mido.MetaMessage("key_signature", key=_signature(root, mode)))
    head.append(mido.MetaMessage("end_of_track", time=end))
    file.tracks.append(head)

    channels = [c for c in range(16) if c != DRUM_CHANNEL]
    for i, (name, content) in enumerate(parts):
        track = mido.MidiTrack([mido.MetaMessage("track_name", name=name)])
        if isinstance(content, Hits):
            channel, pitch = DRUM_CHANNEL, KIT[name][1]
            played = [
                (t, t + grid.beat / 8, pitch, int(v))
                for t, v in zip(content.times, content.velocities)
            ]
        else:
            channel = channels[i % len(channels)]
            track.append(mido.Message("program_change", channel=channel, program=PROGRAMS.get(name, 0)))
            # A slide starts just before the last note ends, which glide synths read as legato.
            played = [
                (n.start - (0.02 if n.slide else 0), n.end, n.pitch, n.velocity) for n in content
            ]
        track.extend(_messages(played, channel, grid, end))
        file.tracks.append(track)
    out = io.BytesIO()
    file.save(file=out)
    return out.getvalue()


def _ticks(seconds: float, grid: Grid) -> int:
    return max(0, round(seconds / grid.beat * TICKS))


def _messages(played, channel: int, grid: Grid, end: int) -> list:
    spans = sorted((_ticks(a, grid), _ticks(b, grid), pitch, v) for a, b, pitch, v in played)
    # The same pitch can't start again while it sounds, so end it first.
    following: dict[int, int] = {}
    events = []
    for start, stop, pitch, velocity in reversed(spans):
        start = min(start, end - 1)
        stop = min(max(stop, start + 1), following.get(pitch, end), end)
        if stop <= start:
            continue
        following[pitch] = start
        events += [(start, 1, pitch, velocity), (stop, 0, pitch, 0)]
    messages, now = [], 0
    for tick, on, pitch, velocity in sorted(events):
        kind = "note_on" if on else "note_off"
        messages.append(mido.Message(kind, channel=channel, note=pitch, velocity=velocity, time=tick - now))
        now = tick
    messages.append(mido.MetaMessage("end_of_track", time=end - now))
    return messages


def _signature(root: str, mode: str) -> str:
    """MIDI only allows the usual spellings, such as G#m but not Abm for some keys."""
    minor = {"Db": "C#", "Ab": "G#"}
    major = {"C#": "Db", "F#": "F#"}
    return minor.get(root, root) + "m" if mode == "minor" else major.get(root, root)
