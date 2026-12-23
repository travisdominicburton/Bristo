# BandLab Kit Maker

Turns an instrumental into a ZIP you can open in BandLab: separate tracks, sampler pads, MIDI,
a track map and instructions. The work is done on this computer. Your music isn't uploaded.

> Use it with instrumentals you own or have permission to take apart.

## Use it

1. Double-click **Start BandLab Kit Maker.bat**. Your browser opens <http://localhost:8100/kits>.
   The converter is on the other tab. To start it from your desktop instead, double-click
   **Add Desktop Icon.bat** once. Run it again if you move the folder.
2. Choose an instrumental or paste YouTube or TikTok links, one per line (up to 20, each up to 10 minutes), tick the ownership box and press **Make the kit**.
3. Solo and mute the parts on the page to hear how clean they are, then download the ZIP.

If the tempo or bar 1 comes out wrong, make the kit again and type in the BPM, or the time in
seconds of the first downbeat.

Kits stay in `jobs/` until you delete them on the page.

## Kit to song

The **Kit to song** tab does the reverse: choose a kit's folder or ZIP and it mixes `01_Stems` back
into one song. Kits made here also have a **Make a song file** button. You get three versions to
compare: the original mix, enhanced, and enhanced more strongly. Each downloads as MP3 or MP4 (sound
only) at 128, 192 or 320 kbps, with the title and artist filled in.

The enhancer evens out the tone, adds overtones so an 808 is heard on small speakers, widens narrow
stereo, and makes the song louder without clipping. It can't bring back detail that was lost when
the source was compressed. Songs stay in `jobs/songs`, about 50 MB per minute, until you delete them.

## What's in the ZIP

| Item | Contents |
|---|---|
| `01_Stems` | One full-length WAV per sound, 44.1 kHz, 16-bit, stereo, all starting at bar 1 |
| `02_Sampler` | Up to 16 trimmed sounds and loops, peaking at -3 dB |
| `03_MIDI` | One file with a track per stem, with velocities, rolls and 808 slides as pitch bends |
| `04_Melody_Layers` | Optional. The melody split into layers such as lead and pad, with MIDI. Rougher than the stem |
| `Track_Map.svg` | When each part plays |
| `START_HERE.txt` | Import steps, track list, checks and known limits |

## How it works

1. **BS-Roformer SW** separates drums, bass, piano, guitar, vocals and everything else.
2. **MDX23C DrumSep** separates the drums into kick, snare, toms, hats, ride and crash.
3. Tempo and bar 1 come from the drum hits. The audio is moved to start on the bar, never stretched.
4. Hits are grouped by sound: snare, clap and rimshot, closed hats, open hats and rolls. Bass notes
   that glide go to their own track. The melody stays whole, because cutting it into layers damages
   the sound. The layers follow the notes found by **Basic Pitch** and go in their own folder.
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
