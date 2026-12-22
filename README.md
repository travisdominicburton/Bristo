# YT2MP3

Paste a YouTube link, pick MP3 or MP4, and download the converted file.
React + Vite frontend, FastAPI + yt-dlp + FFmpeg backend.

> **Personal use only.** Use this with content you have the right to download:
> your own uploads, Creative Commons videos, or videos you have permission for.

**Status:** Phase 2 (command line and HTTP API). Background jobs and the web UI come next.

## Prerequisites

- Python 3.11+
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
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

Interactive docs are at <http://localhost:8000/docs>.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/metadata?url=` | Title, thumbnail, duration and uploader |
| POST | `/api/convert` | Body `{url, format, quality}`. Converts and returns the file |

`format` is `mp3` (quality `128`, `192`, `320`) or `mp4` (quality `480`, `720`, `1080`).
Errors look like `{"error": {"code": "unavailable", "message": "This video is unavailable."}}`.

## Use the command line

```powershell
.\.venv\Scripts\python.exe cli.py "https://www.youtube.com/watch?v=aqz-KE-bpKQ" --format mp3 --quality 192
```

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```
