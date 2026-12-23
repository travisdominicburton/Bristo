"""Split the mix into broad parts: drums, bass, piano, guitar, vocals and everything else.

Demucs does this well and is what the app should run on. Without it, a simple filter-based
split keeps the app working, but instruments bleed into each other a lot more.
"""

import importlib.util
from collections.abc import Callable
from functools import lru_cache

import numpy as np
from scipy.ndimage import median_filter

from services.downloader import ConversionCancelled, ConverterError
from services.rebuild.audio import EPS, RATE, frequencies, magnitude, split_by_masks

MODEL = "htdemucs_6s"


def engine() -> str:
    installed = all(importlib.util.find_spec(name) for name in ("demucs", "torch"))
    return "demucs" if installed else "basic"


def separate(mix: np.ndarray, report: Callable[[float], None]) -> tuple[dict[str, np.ndarray], str]:
    """Return the parts, which add up to the mix, and the engine used. Reports 0 to 1."""
    name = engine()
    parts = _demucs(mix, report) if name == "demucs" else _basic(mix, report)
    # Models lose a little. Keep it with the part that is already "everything else".
    parts["other"] = mix - sum(part for key, part in parts.items() if key != "other")
    return parts, name


@lru_cache(maxsize=1)
def _load_model():
    from demucs.pretrained import get_model

    try:
        return get_model(MODEL)
    except Exception as exc:
        raise ConverterError(
            "model",
            "Couldn't load the separation model. The first run downloads it, so check your "
            "internet connection and try again.",
        ) from exc


def _demucs(mix: np.ndarray, report: Callable[[float], None]) -> dict[str, np.ndarray]:
    import torch
    from demucs.apply import apply_model

    report(0.0)
    model = _load_model()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cpu" and torch.backends.mps.is_available():
        device = "mps"

    def progress(info: dict) -> None:
        # Also how a cancelled job gets out of a long separation.
        report(min(1.0, info.get("segment_offset", 0) / mix.shape[1]))

    reference = mix.mean(axis=0)
    centre, spread = float(reference.mean()), float(reference.std()) + EPS
    signal = torch.from_numpy((mix - centre) / spread)[None]
    try:
        with torch.inference_mode():
            # shifts=1 moves the input by a random amount, so runs would differ. 0 is repeatable.
            out = apply_model(model, signal, shifts=0, overlap=0.25, device=device,
                              callback=progress)[0]
    except (ConversionCancelled, ConverterError):
        raise
    except RuntimeError as exc:
        raise ConverterError("separation", f"The separation model failed on {device}: {exc}") from exc
    finally:
        if device == "cuda":
            torch.cuda.empty_cache()
    out = out.cpu().numpy() * spread
    return {name: out[i].astype(np.float32) for i, name in enumerate(model.sources)}


def _basic(mix: np.ndarray, report: Callable[[float], None]) -> dict[str, np.ndarray]:
    """Drums are short and wide in pitch, notes are long and narrow, and bass is low."""
    size, hop = 2048, 512
    spectrum = magnitude(mix, size, hop)
    report(0.2)
    steady = median_filter(spectrum, size=(1, 31))
    report(0.5)
    sudden = median_filter(spectrum, size=(31, 1))
    report(0.8)
    drums = sudden**2 / (steady**2 + sudden**2 + EPS)
    hz = frequencies(size)[:, None]
    # Filters can't see across the few low bins, so there a hit is whatever stands out in time.
    low = hz[:, 0] < 200
    burst = np.maximum(spectrum[low] - 1.5 * steady[low], 0) ** 2
    drums[low] = burst / (burst + steady[low] ** 2 + EPS)
    drums[hz[:, 0] > 9000] = np.maximum(drums[hz[:, 0] > 9000], 0.9)
    bass = (1 - drums) / (1 + (hz / 220) ** 8)
    parts = split_by_masks(mix, [drums, bass, 1 - drums - bass], size, hop)
    report(1.0)
    return dict(zip(("drums", "bass", "other"), parts))


def describe(name: str) -> str:
    return f"Demucs ({MODEL})" if name == "demucs" else "Basic filters (Demucs isn't installed)"


assert RATE == 44100  # what Demucs was trained on
