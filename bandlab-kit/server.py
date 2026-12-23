"""Local web server for the pages: the converter at /, the kit maker at /kits, and kit to song at /songs.

Kits are made one at a time, each in its own process.
"""

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

import songs

ROOT = Path(__file__).resolve().parent
JOBS = Path(os.getenv("KIT_JOBS_DIR") or ROOT / "jobs")
MAX_LINK_SECONDS = 10 * 60  # the same limit the pipeline has for files
MAX_BYTES = 300 * 1024 * 1024
TYPES = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff"}

# The converter is the app in ../backend. The kit maker still works without it.
sys.path.insert(0, str(ROOT.parent / "backend"))
try:
    import main as converter
except Exception as error:
    logging.getLogger("uvicorn.error").warning("The converter page is unavailable: %s", error)
    converter = None

waiting: "queue.Queue[str]" = queue.Queue()
jobs: dict[str, dict] = {}
running: dict[str, subprocess.Popen] = {}
lock = threading.Lock()


def save(job):
    folder = JOBS / job["id"]
    if folder.is_dir():
        (folder / "job.json").write_text(json.dumps(job), encoding="utf-8")


def load_jobs():
    JOBS.mkdir(parents=True, exist_ok=True)
    for f in JOBS.glob("*/job.json"):
        try:
            job = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if job["status"] in ("queued", "working"):
            job.update(status="error", error="The program was closed before this kit was finished.")
        jobs[job["id"]] = job


def download(job):
    """Get the audio for a kit that was started from a link."""
    folder = JOBS / job["id"]

    def progress(p):
        if job["id"] not in jobs:
            raise converter.downloader.ConversionCancelled
        job["step"] = f"Downloading from {site} ({p.percent:.0f}%)" if p.status == "downloading" else "Preparing the audio"

    site = "TikTok" if converter.downloader.is_tiktok(job["url"]) else "YouTube"
    job.update(status="working", started=time.time(), step=f"Contacting {site}")
    result = converter.downloader.convert(job["url"], "mp3", "320", folder / "download", progress, MAX_LINK_SECONDS,
                                          original=True)
    source = "source" + result.path.suffix
    shutil.move(result.path, folder / source)
    shutil.rmtree(folder / "download", ignore_errors=True)
    job["source"] = source
    job["title"] = job["title"] or Path(result.filename).stem
    save(job)


def work(job):
    folder = JOBS / job["id"]
    if not job["source"]:
        try:
            download(job)
        except converter.downloader.ConversionCancelled:
            shutil.rmtree(folder, ignore_errors=True)
            return
        except converter.downloader.ConverterError as error:
            job.update(status="error", error=error.message)
            save(job)
            return
    command = [sys.executable, "-u", "-m", "kit.pipeline", str(folder / job["source"]), str(folder),
               f"--title={job['title']}"]
    if job["bpm"]:
        command.append(f"--bpm={job['bpm']}")
    if job["first"] is not None:
        command.append(f"--first={job['first']}")
    with open(folder / "log.txt", "w", encoding="utf-8") as log:
        with lock:
            if job["id"] not in jobs:
                return
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
                                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            running[job["id"]] = process
            job.update(status="working", started=job.get("started") or time.time())
        for line in process.stdout:
            try:
                event = json.loads(line)
                job.update(step=event["step"], percent=event["percent"])
                job["error"] = event.get("error")
            except (ValueError, KeyError, TypeError):
                log.write(line)
        code = process.wait()
    running.pop(job["id"], None)
    if code == 0 and (folder / "result.json").is_file():
        job.update(status="done", finished=time.time())
        shutil.rmtree(folder / "kit", ignore_errors=True)  # the ZIP has all of it
    else:
        job.update(status="error", error=job.get("error") or "The kit couldn't be made. See log.txt in the job's folder.")
    save(job)


def worker():
    while True:
        job = jobs.get(waiting.get())
        if job:
            try:
                work(job)
            except Exception as error:
                job.update(status="error", error=f"The kit couldn't be made: {error}")
                save(job)


@asynccontextmanager
async def lifespan(_):
    load_jobs()
    songs.JOBS = JOBS
    songs.load_songs()
    threading.Thread(target=worker, daemon=True).start()
    async with AsyncExitStack() as stack:
        if converter:  # a mounted app's own start and stop steps don't run by themselves
            await stack.enter_async_context(converter.lifespan(converter.app))
        yield
        for process in list(running.values()):
            process.kill()


