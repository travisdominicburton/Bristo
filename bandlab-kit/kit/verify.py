"""Checks on the finished files, read back from the ZIP, and honest estimates of bleed."""

import io
import zipfile
from xml.etree import ElementTree

import mido
import numpy as np
import soundfile as sf
from scipy import signal

from .audio import SR, db, frame_rms, rms


def leakage(tracks):
    """[target][source]: share of the target's energy that could have leaked in from the source.

    Two different sounds playing together score near zero. When the same sound is in both, the
    quieter copy is the leak, so a loud part isn't blamed for its own faint trace elsewhere.
    """
    n = 2048
    spectra = np.stack([signal.stft(t.audio.mean(1), SR, nperseg=n, noverlap=0, boundary=None)[2] for t in tracks])
    z = spectra.transpose(1, 0, 2).astype(np.complex64)  # (bins, tracks, windows)
    cross = np.abs(z @ z.conj().transpose(0, 2, 1)) ** 2
    power = (np.abs(z) ** 2).sum(2)  # (bins, tracks)
    coherence = cross / (power[:, :, None] * power[:, None, :] + 1e-20)
    coherence = np.clip(coherence - 1 / z.shape[2], 0, 1)
    smaller = np.minimum(power[:, :, None], power[:, None, :])
    return (coherence * smaller).sum(0) / (power.sum(0)[:, None] + 1e-20)


def bleed(tracks):
    """For each track, the other track it shares the most sound with."""
    if len(tracks) < 2:
        return [(0.0, "")] * len(tracks)
    shares = leakage(tracks)
    np.fill_diagonal(shares, -1)
    return [(float(row.max()), tracks[int(row.argmax())].name) for row in shares]


def noise_between(track):
    """How far the sound drops between drum hits, in dB. Lower is cleaner."""
    env = frame_rms(track.audio, 441, 441)
    busy = np.zeros(len(env), bool)
    for n in track.notes:
        busy[int(n.start * 100):int(n.start * 100) + 40] = True
    if busy.all() or not busy.any():
        return None
    gaps = env[~busy]
    return float(db(np.percentile(gaps, 90) + 1e-7) - db(np.percentile(env[busy], 95) + 1e-7))


def check_zip(path, reference, names):
    """Open every file in the finished ZIP. Returns [(check, passed, detail)]."""
    checks = []
    with zipfile.ZipFile(path) as z:
        checks.append(("ZIP opens and is undamaged", z.testzip() is None, path.name))
        files = z.namelist()
        stems = [f for f in files if f.startswith("01_Stems/")]
        pads = [f for f in files if f.startswith("02_Sampler/")]
        midis = [f for f in files if f.startswith("03_MIDI/")]
        total = np.zeros(reference.shape, np.int32)
        right, silent = True, []
        layers = [f for f in files if f.startswith("04_Melody_Layers/") and f.endswith(".wav")]
        for f in stems + pads + layers:
            data = z.read(f)
            info = sf.info(io.BytesIO(data))
            right &= (info.samplerate, info.channels, info.subtype, info.format) == (SR, 2, "PCM_16", "WAV")
            pcm = sf.read(io.BytesIO(data), dtype="int16")[0]
            if np.abs(pcm).max() < 30:
                silent.append(f)
            if f in stems or f in layers:
                right &= len(pcm) == len(reference)
                if f in stems and len(pcm) == len(reference):
                    total += pcm
        checks.append(("Every WAV is stereo, 44.1 kHz, 16-bit, and all stems are the same length", bool(right),
                       f"{len(stems)} stems of {len(reference):,} samples, {len(pads)} pads"))
        checks.append(("No silent files", not silent, ", ".join(silent) or "all have sound"))
        gap = int(np.abs(total - reference).max())
        checks.append(("Stems add back up to the instrumental", gap == 0,
                       "identical, sample for sample" if gap == 0 else f"largest difference {gap} of 32768"))
        checks.append(("1 to 16 sampler pads", 0 < len(pads) <= 16, str(len(pads))))
        try:
            song = mido.MidiFile(file=io.BytesIO(z.read(midis[0])))
            count = sum(m.type == "note_on" for t in song.tracks for m in t)
            ok = len(song.tracks) == len(names) + 1 and count > 0
            checks.append(("MIDI opens with one track per stem", ok, f"{len(song.tracks) - 1} tracks, {count} notes"))
        except Exception as error:
            checks.append(("MIDI opens with one track per stem", False, str(error)))
        try:
            ElementTree.fromstring(z.read("Track_Map.svg"))
            checks.append(("Track map opens", True, "valid SVG"))
        except ElementTree.ParseError as error:
            checks.append(("Track map opens", False, str(error)))
        want = {"01_Stems", "02_Sampler", "03_MIDI", "Track_Map.svg", "START_HERE.txt"}
        if layers:
            want.add("04_Melody_Layers")
        checks.append(("ZIP holds exactly the right parts", {f.split("/")[0] for f in files} == want, ", ".join(sorted(want))))
    return checks
