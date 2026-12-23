"""Split bass into held notes and slides, and "everything else" into groups of similar sounds."""

import numpy as np
from scipy.ndimage import grey_opening

from services.rebuild.audio import EPS, RATE, frequencies, gate, magnitude, split_by_masks
from services.rebuild.notes import Note, bass_notes

SIZE, HOP = 4096, 1024
HELD_FRAMES = 23  # half a second
VOICES = 24
SMALLEST_GROUP = 0.06  # share of the energy; smaller groups join the biggest one


def split_bass(audio: np.ndarray) -> dict[str, tuple[np.ndarray, list[Note]]]:
    """808 notes that slide get their own track, along with the note they slide from."""
    notes = bass_notes(audio)
    phrases: list[list[Note]] = []
    for note in notes:
        if note.slide and phrases:
            phrases[-1].append(note)
        else:
            phrases.append([note])
    sliding = [phrase for phrase in phrases if len(phrase) > 1]
    if not sliding:
        return {"808_Bass": (audio, notes)}
    starts = [phrase[0].start for phrase in phrases]
    spans = []
    for phrase in sliding:
        later = [s for s in starts if s > phrase[0].start]
        end = min([phrase[-1].end + 0.3, *later])
        spans.append((int((phrase[0].start - 0.015) * RATE), int((end - 0.015) * RATE)))
    gain = gate(audio.shape[1], spans, 220)
    slides = audio * gain
    held = [note for phrase in phrases if len(phrase) == 1 for note in phrase]
    moving = [note for phrase in sliding for note in phrase]
    return {"808_Bass": (audio - slides, held), "808_Slides": (slides, moving)}


def split_other(audio: np.ndarray) -> dict[str, np.ndarray]:
    """Pads are what holds steady. The rest is grouped into repeating sounds of a kind."""
    spectrum = magnitude(audio, SIZE, HOP)
    if spectrum.max() < 1e-3:
        return {"Synth": audio}
    # A sound that is gone within half a second can't survive this, but a held one does.
    held = grey_opening(spectrum, size=(1, HELD_FRAMES))
    struck = spectrum - held
    models = {"Pads_Strings": held}

    sounds, plays = _factorise(np.sqrt(struck + EPS))
    hz = frequencies(SIZE)
    groups: dict[str, list[int]] = {}
    for i in range(sounds.shape[1]):
        groups.setdefault(_describe(sounds[:, i] ** 2, hz), []).append(i)
    for name, ids in groups.items():
        models[name] = (sounds[:, ids] @ plays[ids]) ** 2

    share = {name: float((model * spectrum).sum()) for name, model in models.items()}
    total = sum(share.values()) + EPS
    main = max(share, key=share.get)
    for name in list(models):
        if name != main and share[name] / total < SMALLEST_GROUP:
            models[main] = models[main] + models.pop(name)
    names = [name for name in models if name != main] + [main]
    whole = sum(model**2 for model in models.values()) + EPS
    parts = split_by_masks(audio, [models[name] ** 2 / whole for name in names], SIZE, HOP)
    return dict(zip(names, parts))


def _factorise(target: np.ndarray, rounds: int = 60) -> tuple[np.ndarray, np.ndarray]:
    random = np.random.default_rng(7)
    scale = np.sqrt(target.mean() / VOICES)
    sounds = (random.random((target.shape[0], VOICES), dtype=np.float32) + 0.1) * scale
    plays = (random.random((VOICES, target.shape[1]), dtype=np.float32) + 0.1) * scale
    target = target.astype(np.float32)
    for _ in range(rounds):
        plays *= (sounds.T @ target) / (sounds.T @ sounds @ plays + 1e-9)
        sounds *= (target @ plays.T) / (sounds @ (plays @ plays.T) + 1e-9)
    size = np.linalg.norm(sounds, axis=0) + EPS
    return sounds / size, plays * size[:, None]


def _describe(sound: np.ndarray, hz: np.ndarray) -> str:
    audible = (hz > 60) & (hz < 16000)
    power = sound[audible] ** 2 + 1e-12
    noisiness = np.exp(np.log(power).mean()) / power.mean()
    centre = (power * hz[audible]).sum() / power.sum()
    if noisiness > 0.12:
        return "FX_Texture"
    return "Bells_Plucks" if centre > 500 else "Synth"