app = FastAPI(title="BandLab Kit Maker", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def own_page_only(request: Request, call_next):
    """Other websites open in the browser must not be able to start or delete jobs."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and origin.split("://")[-1] != request.headers.get("host"):
        return JSONResponse({"detail": "Requests from other sites aren't allowed."}, status_code=403)
    # Uploads are stored before a route sees them, so refuse oversized ones here.
    if int(request.headers.get("content-length") or 0) > songs.MAX_BYTES + (1 << 20):
        return JSONResponse({"detail": "These files are larger than 2 GB together."}, status_code=413)
    return await call_next(request)


def find(job_id) -> dict:
    if job_id not in jobs:
        raise HTTPException(404, "This kit no longer exists.")
    return jobs[job_id]


def view(job):
    out = {k: job.get(k) for k in ("id", "title", "status", "step", "percent", "error", "created", "started", "finished")}
    return out | {"title": job["title"] or job["url"].removeprefix("https://www.")}


@app.post("/api/kits", status_code=202)
def create(file: Annotated[UploadFile | None, File()] = None, url: Annotated[str, Form(max_length=2048)] = "",
           owned: Annotated[bool, Form()] = False,
           title: Annotated[str, Form(max_length=120)] = "",
           bpm: Annotated[float | None, Form(ge=50, le=220)] = None,
           first: Annotated[float | None, Form(ge=0, le=60)] = None):
    if not owned:
        raise HTTPException(422, "Confirm that you own this instrumental or have permission to use it.")
    title = re.sub(r"[\x00-\x1f]", "", title).strip()
    if url.strip():
        if file:
            raise HTTPException(422, "Use a file or a link, not both.")
        if not converter:
            raise HTTPException(503, "Links need the converter, which isn't set up here. Use a file instead.")
        try:
            url = converter.downloader.normalize_url(url)
        except converter.downloader.ConverterError as error:
            raise HTTPException(422, error.message)
        return start(uuid.uuid4().hex[:12], title, "", bpm, first, url)
    if not file:
        raise HTTPException(422, "Choose a file or paste a YouTube or TikTok link.")
    name = Path(file.filename or "")
    if name.suffix.lower() not in TYPES:
        raise HTTPException(422, "Use an MP3, WAV, FLAC, M4A, OGG or AIFF file.")
    job_id = uuid.uuid4().hex[:12]
    folder = JOBS / job_id
    folder.mkdir(parents=True)
    source = "source" + name.suffix.lower()
    size = 0
    with open(folder / source, "wb") as f:
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                break
            f.write(chunk)
    if size > MAX_BYTES or not size:
        shutil.rmtree(folder)
        raise HTTPException(413 if size else 422, "This file is larger than 300 MB." if size else "This file is empty.")
    return start(job_id, title or name.stem[:120], source, bpm, first)


def start(job_id, title, source, bpm, first, url=None):
    (JOBS / job_id).mkdir(parents=True, exist_ok=True)
    job = {"id": job_id, "title": title, "source": source, "url": url, "bpm": bpm, "first": first, "status": "queued",
           "step": "Waiting to start", "percent": 0, "error": None, "created": time.time()}
    jobs[job_id] = job
    save(job)
    waiting.put(job_id)
    return view(job)


@app.get("/api/kits")
def list_jobs():
    return [view(j) for j in sorted(jobs.values(), key=lambda j: -j["created"])]


@app.get("/api/kits/{job_id}")
def get_job(job_id: str):
    job = find(job_id)
    out = view(job)
    if job["status"] == "done":
        out["result"] = json.loads((JOBS / job_id / "result.json").read_text(encoding="utf-8"))
    return out


@app.get("/api/kits/{job_id}/zip")
def get_zip(job_id: str):
    result = get_job(job_id).get("result")
    if not result:
        raise HTTPException(409, "This kit isn't ready.")
    return FileResponse(JOBS / job_id / result["zip"], filename=result["zip"], media_type="application/zip")


@app.get("/api/kits/{job_id}/preview/{index}")
def get_preview(job_id: str, index: int):
    find(job_id)
    path = JOBS / job_id / "preview" / f"{index}.mp3"
    if not path.is_file():
        raise HTTPException(404, "This preview doesn't exist.")
    return FileResponse(path, media_type="audio/mpeg")


@app.delete("/api/kits/{job_id}", status_code=204)
def delete(job_id: str):
    find(job_id)
    with lock:
        jobs.pop(job_id)
        process = running.get(job_id)
    if process:
        process.kill()
        process.wait(10)
    for _ in range(20):  # Windows holds files for a moment after a process ends
        shutil.rmtree(JOBS / job_id, ignore_errors=True)
        if not (JOBS / job_id).exists():
            break
        time.sleep(.1)


@app.get("/kits")
def page():
    return FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-cache"})


app.include_router(songs.router)

# Last, so it only gets what no route above matched.
if converter and converter.config.FRONTEND_DIR.is_dir():
    app.mount("/", converter.app)
else:
    @app.get("/")
    def home():
        return RedirectResponse("/kits")
