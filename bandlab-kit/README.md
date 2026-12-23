# BandLab Kit Maker

Turns an instrumental into a ZIP you can open in BandLab: separate tracks, sampler pads, MIDI,
a track map and instructions. The work is done on this computer. Your music isn't uploaded.

> Use it with instrumentals you own or have permission to take apart.

## Use it

1. Double-click **Start BandLab Kit Maker.bat**. Your browser opens <http://localhost:8100/kits>.
   The converter is on the other tab.
2. Choose an instrumental or paste a YouTube or TikTok link (up to 10 minutes), tick the ownership box and press **Make the kit**.
3. Solo and mute the parts on the page to hear how clean they are, then download the ZIP.

If the tempo or bar 1 comes out wrong, make the kit again and type in the BPM, or the time in
seconds of the first downbeat.

Kits stay in `jobs/` until you delete them on the page.

## What's in the ZIP

| Item | Contents |
|---|---|
| `01_Stems` | One full-length WAV per sound, 44.1 kHz, 16-bit, stereo, all starting at bar 1 |
| `02_Sampler` | Up to 16 trimmed sounds and loops, peaking at -3 dB |
| `03_MIDI` | One file with a track per stem, with velocities, rolls and 808 slides as pitch bends |
| `Track_Map.svg` | When each part plays |
| `START_HERE.txt` | Import steps, track list, checks and known limits |

## How it works

1. **BS-Roformer SW** separates drums, bass, piano, guitar, vocals and everything else.
2. **MDX23C DrumSep** separates the drums into kick, snare, toms, hats, ride and crash.
3. Tempo and bar 1 come from the drum hits. The audio is moved to start on the bar, never stretched.
4. Hits are grouped by sound: snare, clap and rimshot, closed hats, open hats and rolls. Bass notes
   that glide go to their own track. Melodic layers follow the notes found by **Basic Pitch**.
5. Whatever a step can't place goes back to the closest part, so the stems always add up to the
   original recording exactly.
6. The ZIP is reopened and every file is checked.

Adding up exactly shows that nothing was lost. It doesn't show that every part is clean, so the page
and `START_HERE.txt` also list overlap between parts and other limits.

## Set it up on another computer

Needs Windows, Python 3.13, FFmpeg, about 7 GB of space, and ideally an NVIDIA graphics card.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The first kit also downloads the two separation models (1.1 GB).

## Command line and tests

```powershell
.\.venv\Scripts\python.exe -m kit.pipeline "song.mp3" output_folder --title "My Beat"
.\.venv\Scripts\python.exe -m pytest
```

`python -m tests.score` makes a beat with known parts and measures how well a kit recovered them.
