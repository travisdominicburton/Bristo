"""Measure a finished kit against the made-up beat it came from.

    python -m tests.score write beat.mp3        makes the test recording
    python -m tests.score check kit_folder      scores the kit made from it
"""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from tests.beat import SR, make


def write(path):
    parts, _, _ = make()
    wav = Path(path).with_suffix(".wav")
    sf.write(wav, sum(parts.values()) * .9, SR)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-b:a", "256k", str(path)], check=True)


def sdr(truth, guess):
    """Higher is better. 0 dB means the error is as loud as the part itself."""
    scale = (truth * guess).sum() / ((guess ** 2).sum() + 1e-12)
    return 10 * np.log10((truth ** 2).sum() / (((truth - scale * guess) ** 2).sum() + 1e-12))


def check(folder):
    import io
    import zipfile

    r = json.loads((Path(folder) / "result.json").read_text(encoding="utf-8"))
    print(f"{r['bpm']} BPM (made at 140), {r['key']}, bar 1 at {r['first']} s (made at 0.37), spread {r['spread_ms']} ms")
    parts, _, _ = make()
    stems = {}
    with zipfile.ZipFile(Path(folder) / r["zip"]) as z:
        for t in r["tracks"]:
            stems[t["name"]] = sf.read(io.BytesIO(z.read(f"01_Stems/{t['file']}.wav")), dtype="float32")[0]
    start = r["first_sample"]
    n = len(next(iter(stems.values())))
    truth = {}
    for k, v in parts.items():
        v = np.pad(v, ((max(0, -start), 0), (0, 0)))[max(0, start):][:n]
        truth[k] = np.pad(v, ((0, n - len(v)), (0, 0))) * .9
    truth["melody"] = truth["Bells"] + truth["Pad"]
    for t in r["tracks"]:
        scores = {k: sdr(v, stems[t["name"]]) for k, v in truth.items()}
        best = max(scores, key=scores.get)
        print(f"{t['name']:<18}{t['notes']:>4} notes  {t['level_db']:>6} dB  closest to {best:<11} SDR {scores[best]:5.1f}  "
              f"shared {t['shared']:.2f} {t['shared_with']}")
    print("true note counts", {k: len(v) for k, v in make()[1].items()})
    print("failed checks:", [c for c in r["checks"] if not c["passed"]])


if __name__ == "__main__":
    {"write": write, "check": check}[sys.argv[1]](sys.argv[2])
