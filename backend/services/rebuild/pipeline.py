"""The whole job: one audio file in, one BandLab-ready ZIP out."""

import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

import config
from services.downloader import Converted, ConverterError
from services.rebuild import audio as au
from services.rebuild import check, documents, midi, sampler, separate, timing, tonal
from services.rebuild.drums import KIT, Hits, split_drums
from services.rebuild.notes import Note, chroma, transcribe

MAX_TRACKS = 16  # BandLab's free plan
FAINT = 10 ** (-35 / 20)  # parts this far below the mix are leftovers, not instruments
ORDER = [*KIT, "808_Bass", "808_Slides", "Piano", "Guitar", "Bells_Plucks", "Synth",
         "Pads_Strings", "FX_Texture", "Vocals"]

Report = Callable[[str, float], None]


def rebuild(source: Path, title: str, bpm: float | None, folder: Path,
            report: Report) -> tuple[Converted, dict]:
    """`report` gets a stage name and a percentage, and may raise to cancel."""
    report("reading", 0)
    mix = au.decode(source, config.MAX_REBUILD_MINUTES * 60)
    grid = timing.find_grid(mix, bpm)

    report("separating", 5)
    parts, engine = separate.separate(mix, lambda done: report("separating", 5 + 60 * done))

    report("drums", 66)
    stems: dict[str, np.ndarray] = {}
    played: dict[str, Hits | list[Note]] = {}
    for name, (stem, hits) in split_drums(parts.pop("drums")).items():
        stems[name], played[name] = stem, hits
    grid = _refine(grid, played)

    report("instruments", 74)
    for name, (stem, notes) in tonal.split_bass(parts.pop("bass")).items():
        stems[name], played[name] = stem, notes
    rest = parts.pop("other")
    level = au.rms(mix)
    vocals = "vocals" in parts and au.rms(parts["vocals"]) > FAINT * level
    for name, part in parts.items():
        if au.rms(part) > FAINT * level:
            stems[name.capitalize()] = part
        else:
            rest = rest + part
    stems.update(tonal.split_other(rest))
    stems, played = _tidy(stems, played, level)

    mix, shift = _align(mix, grid)
    stems = {name: _shift(stem, shift, mix.shape[1]) for name, stem in stems.items()}
    moved = shift / au.RATE
    grid = timing.Grid(grid.bpm, 0.0)

    tonal_names = [n for n in stems if n not in KIT and not n.startswith("808")]
    for i, name in enumerate(tonal_names):
        report("notes", 80 + 8 * i / len(tonal_names))
        played[name] = transcribe(stems[name])
    for name, content in played.items():
        if name not in tonal_names:
            played[name] = _move(content, moved)

    report("packing", 89)
    bass = [n for name in ("808_Bass", "808_Slides") for n in played.get(name, [])]
    melody = [n for name in tonal_names if name != "FX_Texture" for n in played[name]]
    key, sure, other = timing.find_key(chroma(bass, 1.5) + chroma(melody))
    seconds = mix.shape[1] / au.RATE
    bars = max(1, int(np.ceil(seconds / grid.bar - 0.1)))

    # Turning everything down equally keeps the balance when a part peaks above full scale.
    peak = max(float(np.abs(stem).max()) for stem in stems.values())
    gain = min(1.0, 0.999 / peak)
    stems = {name: stem * gain for name, stem in stems.items()}
    kinds = {n: "drums" if n in KIT else "bass" if n.startswith("808") else "tonal" for n in stems}
    sections = documents.find_sections(stems, grid, bars)
    hidden = check.overlap(stems)
    summary = {
        "title": title, "bpm": grid.bpm, "key": key, "key_sure": sure, "key_other": other,
        "key_relative": timing.relative(key),
        "bars": bars, "duration": seconds, "engine": engine,
        "engine_name": separate.describe(engine), "sections": sections,
        "stems": [
            {"name": n, "kind": kinds[n], "notes": _count(played.get(n)),
             "overlap": hidden[n][0], "under": hidden[n][1]} for n in stems
        ],
        "limits": _limits(
            engine, vocals, gain, grid, stems, sure,
            "Percussion" in stems and not _count(played.get("Percussion")),
        ),
        "checks": [],
    }

    samples = sampler.choose_samples(stems, played, grid)
    summary["samples"] = len(samples)
    files: list[Path] = []
    work = folder / "work"
    for sub in ("01_Stems", "02_Sampler", "03_MIDI"):
        (work / sub).mkdir(parents=True, exist_ok=True)
    for i, (name, stem) in enumerate(stems.items(), 1):
        report("packing", 89 + 4 * i / len(stems))
        files.append(work / "01_Stems" / f"{i:02d}_{name}.wav")
        au.write_wav(files[-1], stem)
    for i, sample in enumerate(samples, 1):
        files.append(work / "02_Sampler" / f"{i:02d}_{sample.name}.wav")
        au.write_wav(files[-1], sample.audio)
    safe = _safe(title)
    files.append(work / "03_MIDI" / f"{safe}.mid")
    files[-1].write_bytes(midi.build_midi(
        title, grid, key, seconds, [(n, played[n]) for n in stems if _count(played.get(n))]
    ))
    files.append(work / "Track_Map.svg")
    about = f"{grid.bpm:g} BPM   {key}   {bars} bars   {len(stems)} stems"
    files[-1].write_text(
        documents.track_map(title, about, stems, kinds, grid, bars, sections), encoding="utf-8"
    )

    result = folder / "rebuild.zip"
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for path in files:
            archive.write(path, path.relative_to(work).as_posix())
    report("checking", 95)
    summary["checks"], _ = check.verify(result, mix, gain)
    # Finding no notes is worth telling, but the stems are still good.
    failed = [c for c in summary["checks"] if not c["passed"] and c["name"] != "MIDI has notes"]
    if failed:
        raise ConverterError("check_failed", f"The result failed a check: {failed[0]['detail']}.")
    guide = documents.start_here(summary, [s.name for s in samples], moved)
    with zipfile.ZipFile(result, "a", zipfile.ZIP_DEFLATED) as archive:
        # Notepad and old editors need Windows line endings.
        archive.writestr("START_HERE.txt", guide.replace("\n", "\r\n"))
    for path in files:
        path.unlink()
    return Converted(path=result, filename=f"{safe}_BandLab.zip"), summary


