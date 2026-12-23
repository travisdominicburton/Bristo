"""Fast checks on a made-up beat with known answers. No separation models needed."""

import sys
from pathlib import Path

import mido
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kit import midi, sampler, split  # noqa: E402
from kit.audio import SR, Track, loudness, share_residual  # noqa: E402
from kit.grid import find_key, fit_grid  # noqa: E402
from kit.notes import bass_line, find_hits, slides  # noqa: E402
from kit.pipeline import align, to_pcm  # noqa: E402
from tests.beat import make  # noqa: E402


@pytest.fixture(scope="module")
def beat():
    return make()


def matched(found, truth, within=.03):
    found, truth = np.asarray(found), np.asarray(truth)
    return np.mean([np.abs(found - t).min() < within for t in truth]), np.mean([np.abs(truth - f).min() < within for f in found])


@pytest.mark.parametrize("bpm,lead", [(140, .37), (81, .1), (157, .81), (92.5, 0.02)])
def test_tempo_and_downbeat(bpm, lead):
    parts, _, _ = make(bpm, 24, lead)
    hats = parts["Closed_Hat"] + parts["Hat_Rolls"] + parts["Open_Hat"]
    drums = {k: (a, find_hits(a)[0]) for k, a in (("kick", parts["Kick"]), ("snare", parts["Snare"]), ("hh", hats))}
    tonal = parts["808"] + parts["Pad"] + parts["Bells"]
    grid = fit_grid(drums, tonal, len(tonal) / SR)
    ratio = grid.bpm / bpm
    assert min(abs(ratio - r) for r in (.5, 1, 2)) < 1e-6
    off = (grid.first - lead) % grid.bar
    assert min(off, grid.bar - off) < .012


def test_hits(beat):
    parts, notes, lead = beat
    for name in ("Kick", "Snare", "Closed_Hat"):
        found = find_hits(parts[name])[0] - lead
        hit, right = matched(found, [t for t, _ in notes[name]], .01)
        assert hit > .98 and right > .98, name


def test_808_notes_and_slides(beat):
    parts, notes, lead = beat
    line = bass_line(parts["808"])
    truth = notes["808"]
    good = sum(any(abs(n.start - lead - t) < .04 and n.pitch == p for n in line) for t, p in truth)
    assert good / len(truth) > .9
    assert len(line) < len(truth) * 1.15
    # One slide every fourth bar that has drums.
    assert 4 <= sum(slides(n) for n in line) <= 6


def test_hats_split_and_add_up(beat):
    parts, notes, lead = beat
    x = parts["Closed_Hat"] + parts["Hat_Rolls"] + parts["Open_Hat"]
    tracks = {t.name: t for t in split.split_hats(x, 60 / 140 / 4)}
    assert set(tracks) == {"Closed_Hat", "Hat_Rolls", "Open_Hat"}
    assert np.abs(sum(t.audio for t in tracks.values()) - x).max() < 1e-5
    hit, right = matched([n.start - lead for n in tracks["Open_Hat"].notes], [t for t, _ in notes["Open_Hat"]])
    assert hit > .95 and right > .95


def test_one_snare_is_not_split(beat):
    parts, _, _ = beat
    assert len(split.split_snare(parts["Snare"], 60 / 140 / 4)) == 1


def test_melody_layers_add_up(beat):
    parts, _, _ = beat
    x = parts["Bells"] + parts["Pad"]
    tracks = split.split_melody(x, 60 / 140)
    assert len(tracks) >= 2
    assert np.abs(sum(t.audio for t in tracks) - x).max() < 1e-4


def test_faint_parts_join_their_closest_relative(beat):
    parts, _, _ = beat
    hiss = np.random.default_rng(2).normal(0, .006, parts["Kick"].shape).astype(np.float32)
    kick = split.single_drum("Kick", parts["Kick"], 36, "")
    hat = split.single_drum("Closed_Hat", parts["Closed_Hat"], 42, "")
    leak = split.single_drum("Crash", hiss, 49, "")
    leak.notes = hat.notes[:4]
    before = kick.audio.copy()
    kept = split.fold_quiet([kick, hat, leak], loudness(parts["Kick"]))
    assert [t.name for t in kept] == ["Kick", "Closed_Hat"]
    assert np.array_equal(kick.audio, before)
    assert np.allclose(hat.audio, parts["Closed_Hat"] + hiss)


def test_stems_sum_exactly_and_never_clip(beat):
    parts, _, _ = beat
    # Two parts louder than the mix they cancel into.
    loud = np.random.default_rng(1).uniform(-1, 1, parts["Kick"].shape).astype(np.float32)
    tracks = [Track("A", "drums", parts["Kick"] + loud), Track("B", "bass", parts["808"] - loud), Track("C", "melodic", parts["Pad"])]
    pcm, reference, gain = to_pcm(tracks, sum(t.audio for t in tracks))
    assert gain < 1
    assert np.array_equal(sum(p.astype(np.int32) for p in pcm), reference)


def test_residual_is_shared(beat):
    parts, _, _ = beat
    mix = parts["Kick"] + parts["808"] + parts["Pad"]
    out = share_residual(mix, {"a": parts["Kick"] * .8, "b": parts["808"]})
    assert np.abs(sum(out.values()) - mix).max() < 1e-5


def test_pickup_is_kept():
    x = np.zeros((SR * 20, 2), np.float32)
    x[int(.1 * SR):] = .1

    class Grid:
        first, bar = .5, 2.0
    assert align(x, Grid)[0] == round(-1.5 * SR)
    x[:int(.5 * SR)] = 0
    assert align(x, Grid)[0] == round(.5 * SR)


def test_midi(tmp_path, beat):
    parts, _, _ = beat
    bass = Track("808_Bass", "bass", parts["808"], bass_line(parts["808"]), program=38)
    kick = split.single_drum("Kick", parts["Kick"], 36, "")
    midi.write_midi(tmp_path / "a.mid", "Tést", [kick, bass], 140, [(1, "Intro")])
    song = mido.MidiFile(tmp_path / "a.mid")
    assert len(song.tracks) == 3
    assert any(m.type == "pitchwheel" and m.pitch > 4000 for m in song.tracks[2])
    ons = sum(m.type == "note_on" for m in song.tracks[1])
    assert ons == sum(m.type == "note_off" for m in song.tracks[1]) == len(kick.notes)


def test_samples(beat):
    parts, _, _ = beat
    mix = sum(parts.values())
    tracks = [split.single_drum("Kick", parts["Kick"], 36, ""), split.single_drum("Snare", parts["Snare"], 38, ""),
              *split.split_bass(parts["808"])]
    samples = sampler.make_samples(tracks, mix, 240 / 140, 24)
    assert 3 <= len(samples) <= 16
    for _, y in samples:
        assert abs(np.abs(y).max() - 10 ** (-3 / 20)) < .02
        assert np.abs(y[[0, -1]]).max() == 0


def test_key(beat):
    parts, _, _ = beat
    key, _ = find_key(parts["Pad"] + parts["Bells"] + parts["808"])
    assert key in ("A minor", "C major", "F major")
