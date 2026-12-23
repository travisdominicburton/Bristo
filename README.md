# YT2MP3

Paste a YouTube link, pick MP3 or MP4, and download the converted file.
React + Vite frontend, FastAPI + yt-dlp + FFmpeg backend.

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

## API reference

Interactive docs are at <http://localhost:8000/docs>.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/metadata?url=` | Title, thumbnail, duration and uploader |
| POST | `/api/jobs` | Body `{url, format, quality}`. Starts a job and returns `{job_id}` |
| GET | `/api/jobs/{job_id}/progress` | Live progress as Server-Sent Events |
| GET | `/api/jobs/{job_id}/file` | Download the finished file |
| DELETE | `/api/jobs/{job_id}` | Cancel the job if it is running, and delete its files |

`format` is `mp3` (quality `128`, `192`, `320`) or `mp4` (quality `480`, `720`, `1080`).

Each progress event looks like this, with `speed` in bytes per second and `eta` in seconds:

```json
{"status": "downloading", "percent": 42.5, "speed": 3145728.0, "eta": 12, "error": null}
```

`status` moves through `queued`, `downloading`, `converting` and `done`, or ends in `error`.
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
