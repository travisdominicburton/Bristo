"""Mix a kit's stems back into one song, and make enhanced versions of it.

Every step is gentle and limited, because the audio has usually been through a limiter and
lossy compression already, and heavy processing would bring those flaws out.
"""

import subprocess
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from .audio import SR, KitError, db, decode, rms

MAX_SECONDS = 10 * 60
CEILING_DB = -1.0  # true peak; leaves room for the overshoot MP3 and AAC add
PREVIEW_LUFS = -16.0

# Octave bands, and how a modern rap or trap master usually spreads its energy over them, in dB.
EDGES = [20, 40, 80, 160, 320, 640, 1250, 2500, 5000, 10000, 14000]
TARGET = np.array([-5, -4, -8, -12, -13, -14, -15, -17, -19, -25.0])
MIDS = slice(4, 8)  # 320 Hz to 5 kHz, which the other bands are compared with
MOST_CUT = np.array([3, 3, 3, 3, 2, 2, 2, 2, 2, 2.0])
MOST_BOOST = np.array([1, 1.5, 2, 1.5, 2, 2, 2.5, 3, 3, 3.0])

# amount: how far to move towards the target. drive: the most the limiter may take off peaks.
STRENGTHS = {
    "light": {"amount": .5, "harmonics": .10, "width_db": 1.5, "lufs": -11.0, "drive_db": 2.0},
    "strong": {"amount": .9, "harmonics": .20, "width_db": 3.0, "lufs": -9.5, "drive_db": 4.0},
}


