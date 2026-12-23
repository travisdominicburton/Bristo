# YT2MP3

Paste a YouTube link, pick MP3 or MP4, and download the converted file.
React + Vite frontend, FastAPI + yt-dlp + FFmpeg backend.

It can also [rebuild a beat you own](#rebuild-a-beat): one upload becomes separate stems, sampler
sounds and MIDI, ready for BandLab.

> **Personal use only.** Use this with content you have the right to download:
> your own uploads, Creative Commons videos, or videos you have permission for.

**Status:** Phase 5 (rate limits, automatic cleanup, MP3 tags). Docker comes next.

## Prerequisites

- Python 3.11+
- Node.js 20.19+, 22.12+ or newer
- FFmpeg on your PATH
  - Windows: `winget install --id Gyan.FFmpeg.Essentials -e`
  - macOS: `brew install ffmpeg`
  - Ubuntu: `sudo apt install ffmpeg`

## Set up the backend (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

On macOS or Linux, use `.venv/bin/python` instead.

Settings are optional. To change any, copy `.env.example` to `.env` and edit it.

## Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000 --timeout-graceful-shutdown 3
```

Run a single worker (the default): jobs are kept in memory.

## Run the web page

In a second terminal, starting from the project folder:

```powershell
cd frontend
npm install
npm run dev
```

Then open <http://localhost:5173>. If the API runs somewhere else, copy `.env.example` to
`.env` in `frontend` and change `VITE_API_URL`.

## Limits and cleanup

All of these can be changed in `backend/.env`:

- Videos up to 2 hours and files up to 1 GB.
- Per visitor, 10 conversions and 30 lookups a minute. Beyond that the API answers `429` with a
  `Retry-After` header.
- Finished files are deleted after 30 minutes, and when the backend stops. Leftovers from a crash
  are removed once they are that old. Files made with the command line are never deleted.

MP3s are tagged with the title, artist and cover art.

## Rebuild a beat

Upload an instrumental you own on the **Rebuild a beat** tab and download one ZIP:

| In the ZIP | What it is |
|---|---|
| `01_Stems` | Each instrument as a full-length WAV (44.1 kHz, 16-bit, stereo), all starting at bar 1 |
| `02_Sampler` | Up to 16 single sounds and loops for BandLab's Sampler |
| `03_MIDI` | One MIDI file with a track per instrument, timing as played |
| `Track_Map.svg` | The arrangement, bar by bar |
| `START_HERE.txt` | Tempo, key, BandLab steps, check results and known limits |

### Set it up

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-rebuild.txt
```

This includes PyTorch, so it is a large download. The first rebuild also downloads the Demucs
model. For an NVIDIA card, first install the CUDA build of PyTorch with the command from
<https://pytorch.org/get-started/locally/>. Without one it runs on the processor, just slower.

If Demucs isn't installed, a basic filter-based split is used and the result says so. It is only
good enough for trying the app.

Several beats at once, from the command line:

```powershell
.\.venv\Scripts\python.exe rebuild_cli.py "Beat 1.mp3" "Beat 2.mp3" --out rebuilt
```

### How it works

1. `timing.py` finds the tempo and bar 1. Tempos are read as 90 to 180 BPM, so a 72 BPM beat comes
   out as 144. Type the tempo in to override it.
2. `separate.py` runs Demucs (`htdemucs_6s`): drums, bass, guitar, piano, vocals, other.
3. `drums.py` finds every hit and learns one sound per drum to split the drum track into up to
   eight instruments.
4. `tonal.py` moves 808 slides to their own track, and splits "other" into held, plucked and noisy
   sounds.
5. `notes.py` writes the notes: a pitch tracker for bass, and Spotify's Basic Pitch for the rest.
6. `check.py` reopens the ZIP and compares it with the original. A file that fails isn't delivered.

The stems always add up to the original. How clean each one is depends on the beat. Sounds that
overlap can't be fully separated, two similar synths share a stem, and an effect such as reverb
stays in the audio.

### Third-party model

`services/rebuild/basic_pitch/nmp.onnx` is from [Basic Pitch](https://github.com/spotify/basic-pitch)
0.4.0, Copyright 2022 Spotify AB, Apache License 2.0. Its `LICENSE` and `NOTICE` are next to it.

## API reference

Interactive docs are at <http://localhost:8000/docs>.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/metadata?url=` | Title, thumbnail, duration and uploader |
| POST | `/api/jobs` | Body `{url, format, quality}`. Starts a job and returns `{job_id}` |
| GET | `/api/jobs/{job_id}/progress` | Live progress as Server-Sent Events |
| GET | `/api/jobs/{job_id}/file` | Download the finished file |
| DELETE | `/api/jobs/{job_id}` | Cancel the job if it is running, and delete its files |

| POST | `/api/rebuilds?name=&owned=true&bpm=` | Body is the audio file. Starts a rebuild (`bpm` is optional) |
| GET | `/api/rebuilds/{job_id}` | Tempo, key, stems and checks of a finished rebuild |

Rebuilds have the same `/progress`, `/file` and `DELETE` routes as jobs.

`format` is `mp3` (quality `128`, `192`, `320`) or `mp4` (quality `480`, `720`, `1080`).

Each progress event looks like this, with `speed` in bytes per second and `eta` in seconds:

```json
{"status": "downloading", "percent": 42.5, "speed": 3145728.0, "eta": 12, "error": null}
```

`status` moves through `queued`, `downloading`, `converting` and `done`, or ends in `error`.
A rebuild goes through `reading`, `separating`, `drums`, `instruments`, `notes`, `packing` and
`checking` instead.
Close the `EventSource` on `done` or `error`, or the browser will reconnect.

Errors look like `{"error": {"code": "unavailable", "message": "This video is unavailable."}}`.

## If YouTube refuses requests

After many requests in a short time, YouTube may ask for proof that you're not a bot. The app
reports this as a `blocked` error. Wait a while before trying again.

## Use the command line

```powershell
.\.venv\Scripts\python.exe cli.py "https://www.youtube.com/watch?v=aqz-KE-bpKQ" --format mp3 --quality 192
```

## Run the tests

From `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

From `frontend`:

```powershell
npm test
```
