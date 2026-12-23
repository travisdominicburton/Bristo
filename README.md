# YT2MP3

Paste a YouTube or TikTok link, pick MP3 or MP4, and download the converted file.
Up to 20 links can be converted together: paste them all at once, or one per line.
React + Vite frontend, FastAPI + yt-dlp + FFmpeg backend.

> **Personal use only.** Use this with content you have the right to download:
> your own uploads, Creative Commons videos, or videos you have permission for.

**Status:** working app. It runs as a single Docker container, or directly on your computer.

## Run both pages

The converter and the [BandLab kit maker](bandlab-kit/README.md) can share one address, with a tab for
each, and a third that turns a kit back into an enhanced MP3 or MP4. After setting up the kit maker and building the page (`npm run build` in `frontend`), run
`bandlab-kit\Start BandLab Kit Maker.bat` and open <http://localhost:8100>.

Docker, below, runs both pages too, without setting up the kit maker first. Both ways share the same
finished kits. A kit made in one shows up in the other after a restart, so use one at a time.

## Run it with Docker

```powershell
docker compose up -d --build
```

Then open <http://localhost:8000>. One container holds the converter, the BandLab kit maker and
FFmpeg, so there is nothing else to install. The first build downloads several GB, and the first kit
downloads 1.1 GB of models to `bandlab-kit/models`. Kits are kept in `bandlab-kit/jobs`. Stop it with `docker compose down`.

Only this computer can reach it. To use another port, set `PORT` first (`$env:PORT = "9000"`).
Settings are read from `backend/.env` if you have one.

The kit maker uses an NVIDIA graphics card. If the computer doesn't have one, delete `gpus: all` from
`docker-compose.yml`. Kits then take much longer.

To get a newer yt-dlp after YouTube changes something, run `docker compose build --no-cache` and
start it again.

If the build fails with `CERTIFICATE_VERIFY_FAILED`, your antivirus or company network is
re-signing HTTPS traffic. Windows trusts its certificate but the container doesn't. Export that
root certificate as Base-64 (`certmgr.msc`, Trusted Root Certification Authorities) to
`certs/<name>.crt` and build again. Git ignores it. Don't share an image built this way, because
it trusts that certificate too.

The rest of this page is for running it without Docker, or working on the code.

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

## Run it as one service

Build the page once, from `frontend`, with `npm install` and `npm run build`. The API then serves
it at <http://localhost:8000>, so nothing else has to run. Restart the API after the first build.

## Work on the web page

This version updates as you edit. In a second terminal, starting from the project folder:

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

Each progress event looks like this, with `speed` in bytes per second and `eta` in seconds.
`title` is `null` until the download starts:

```json
{"status": "downloading", "percent": 42.5, "speed": 3145728.0, "eta": 12, "title": "My video", "error": null}
```

`status` moves through `queued`, `downloading`, `converting` and `done`, or ends in `error`.
Close the `EventSource` on `done` or `error`, or the browser will reconnect.

Errors look like `{"error": {"code": "unavailable", "message": "This video is unavailable."}}`.

## TikTok

Video links and share links (`vm.tiktok.com`, `tiktok.com/t/`) work. Photo posts, profiles and private
videos don't. TikTok often has nothing sharper than 576 pixels wide, so 480p and 720p can give the same
file. 1080p gives the sharpest version there is, which may be H.265; some players can't open that.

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
