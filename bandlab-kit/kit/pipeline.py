"""Turn one instrumental into a BandLab kit.

    python -m kit.pipeline song.mp3 output_folder --title "My Beat" [--bpm 140] [--first 0.42]

Prints one JSON line per step, which the web server reads.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from . import guide, midi, sampler, separate, split, trackmap, verify
from .audio import SR, KitError, Note, Track, db, decode, loudness, rms, share_residual, shift
from .grid import find_key, find_sections, fit_grid
from .notes import find_hits, polyphonic

MAX_SECONDS = 10 * 60
ORDER = ["Kick", "808_Bass", "808_Slides", "Bass_Guitar", "Bass_Slides", "Bass", "Bass_Melody", "Snare", "Clap",
         "Rimshot", "Snare_Rolls", "Closed_Hat", "Hat_Rolls", "Open_Hat", "Percussion", "Crash", "Ride"]


def say(step, percent, **more):
    print(json.dumps({"step": step, "percent": percent, **more}), flush=True)


def align(audio, grid):
    """Where to read the upload from so that bar 1 is a real downbeat, and how long the kit is."""
    if grid.first < .012 or grid.bar - grid.first < .012:
        start = 0  # already cut to the bar
    else:
        start = round(grid.first * SR)
    lead = audio[:max(start, 0)]
    if start > 0 and len(lead) and np.abs(lead).max() > .003:
        start -= round(grid.bar * SR)  # there is a pickup, so keep it inside bar 1
    bars = int(np.ceil((len(audio) - start) / SR / grid.bar - 1e-3))
    return start, bars


def to_pcm(tracks, mix):
    """16-bit stems whose sum is exactly the 16-bit mix, all at one shared gain."""
    peak = max(float(np.abs(mix).max()), *(float(np.abs(t.audio).max()) for t in tracks))
    gain = min(1.0, .985 / peak)
    reference = np.rint(mix * gain * 32767).astype(np.int32)
    block = 256
    count = -(-len(mix) // block)
    strength = np.zeros((len(tracks), count))
    pcm = []
    left = reference.copy()
    for i, t in enumerate(tracks):
        v = np.rint(t.audio * gain * 32767).astype(np.int32)
        pcm.append(v)
        left -= v
        padded = np.pad(np.abs(v).max(1), (0, count * block - len(v)))
        strength[i] = padded.reshape(count, block).max(1)
    owner = strength.argmax(0).repeat(block)[:len(mix)]
    for i, v in enumerate(pcm):  # rounding errors go to whichever part is loudest just then
        mine = owner == i
        v[mine] += left[mine]
    return [np.clip(v, -32768, 32767).astype(np.int16) for v in pcm], reference, gain


def limits(r, tracks, shares, gaps, grid, vocal_db):
    out = ["The parts were estimated from a finished recording, not taken from the original session. Sounds that "
           "overlap, and detail lost to MP3 compression, can't be fully recovered.",
           "The stems adding back up exactly proves nothing was lost. It does not prove each part is clean, "
           "so solo each one before you rely on it."]
    dirty = [(t.name, s, o) for t, (s, o) in zip(tracks, shares) if s > .15]
    for name, share, other in sorted(dirty, key=lambda d: -d[1])[:6]:
        out.append(f"{name.replace('_', ' ')} shares about {share:.0%} of its sound with {other.replace('_', ' ')}.")
    noisy = [t.name.replace("_", " ") for t, g in zip(tracks, gaps) if g is not None and g > -20]
    if noisy:
        out.append(f"Some other sound can be heard between the hits in: {', '.join(noisy)}.")
    names = {t.name: loudness(t.audio) for t in tracks}
    if "Kick" not in names and any(t.family == "bass" for t in tracks):
        out.append("No separate kick was found. If the beat has one, its punch is part of the bass track.")
    if r["layers"]:
        out.append("The files in 04_Melody_Layers sound rougher than the stems. Splitting one melody into layers leaves holes in the sound.")
    if vocal_db > -30:
        out.append("A voice, or something that sounds like one, was found and put on Vocal Chop. Faint traces can remain elsewhere.")
    if grid.spread_ms > 15:
        out.append(f"Drum hits sit about {grid.spread_ms:.0f} ms from the grid on average, from swing, a loose feel or a "
                   "wrong tempo. If parts don't line up in BandLab, make the kit again with the BPM typed in.")
    if grid.drift_ms > 25:
        out.append(f"The timing moves about {grid.drift_ms:.0f} ms between start and end. The audio was not stretched to hide this.")
    if r["key_margin"] < .05:
        out.append(f"The key is a close call. {r['key']} fits best, but a related key is nearly as likely.")
    out.append("MIDI pitches, chords, slides and velocities are detected automatically. Dense chords are the least reliable.")
    out.append("Layered hits, such as a snare and clap at the same moment, stay together on one track.")
    out.append("Names describe how a part sounds. The original instruments and presets are unknown.")
    out.append("This kit has not been opened inside BandLab itself.")
    if r["gain_db"] < -.05:
        out.append(f"Everything was turned down by {-r['gain_db']:.1f} dB so that no single stem clips. The balance is unchanged.")
    return out


def build(source: Path, out: Path, title: str, bpm=None, first=None):
    out.mkdir(parents=True, exist_ok=True)
    say("Reading the recording", 2)
    audio = decode(source)
    seconds = len(audio) / SR
    if seconds > MAX_SECONDS:
        raise KitError(f"This recording is longer than {MAX_SECONDS // 60} minutes.")
    if seconds < 8 or rms(audio) < 1e-4:
        raise KitError("This recording is too short or silent.")

    say("Separating instruments", 5)
    stems = share_residual(audio, separate.separate_stems(audio))
    say("Separating drums", 35)
    has_drums = loudness(stems["drums"]) > loudness(audio) - 40
    kit = {}
    if has_drums:
        kit = share_residual(stems["drums"], separate.separate_drums(stems["drums"]))

    say("Finding tempo, key and bar 1", 55)
    tonal = stems["bass"] + stems["other"] + stems["piano"] + stems["guitar"]
    timing = {k: (kit[k], find_hits(kit[k])[0]) for k in ("kick", "snare", "hh") if k in kit}
    grid = fit_grid(timing, tonal, seconds, bpm, first)
    key, margin = find_key(tonal)
    start, bars = align(audio, grid)
    length = round(bars * grid.bar * SR)
    mix = shift(audio, start, length)
    stems = {k: shift(v, start, length) for k, v in stems.items()}
    kit = {k: shift(v, start, length) for k, v in kit.items()}

    say("Splitting drums and bass", 60)
    step = grid.beat / 4
    if grid.bpm < 100:  # slow counts use thirty-seconds the way fast counts use sixteenths
        step *= .75
    tracks = []
    if has_drums:
        split.return_strays(kit)
        tracks.append(split.single_drum("Kick", kit["kick"], 36, "The kick, or the punch at the front of the 808."))
        tracks += split.split_snare(kit["snare"], step)
        tracks += split.split_hats(kit["hh"], step)
        tracks.append(split.single_drum("Percussion", kit["toms"], 47, "Toms and other pitched hits."))
        tracks.append(split.single_drum("Crash", kit["crash"], 49, "Crash cymbals.", 1.5, -16, .25))
        tracks.append(split.single_drum("Ride", kit["ride"], 51, "Ride cymbal or steady metallic hits.", .6))
    else:
        stems["other"] = stems["other"] + stems["drums"]
    tracks += split.split_bass(stems["bass"])

    say("Splitting melodic layers", 68)
    for stem, name, program, about in (("piano", "Piano", 0, "Piano or electric piano."), ("guitar", "Guitar", 25, "Guitar or a guitar-like pluck."),
                                       ("vocals", "Vocal_Chop", 54, "Voice samples, or synths that sound like a voice.")):
        tracks.append(Track(name, "melodic", stems[stem], program=program, about=about))
    # Cutting the melody into layers damages its sound, so it stays whole as a stem.
    # The layers go in a folder of their own.
    layers = split.split_melody(stems["other"], grid.beat)
    tracks.append(Track("Melody", "melodic", stems["other"].copy(), sorted((n for t in layers for n in t.notes), key=lambda n: n.start),
                        program=81, about="All the synths and other melodic sound that isn't piano or guitar."))
    events = []
    if layers[-1].name == "Ambient_Texture":
        extra, events = split.split_transitions(layers.pop(), grid.bar, bars)
        layers += extra
    level = loudness(mix)
    vocal_db = loudness(stems["vocals"]) - level
    tracks = split.fold_quiet(tracks, level)
    layers = [t for t in layers if loudness(t.audio) > level - 36]
    if len(layers) < 2 or not any(t.name == "Melody" for t in tracks):
        layers = []
    for t in tracks + layers:
        if not t.notes and t.name in ("Piano", "Guitar", "Vocal_Chop"):
            t.notes = polyphonic(t.audio)
        if not t.notes:
            t.notes = split.activity(t.audio, grid.beat)
            for n in t.notes:
                n.pitch = 60

    def place(t):
        base = re.sub(r"_\d$", "", t.name)
        return ORDER.index(base) if base in ORDER else 50 + 10 * (t.family == "fx"), t.name

    tracks.sort(key=place)
    sections = find_sections(tracks, grid.bar, bars)

    say("Writing stems, samples and MIDI", 78)
    pcm, reference, gain = to_pcm(tracks, mix)
    safe = re.sub(r"[^\w-]+", "_", title, flags=re.ASCII).strip("_")[:60] or "Instrumental"
    base = f"{safe}_{grid.bpm:g}BPM".replace(".", "_")
    names = [f"{i:02d}_{t.name}" for i, t in enumerate(tracks, 1)]
    work = out / "kit"
    shutil.rmtree(work, ignore_errors=True)  # never mix in files from an earlier run
    shutil.rmtree(out / "preview", ignore_errors=True)
    for folder in ("01_Stems", "02_Sampler", "03_MIDI"):
        (work / folder).mkdir(parents=True, exist_ok=True)
    for name, data in zip(names, pcm):
        sf.write(work / "01_Stems" / f"{name}.wav", data, SR, subtype="PCM_16")
    if layers:
        folder = work / "04_Melody_Layers"
        folder.mkdir()
        for i, t in enumerate(layers, 1):
            data = np.rint(np.clip(t.audio * gain, -1, 1) * 32767).astype(np.int16)
            sf.write(folder / f"{i:02d}_{t.name}.wav", data, SR, subtype="PCM_16")
        midi.write_midi(folder / f"{base}_Melody_Layers.mid", title, layers, grid.bpm, sections)
    samples = sampler.make_samples(tracks, mix, grid.bar, bars)
    pads = [f"{i:02d}_{n}" for i, (n, _) in enumerate(samples, 1)]
    for name, (_, data) in zip(pads, samples):
        sf.write(work / "02_Sampler" / f"{name}.wav", np.rint(data * 32767).astype(np.int16), SR, subtype="PCM_16")
    midi.write_midi(work / "03_MIDI" / f"{base}_Multitrack.mid", title, tracks, grid.bpm, sections)
    picture = trackmap.track_map(title, tracks, grid.bpm, key, bars, sections, length / SR)
    (work / "Track_Map.svg").write_text(picture, encoding="utf-8")

    say("Checking every track", 86)
    shares = verify.bleed(tracks)
    gaps = [verify.noise_between(t) if t.family == "drums" else None for t in tracks]
    result = {
        "title": title, "bpm": grid.bpm, "key": key, "key_margin": round(margin, 3), "bars": bars,
        "seconds": round(length / SR, 3), "first": round(start / SR, 4), "first_sample": start,
        "spread_ms": round(grid.spread_ms, 1), "drift_ms": round(grid.drift_ms, 1),
        "gain_db": round(float(db(gain)), 2), "zip": f"{base}_BandLab_Kit.zip",
        "tracks": [{"name": t.name, "file": n, "family": t.family, "about": t.about, "notes": len(t.notes),
                    "level_db": round(loudness(t.audio), 1), "shared": round(s, 3), "shared_with": o,
                    "between_hits_db": None if g is None else round(g, 1)}
                   for t, n, (s, o), g in zip(tracks, names, shares, gaps)],
        "layers": [t.name for t in layers], "samples": [n for n, _ in samples],
        "sections": [{"bar": b, "label": l} for b, l in sections],
        "events": events, "checks": [],
    }
    result["limits"] = limits(result, tracks, shares, gaps, grid, vocal_db)

    # The text file reports the checks, so pack once to run them and again to include them.
    path = out / result["zip"]
    for _ in range(2):
        (work / "START_HERE.txt").write_bytes(guide.start_here(result).encode("utf-8"))
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for f in sorted(work.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(work).as_posix())
        checks = verify.check_zip(path, reference, names)
        result["checks"] = [{"name": n, "passed": bool(p), "detail": d} for n, p, d in checks]

    say("Preparing the preview", 95)
    (out / "preview").mkdir(exist_ok=True)
    for i, name in enumerate(names):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(work / "01_Stems" / f"{name}.wav"),
                        "-ar", "24000", "-b:a", "96k", str(out / "preview" / f"{i}.mp3")], check=True)
    (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    say("Done", 100)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--title")
    p.add_argument("--bpm", type=float)
    p.add_argument("--first", type=float)
    a = p.parse_args()
    try:
        build(a.source, a.out, a.title or a.source.stem, a.bpm, a.first)
    except KitError as error:
        say("Failed", 100, error=str(error))
        sys.exit(1)
    except Exception:
        traceback.print_exc()
        say("Failed", 100, error="Something went wrong while making the kit. The details are in the job's log.txt.")
        sys.exit(1)


if __name__ == "__main__":
    main()