def mix_stems(paths: list[Path]) -> np.ndarray:
    """Add the stems up, starting together, without the silence at either end."""
    total = np.zeros((0, 2), np.float32)
    for path in paths:
        stem = decode(path)
        if len(stem) > MAX_SECONDS * SR:
            raise KitError(f"These tracks are longer than {MAX_SECONDS // 60} minutes.")
        if len(stem) > len(total):
            stem, total = total, stem
        total[:len(stem)] += stem
    loud = np.flatnonzero(np.abs(total).max(1) > .001) if len(total) else []
    if not len(loud) or rms(total) < 1e-4:
        raise KitError("These tracks are silent.")
    return total[max(0, loud[0] - SR // 50):loud[-1] + SR // 5]


def measure_lufs(x: np.ndarray) -> float:
    run = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
        input=x.astype("<f4").tobytes(), capture_output=True)
    report = run.stderr.decode("utf-8", "replace")
    try:
        return float(report[report.rindex("Summary:"):].split("I:")[1].split()[0])
    except (ValueError, IndexError):
        raise KitError("The loudness of this song couldn't be measured.")


def band_levels(x: np.ndarray) -> np.ndarray:
    f, power = signal.welch(x, SR, nperseg=8192, axis=0)
    power = power.sum(1)
    return np.array([10 * np.log10(power[(f >= a) & (f < b)].sum() + 1e-15) for a, b in zip(EDGES, EDGES[1:])])


def tone_gains(x: np.ndarray, amount: float) -> np.ndarray:
    """How much to turn each band up or down, in dB."""
    level = band_levels(x)
    level -= level[MIDS].mean() - TARGET[MIDS].mean()
    # Nothing there to bring out, as above the cutoff of a low-bitrate file: leave it alone.
    empty = level < TARGET - 20
    return np.where(empty, 0, np.clip((TARGET - level) * amount, -MOST_CUT * amount, MOST_BOOST * amount))


def equalize(x: np.ndarray, gains: np.ndarray) -> np.ndarray:
    """Smooth, linear-phase EQ through the middle of each band. Also removes rumble under 20 Hz."""
    centres = np.sqrt(np.array(EDGES[:-1]) * np.array(EDGES[1:]))
    f = np.linspace(0, SR / 2, 8193)
    curve = np.interp(np.log2(np.maximum(f, 1)), np.log2(centres), gains)
    curve = 10 ** (curve / 20) * 1 / np.sqrt(1 + (18 / np.maximum(f, .1)) ** 8)
    taps = signal.firwin2(8191, f, curve, fs=SR)
    return signal.oaconvolve(x, taps[:, None], mode="same", axes=0).astype(np.float32)


def add_harmonics(x: np.ndarray, amount: float) -> np.ndarray:
    """Overtones of the deep bass, so an 808 can still be heard on phones and small speakers."""
    low = signal.sosfilt(signal.butter(4, 110, "low", fs=SR, output="sos"), x.mean(1))
    level = np.percentile(np.abs(low), 99)
    if level < 1e-3:
        return x
    bent = np.tanh(2 * low / level + .3)  # the offset adds even overtones, which sound warmer
    band = signal.butter(2, [90, 500], "band", fs=SR, output="sos")
    return x + (signal.sosfilt(band, bent) * level * amount)[:, None].astype(np.float32)


def widen(x: np.ndarray, gain_db: float) -> np.ndarray:
    """Turn up what differs between left and right, and keep the deep bass in the centre."""
    mid, side = x.mean(1), (x[:, 0] - x[:, 1]) / 2
    ratio = float(db(rms(side)) - db(rms(signal.sosfilt(signal.butter(2, 300, "high", fs=SR, output="sos"), mid))))
    gain_db *= float(np.clip((-4 - ratio) / 6, 0, 1))  # already wide: leave it
    high = signal.sosfiltfilt(signal.butter(1, 300, "high", fs=SR, output="sos"), side)
    side = signal.sosfiltfilt(signal.butter(1, 100, "high", fs=SR, output="sos"), side) + high * (10 ** (gain_db / 20) - 1)
    return np.stack([mid + side, mid - side], 1).astype(np.float32)


BLOCK = 32


def block_peaks(x: np.ndarray) -> np.ndarray:
    """True peak (between samples too) of each block of 32 samples."""
    count = -(-len(x) // BLOCK)
    x = np.pad(x, ((0, count * BLOCK - len(x)), (0, 0)))
    out, size, edge = [], BLOCK * 32768, BLOCK * 2
    for start in range(0, len(x), size):
        a, b = max(0, start - edge), min(len(x), start + size + edge)
        up = np.abs(signal.resample_poly(x[a:b], 4, 1, axis=0)).max(1)
        up = up[(start - a) * 4:(min(len(x), start + size) - a) * 4]
        out.append(up.reshape(-1, BLOCK * 4).max(1))
    return np.concatenate(out)


def true_peak_db(x: np.ndarray) -> float:
    return float(db(block_peaks(x).max()))


def limit(x: np.ndarray, ceiling_db: float = CEILING_DB) -> np.ndarray:
    """Look-ahead limiter. It lets go slowly, since a fast release would distort an 808."""
    need = np.minimum(0, ceiling_db - db(block_peaks(x)))
    if need.min() == 0:
        return x
    step = 60 * BLOCK / SR  # recovers 60 dB per second
    held, last = need.tolist(), 0.0
    for i, value in enumerate(held):
        last = held[i] = min(value, last + step)
    ahead = 7  # blocks, about 5 ms
    gain = ndimage.minimum_filter1d(np.array(held), 2 * ahead + 1, mode="nearest")
    window = np.hanning(2 * ahead + 1)[1:-1]
    gain = ndimage.convolve1d(gain, window / window.sum(), mode="nearest")
    at = (np.arange(len(gain)) + .5) * BLOCK
    curve = 10 ** (np.interp(np.arange(len(x)), at, gain) / 20)
    return trim(x * curve[:, None].astype(np.float32), ceiling_db)


def trim(x: np.ndarray, ceiling_db: float = CEILING_DB) -> np.ndarray:
    """Turn the whole song down if any peak is above the ceiling."""
    return x * np.float32(10 ** (min(0.0, ceiling_db - true_peak_db(x)) / 20))


def enhance(x: np.ndarray, strength: str) -> np.ndarray:
    s = STRENGTHS[strength]
    before = measure_lufs(x)
    y = equalize(x, tone_gains(x, s["amount"]))
    y = widen(add_harmonics(y, s["harmonics"]), s["width_db"])
    # Loud enough to sit next to released songs, but never pushed further than the limiter can
    # do cleanly, and never quieter than it was unless its peaks demand it.
    wanted = max(s["lufs"], before) - measure_lufs(y)
    room = CEILING_DB + s["drive_db"] - float(db(np.percentile(block_peaks(y), 99.9)))
    return limit(y * np.float32(10 ** (min(wanted, room) / 20)))


def encode(source: Path, target: Path, fmt: str, quality: str, title="", artist="") -> None:
    """Write an MP3, or an MP4 with only sound in it.

    Compression raises peaks, most of all at low bitrates. A file that would clip when it is
    played is made again a little quieter.
    """
    volume = 0.0
    for _ in range(4):
        _encode(source, target, fmt, quality, title, artist, volume)
        over = true_peak_db(decode(target)) + .1
        if over <= 0:
            return
        volume -= over + .2


def _encode(source, target, fmt, quality, title, artist, volume) -> None:
    codec = ["-c:a", "libmp3lame", "-id3v2_version", "3"]
    if fmt == "mp4":
        # FFmpeg's bit-saving tools cause errors and peaks in music with this much deep bass.
        codec = ["-c:a", "aac", "-aac_tns", "0", "-aac_is", "0", "-aac_pns", "0", "-movflags", "+faststart"]
        if int(quality) >= 256:
            codec += ["-aac_coder", "fast"]  # more accurate when there are bits to spare
    run = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:a:0", "-map_metadata", "-1",
         "-af", f"volume={volume:.2f}dB",
         *codec, "-b:a", f"{int(quality)}k", "-metadata", f"title={title}", "-metadata", f"artist={artist}",
         "-f", fmt, str(target)], capture_output=True)
    if run.returncode:
        raise KitError("The file couldn't be made.")
