"""The two things people read: Track_Map.svg and START_HERE.txt."""

from xml.sax.saxutils import escape

import numpy as np

from services.rebuild.audio import RATE, envelope
from services.rebuild.timing import Grid

COLOURS = {"drums": "#c5f25a", "bass": "#ff9a89", "tonal": "#8ec5ff"}


def find_sections(stems: dict[str, np.ndarray], grid: Grid, bars: int) -> list[dict]:
    """Bars where instruments come in or drop out. The same mix of instruments gets one letter."""
    size = int(grid.bar * RATE)
    playing = np.zeros((bars, len(stems)))
    for column, audio in enumerate(stems.values()):
        level = np.array([
            np.sqrt(np.mean(audio[:, b * size:(b + 1) * size] ** 2))
            if b * size < audio.shape[1] else 0 for b in range(bars)
        ])
        playing[:, column] = level > 0.15 * (np.percentile(level, 90) + 1e-9)
    # Changes shorter than two bars are fills, not sections.
    starts = [0]
    for b in range(1, bars):
        here, there = playing[b:b + 2].mean(axis=0), playing[max(starts[-1], b - 2):b].mean(axis=0)
        if b - starts[-1] >= 2 and bars - b >= 2 and np.sum(np.abs(here - there) >= 0.75) >= 2:
            starts.append(b)
    sections: list[dict] = []
    known: list[np.ndarray] = []
    for start, end in zip(starts, [*starts[1:], bars]):
        pattern = playing[start:end].mean(axis=0) > 0.5
        letter = next((i for i, k in enumerate(known) if np.sum(k != pattern) <= 1), None)
        if letter is None:
            letter = len(known)
            known.append(pattern)
        name = chr(65 + letter % 26)
        if sections and sections[-1]["name"] == name:
            sections[-1]["end"] = end
        else:
            sections.append({"name": name, "start": start + 1, "end": end})
    return sections


def track_map(title: str, facts: str, stems: dict[str, np.ndarray], kinds: dict[str, str],
              grid: Grid, bars: int, sections: list[dict]) -> str:
    left, top, lane, width = 190, 120, 44, 1200
    height = top + lane * len(stems) + 40
    total = left + width + 30
    per_bar = width / bars
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {height}" '
        f'width="{total}" height="{height}" font-family="Inter, Segoe UI, Arial, sans-serif">',
        f"<title>{escape(title)}: track map</title>",
        f'<rect width="{total}" height="{height}" fill="#101110"/>',
        f'<text x="24" y="38" fill="#f1f3ee" font-size="22" font-weight="600">{escape(title)}</text>',
        f'<text x="24" y="62" fill="#a3aa9f" font-size="14">{escape(facts)}</text>',
    ]
    for i, section in enumerate(sections):
        x = left + (section["start"] - 1) * per_bar
        wide = (section["end"] - section["start"] + 1) * per_bar
        out.append(f'<rect x="{x:.1f}" y="78" width="{max(1, wide - 2):.1f}" height="20" rx="4" '
                   f'fill="{"#343830" if i % 2 else "#252823"}"/>')
        out.append(f'<text x="{x + 7:.1f}" y="93" fill="#f1f3ee" font-size="12">{section["name"]}</text>')
    step = next(s for s in (1, 2, 4, 8, 16, 32, 64) if bars / s <= 32)
    for b in range(0, bars, step):
        x = left + b * per_bar
        out.append(f'<path d="M{x:.1f} {top - 6}V{height - 30}" stroke="#252823"/>')
        out.append(f'<text x="{x:.1f}" y="{height - 12}" fill="#a3aa9f" font-size="11" '
                   f'text-anchor="middle">{b + 1}</text>')
    peaks = {name: float(np.abs(audio).max()) for name, audio in stems.items()}
    for row, (name, audio) in enumerate(stems.items()):
        # Quiet stems are drawn smaller, but still big enough to see.
        size = max(0.25, (peaks[name] / max(peaks.values())) ** 0.4)
        middle = top + lane * row + lane / 2
        colour = COLOURS[kinds[name]]
        out.append(f'<text x="24" y="{middle + 5:.0f}" fill="#f1f3ee" font-size="14">'
                   f'{row + 1:02d} {escape(name.replace("_", " "))}</text>')
        out.append(f'<path d="M{left} {middle:.0f}H{left + width}" stroke="#252823"/>')
        out.append(f'<path d="{_wave(audio, left, width, middle, lane * 0.42 * size, bars * grid.bar)}" '
                   f'fill="{colour}"/>')
    out.append("</svg>")
    return "\n".join(out)