def _count(content) -> int:
    return 0 if content is None else len(content.times if isinstance(content, Hits) else content)


def _refine(grid: timing.Grid, played: dict) -> timing.Grid:
    """Hits are timed more exactly than the first estimate, so centre the grid on them."""
    times = np.concatenate([played[n].times for n in ("Kick", "Snare", "Clap") if n in played]
                           or [np.zeros(0)])
    if len(times) < 8:
        return grid
    step = grid.beat / 4
    offsets = (times - grid.downbeat + step / 2) % step - step / 2
    near = offsets[np.abs(offsets) < 0.03]
    if len(near) < len(times) / 2:
        return grid
    downbeat = grid.downbeat + float(np.median(near))
    # Being less than 2 ms off can't be heard, and moving would only change the file.
    return timing.Grid(grid.bpm, 0.0 if abs(downbeat) < 0.002 else downbeat % grid.bar)


def _align(mix: np.ndarray, grid: timing.Grid) -> tuple[np.ndarray, int]:
    """Put bar 1 at the start: cut silence, or add some in front of a pickup."""
    offset = int(round(grid.downbeat * au.RATE))
    if not offset:
        return mix, 0
    # MP3s smear a trace of each hit backwards, so ignore the last 30 ms.
    before = np.abs(mix[:, :max(1, offset - au.RATE * 3 // 100)]).max()
    silent = before < 0.003 * np.abs(mix).max()
    shift = -offset if silent else int(round(grid.bar * au.RATE)) - offset
    return _shift(mix, shift, mix.shape[1] + shift), shift


def _shift(audio: np.ndarray, shift: int, length: int) -> np.ndarray:
    if shift > 0:
        audio = np.pad(audio, ((0, 0), (shift, 0)))
    return audio[:, -shift if shift < 0 else 0:][:, :length]


def _move(content, seconds: float):
    if isinstance(content, Hits):
        return Hits(np.maximum(0, content.times + seconds), content.velocities, content.clean)
    return [Note(max(0.0, n.start + seconds), n.end + seconds, n.pitch, n.velocity, n.slide)
            for n in content]


def _tidy(stems: dict, played: dict, level: float) -> tuple[dict, dict]:
    """Fold near-silent parts into a neighbour, and stay within BandLab's track limit."""
    def loudness(name: str) -> float:
        return au.rms(stems[name])

    def neighbour(name: str) -> str | None:
        same = [n for n in stems if n != name and (n in KIT) == (name in KIT)
                and n.startswith("808") == name.startswith("808")]
        # A quiet drum leftover is least noticeable among other percussion.
        if name in KIT and "Percussion" in same:
            return "Percussion"
        return max(same or [n for n in stems if n != name], key=loudness, default=None)

    # Single quiet hats are real, so anything with several hits stays.
    for name in sorted(stems, key=loudness):
        extra = len(stems) > MAX_TRACKS
        faint = loudness(name) < 1e-4 or (
            loudness(name) < FAINT / 3 * level and _count(played.get(name)) < 4
        )
        target = neighbour(name)
        if (faint or extra) and target:
            stems[target] = stems[target] + stems.pop(name)
            played.pop(name, None)
    order = sorted(stems, key=ORDER.index)
    return {name: stems[name] for name in order}, {n: played[n] for n in order if n in played}


def _limits(engine, vocals, gain, grid, stems, sure, leftovers) -> list[str]:
    limits = [
        "This is a reconstruction. Sounds that overlap in the finished track, and detail that MP3 "
        "removed, can't be recovered exactly.",
        "Melodic stems are grouped by how they sound (plucked, held, noisy). Two instruments that "
        "sound alike, such as two synths, end up in one stem.",
        "Drum names are a best guess from the sound. A hat that plays right under a snare may stay "
        "in the snare stem.",
        "Effects such as reverb stay in the stems. They can't be turned into BandLab effect settings.",
        "The MIDI is a transcription. Check fast rolls and full chords by ear.",
    ]
    if engine == "basic":
        limits.insert(0, "Demucs wasn't installed, so this used basic filters. Expect clear bleed "
                         "between stems. Install Demucs and run it again for a much cleaner split.")
    if vocals:
        limits.insert(0, "Something that sounds like a voice was found. It is in the Vocals stem.")
    if "Piano" in stems:
        limits.append("Piano is the model's weakest instrument. Check that stem first.")
    if leftovers:
        limits.append("No clear percussion hits were found, so that stem only holds what was left "
                      "over from the other drums (room, tails and bleed).")
    if gain < 1:
        limits.append(f"All stems were turned down by {-au.db(gain):.1f} dB together, because one of "
                      "them would have clipped. The balance is unchanged.")
    if grid.bpm != round(grid.bpm):
        limits.append(f"The tempo isn't a whole number ({grid.bpm:g}). If BandLab rounds it, the "
                      "stems still match each other but drift from the grid.")
    if not sure:
        limits.append("The key was a close call. Trust your ears over the label.")
    return limits


def _safe(title: str) -> str:
    return re.sub(r"[^\w.-]+", "_", title).strip("._")[:80] or "Instrumental"
