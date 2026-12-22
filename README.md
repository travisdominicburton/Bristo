# YT2MP3

Paste a YouTube link, pick MP3 or MP4, and download the converted file.
React + Vite frontend, FastAPI + yt-dlp + FFmpeg backend.

> **Personal use only.** Use this with content you have the right to download:
> your own uploads, Creative Commons videos, or videos you have permission for.

**Status:** Phase 1 (command-line proof of concept). The API and web UI come next.

## Prerequisites

- Python 3.11+
- FFmpeg on your PATH
  - Windows: `winget install --id Gyan.FFmpeg.Essentials -e`
  - macOS: `brew install ffmpeg`
  - Ubuntu: `sudo apt install ffmpeg`

## Try the CLI (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe cli.py "https://www.youtube.com/watch?v=aqz-KE-bpKQ" --format mp3 --quality 192
```

On macOS or Linux, use `.venv/bin/python` instead.

## Run the tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```
