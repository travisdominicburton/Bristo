"""START_HERE.txt"""

import textwrap

from .trackmap import clock


def start_here(r) -> str:
    n = len(r["tracks"])
    lines = [r["title"].upper(),
             f"{r['bpm']:g} BPM   /   {r['key']}   /   4-4   /   {r['bars']} bars   /   {clock(r['seconds'])}", "",
             "HEAR THE WHOLE BEAT AND CONTROL EACH PART", ""]

    def item(mark, value):
        lines.append(textwrap.fill(value, 74, initial_indent=f"{mark:<4}", subsequent_indent="    "))

    item("1.", "Extract this ZIP first. A ZIP that is still packed won't import.")
    item("2.", f"Make a new BandLab Studio project and set the tempo to {r['bpm']:g} BPM.")
    other = r["bpm"] / 2 if r["bpm"] >= 100 else r["bpm"] * 2
    lines.append(f"    The same beat can also be counted at {other:g} BPM. The files line up at either.")
    item("3.", f"Open 01_Stems and drag the {n} WAV files into the empty track area. Each needs its own track, "
               "with its left edge at bar 1. If they land end to end, undo and add them one at a time.")
    item("4.", "Keep the silence at the start of each file, and leave time stretching off. Faders at 0 dB, "
               "pan in the centre and no effects gives you the original balance.")
    item("5.", "Use S to solo a part and M to mute it. Save the project to keep it all together.")
    lines += ["", "Open Track_Map.svg in a web browser to see when each part plays.", "",
              "PLAY THE SINGLE SOUNDS", ""]
    lines.append(textwrap.fill(f"Add a Sampler track and load the {len(r['samples'])} WAVs from 02_Sampler onto pads. They all peak "
                               "at -3 dB, so start with the volume low. The stems already contain these sounds.", 74))
    lines += ["", "EDIT THE NOTES", ""]
    lines.append(textwrap.fill("Import the file in 03_MIDI into a separate project, or it will double the beat. Choose an "
                               "instrument for each track. MIDI holds notes, not sounds, so it won't play these WAVs by "
                               "itself. Notes keep their detected timing and are not snapped to the grid.", 74))
    if r["layers"]:
        lines += ["", "OPTIONAL: THE MELODY IN LAYERS", ""]
        lines.append(textwrap.fill("04_Melody_Layers holds the Melody stem split into "
                                   f"{', '.join(n.replace('_', ' ') for n in r['layers'])}, with MIDI for each. They sound rougher "
                                   "than the stem. Use the stem or the layers, not both, or the melody will play twice.", 74))
    lines += ["", "TRACKS", ""]
    for i, t in enumerate(r["tracks"], 1):
        item(f"{i:02d}", f"{t['name'].replace('_', ' ')}: {t['about']} {t['notes']} notes.")
    lines += ["", "SAMPLER PADS", ""]
    lines += [f"{i:02d}  {s.replace('_', ' ')}" for i, s in enumerate(r["samples"], 1)]
    lines += ["", "ARRANGEMENT", "", "Bar     Time     Section"]
    lines += [f"{s['bar']:<8}{clock((s['bar'] - 1) * 240 / r['bpm']):<9}{s['label']}" for s in r["sections"]]
    if r["events"]:
        lines += ["", "Transitions: " + ", ".join(f"{k} at bar {b}" for b, k in r["events"][:12])]
    lines += ["", "FILE CHECKS", ""]
    for c in r["checks"]:
        item("OK" if c["passed"] else "NO", f"{c['name']} ({c['detail']}).")
    lines += ["", "WHAT IS NOT PERFECT", ""]
    for x in r["limits"]:
        item("-", x)
    return "\r\n".join("\n".join(lines).split("\n")) + "\r\n"