def _wave(audio, left, width, middle, tall, seconds) -> str:
    level = envelope(audio, max(1, int(seconds * RATE / width)))[:width]
    level = np.sqrt(level / (level.max() + 1e-9)) * tall
    level[level < 0.8] = 0
    x = left + np.arange(len(level))
    up = " ".join(f"{a} {middle - h:.1f}" for a, h in zip(x, level))
    down = " ".join(f"{a} {middle + h:.1f}" for a, h in zip(x[::-1], level[::-1]))
    return f"M{up} {down}Z"


def start_here(summary: dict, samples: list[str], shift: float) -> str:
    s = summary
    bpm = f"{s['bpm']:g}"
    moved = "The files start exactly where your track starts."
    if shift > 0.001:
        moved = f"{shift:.3f} seconds of silence were added at the start so bar 1 lands on the grid."
    elif shift < -0.001:
        moved = f"{-shift:.3f} seconds of silence were cut from the start so bar 1 lands on the grid."
    key = f"{s['key']} (same notes as {s['key_relative']})" if s["key_relative"] else s["key"]
    if not s["key_sure"] and s["key_other"] not in ("", s["key_relative"]):
        key += f", or possibly {s['key_other']}"
    lines = [
        s["title"], "=" * len(s["title"]), "",
        f"Tempo:   {bpm} BPM, 4/4", f"Key:     {key}",
        f"Length:  {s['bars']} bars, {s['duration'] / 60:.0f}m {s['duration'] % 60:04.1f}s"
        if s["duration"] >= 60 else f"Length:  {s['bars']} bars, {s['duration']:.1f}s",
        f"Split by: {s['engine_name']}", "", moved, "", "",
        "REBUILD IT IN BANDLAB (use the web Studio)", "-" * 42, "",
        f"1. Create a new project. Set the tempo to {bpm} BPM BEFORE importing anything.",
        "2. Import the files in 01_Stems, one track each.",
        "3. Drag every region to the very start (bar 1). Files can come in with a gap in front.",
        "4. Leave all volumes and pans where they are and press play. It should sound like your",
        "   original. Now mute, solo, cut or replace any part.",
        "",
        f"This beat has {len(s['stems'])} stems. BandLab's free plan allows 16 tracks in a project "
        "(32 with",
        "Membership), so put the MIDI or the Sampler in a second project if you run out.", "", "",
        "PLAY THE SOUNDS YOURSELF", "-" * 24, "",
        "1. Add a track and choose Sampler.",
        "2. Load the files from 02_Sampler onto the pads, in this order:", "",
        *[f"   Pad {i:<3}{name}" for i, name in enumerate(samples, 1)], "",
        "Note names (such as A1) are the pitch of the sound. Middle C is C4.", "", "",
        "EDIT THE NOTES", "-" * 14, "",
        "Import 03_MIDI into the project. Each instrument is its own MIDI track. MIDI has no sound",
        "of its own, so pick an instrument or drum kit for each track. If BandLab puts all of the",
        "tracks into one, open the file in another program and export the tracks one by one.",
        "In 808_Slides, notes that overlap are slides from the first pitch to the second.", "", "",
        "WHAT WAS CHECKED", "-" * 16, "",
        *[f"[{'ok' if c['passed'] else 'PROBLEM'}] {c['name']}: {c['detail']}." for c in s["checks"]],
        "", "The stems always add up to your track, because every bit of it is given to some stem.",
        "That does not mean each stem is clean, and no program can check that without the original",
        "project. Solo each one and listen. The list below shows where to listen first.", "",
        f"{'Stem':<18}{'Notes':>6}  Under a louder stem", *[
            f"{t['name']:<18}{t['notes']:>6}  {t['overlap']:.0%}"
            + (f", mostly {t['under']}" if t["overlap"] >= 0.05 else "") for t in s["stems"]
        ], "", "Above 10%, the other instrument may bleed in. Above 30%, expect to hear it. A low number",
        "is a good sign, but not proof.",
        "", "", "KNOWN LIMITS", "-" * 12, "", *[f"- {text}" for text in s["limits"]], "",
    ]
    return "\n".join(lines)
