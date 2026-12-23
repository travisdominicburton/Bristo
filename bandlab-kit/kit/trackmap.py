"""Track_Map.svg: every track's level across the arrangement."""

from xml.sax.saxutils import escape

import numpy as np

COLORS = {"drums": "#f2b36b", "bass": "#ff7d78", "melodic": "#83dfce", "fx": "#a9a5f5"}


def clock(seconds):
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def track_map(title, tracks, bpm, key, bars, sections, seconds):
    left, width, row, top = 350, 1660, 62, 245
    high = top + row * len(tracks) + 70
    per_bar = width / bars
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="2080" height="{high}" viewBox="0 0 2080 {high}" '
         'font-family="Segoe UI, Arial, sans-serif">',
         f"<title>{escape(title)} - {len(tracks)} audio tracks across {bars} bars</title>",
         f'<rect width="2080" height="{high}" fill="#0c1018"/>']

    def text(x, y, size, fill, value, anchor="start", weight=400):
        s.append(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
                 f'text-anchor="{anchor}">{escape(value)}</text>')

    text(58, 51, 19, "#83dfce", f"ARRANGEMENT   /   {len(tracks)} AUDIO TRACKS", weight=650)
    text(55, 119, 48, "#ebeff8", title if len(title) < 42 else title[:40] + "…", weight=700)
    text(2015, 68, 25, "#e1e4ef", f"{bpm:g} BPM     /     {key}     /     4/4     /     {bars} BARS     /     {clock(seconds)}", "end", 600)
    text(2015, 112, 22, "#b0bcd2", f"Start all {len(tracks)} WAVs at bar 1. Keep the silence before each part.", "end")
    for i, (bar, label) in enumerate(sections):
        stop = sections[i + 1][0] if i + 1 < len(sections) else bars + 1
        x, w = left + (bar - 1) * per_bar, (stop - bar) * per_bar - 3
        s.append(f'<rect x="{x:.1f}" y="157" width="{max(w, 1):.1f}" height="40" rx="5" fill="#232b3a"/>')
        if w > len(label) * 11:
            text(x + w / 2, 184, 19, "#d4dce9", label, "middle", 600)
        if w > 28:
            text(x + 1, 222, 18, "#afb8cd", str(bar), weight=600)
        s.append(f'<line x1="{x:.1f}" y1="232" x2="{x:.1f}" y2="{high - 60}" stroke="#263044"/>')
    for i, t in enumerate(tracks):
        y = top + i * row
        text(58, y + 38, 22, "#dfe5f1", f"{i + 1:02d}  {t.name.replace('_', ' ')}", weight=600)
        s.append(f'<rect x="{left}" y="{y + 4}" width="{width}" height="{row - 8}" rx="4" fill="#121826"/>')
        points = 1100
        size = max(1, len(t.audio) // points)
        peak = np.abs(t.audio[:size * points]).max(1).reshape(points, -1).max(1)
        peak = peak / max(peak.max(), 1e-6) * (row / 2 - 7)
        xs = left + np.arange(points) * width / points
        mid = y + row / 2
        shape = [f"{x:.1f},{mid - max(p, .3):.1f}" for x, p in zip(xs, peak)]
        shape += [f"{x:.1f},{mid + max(p, .3):.1f}" for x, p in zip(xs[::-1], peak[::-1])]
        s.append(f'<polygon points="{" ".join(shape)}" fill="{COLORS[t.family]}"/>')
    text(58, high - 24, 18, "#8b96ad", "Row numbers match the filenames in 01_Stems. Each row has its own vertical scale.")
    s.append("</svg>")
    return "\n".join(s)
