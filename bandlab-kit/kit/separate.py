"""Neural separation: six instrument stems, then six drum stems."""

import logging
import re
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from .audio import SR, KitError, shift

MODELS = Path(__file__).resolve().parent.parent / "models"
STEMS = "BS-Roformer-SW.ckpt"
DRUMS = "MDX23C-DrumSep-aufr33-jarredou.ckpt"


def run_model(model: str, audio: np.ndarray, wanted: list[str]) -> dict[str, np.ndarray]:
    # Check downloads against Windows' certificates, so antivirus web scanning doesn't break them.
    import truststore

    truststore.inject_into_ssl()
    from audio_separator.separator import Separator

    MODELS.mkdir(exist_ok=True)
    # Models may rescale audio that peaks near 1, so give them headroom and undo it after.
    gain = 0.5 / max(float(np.abs(audio).max()), 1e-6)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "input.wav"
        sf.write(source, audio * gain, SR, subtype="FLOAT")
        separator = Separator(log_level=logging.WARNING, model_file_dir=str(MODELS), output_dir=folder,
                              output_format="WAV", normalization_threshold=1.0, amplification_threshold=0.0,
                              use_soundfile=True)
        separator.load_model(model)
        out = {}
        for file in separator.separate(str(source)):
            label = re.findall(r"\(([^)]+)\)", Path(file).name)
            name = label[0].lower() if label else ""
            if name in wanted:
                data, rate = sf.read(Path(folder) / Path(file).name, dtype="float32", always_2d=True)
                if rate != SR:
                    raise KitError("The separation model returned an unexpected sample rate.")
                out[name] = shift(data, 0, len(audio)) / gain
    missing = set(wanted) - set(out)
    if missing:
        raise KitError(f"The separation model didn't return: {', '.join(sorted(missing))}.")
    return out


def separate_stems(audio):
    return run_model(STEMS, audio, ["drums", "bass", "other", "vocals", "guitar", "piano"])


def separate_drums(audio):
    return run_model(DRUMS, audio, ["kick", "snare", "toms", "hh", "ride", "crash"])
