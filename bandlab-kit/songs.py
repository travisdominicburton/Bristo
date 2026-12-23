"""Turns a kit back into one song: upload its folder or ZIP, or use a kit made here.

Songs are mixed one at a time. Each is kept as three masters, so any file type and bitrate can
be made from them straight away.
"""

import json
import logging
import re
import shutil
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import soundfile as sf
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from kit import master
from kit.audio import SR, KitError

router = APIRouter()
JOBS = Path("jobs")  # set by the server; songs go in a folder inside it, beside the kits
MAX_FILES = 40
MAX_BYTES = 2 * 1024 ** 3
TYPES = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".aif", ".aiff"}
VERSIONS = ("original", *master.STRENGTHS)
Version = Literal["original", "light", "strong"]
QUALITIES = Literal["128", "192", "320"]

songs: dict[str, dict] = {}
one_at_a_time = threading.Lock()
encoding = threading.Lock()


def folder_of(song_id: str) -> Path:
    return JOBS / "songs" / song_id


def load_songs() -> None:
    songs.clear()
    for f in (JOBS / "songs").glob("*/song.json"):
        try:
            song = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        songs[song["id"]] = song
    # Folders without song.json were never finished.
    for f in (JOBS / "songs").glob("*"):
        if re.fullmatch(r"[0-9a-f]{12}", f.name) and f.name not in songs and time.time() - f.stat().st_mtime > 3600:
            shutil.rmtree(f, ignore_errors=True)


def copy_limited(source, target: Path, left: int) -> int:
    """Copy a file, and return how many bytes may still follow."""
    with open(target, "wb") as f:
        while chunk := source.read(1 << 20):
            left -= len(chunk)
            if left < 0:
                raise HTTPException(413, "These files are larger than 2 GB together.")
            f.write(chunk)
    return left


def unpack_stems(archive, folder: Path) -> int:
    """Take only the stems out of a kit's ZIP. Names inside it are never used as paths."""
    try:
        with zipfile.ZipFile(archive) as z:
            names = sorted(n for n in z.namelist() if PurePosixPath(n).parent.name == "01_Stems"
                           and PurePosixPath(n).suffix.lower() in TYPES and "__MACOSX" not in n)
            if len(names) > MAX_FILES:
                raise HTTPException(422, f"Use up to {MAX_FILES} tracks.")
            left = MAX_BYTES
            for i, name in enumerate(names):
                with z.open(name) as f:
                    left = copy_limited(f, folder / f"{i:02d}{PurePosixPath(name).suffix.lower()}", left)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error):
        raise HTTPException(422, "This ZIP couldn't be opened.")
    if not names:
        raise HTTPException(422, "This ZIP has no 01_Stems folder with audio in it.")
    return len(names)


def save_uploads(files: list[UploadFile], folder: Path) -> int:
    if len(files) > MAX_FILES:
        raise HTTPException(422, f"Use up to {MAX_FILES} tracks.")
    left = MAX_BYTES
    for i, file in enumerate(files):
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in TYPES:
            raise HTTPException(422, "Tracks must be WAV, FLAC, MP3, M4A, OGG or AIFF files.")
        left = copy_limited(file.file, folder / f"{i:02d}{suffix}", left)
    return len(files)


def make(song: dict) -> None:
    """Mix and enhance. Runs in its own thread."""
    folder = folder_of(song["id"])
    try:
        with one_at_a_time:
            if song["id"] not in songs:
                return
            song.update(status="working", step="Mixing the tracks", percent=5)
            mix = master.mix_stems(sorted((folder / "stems").iterdir()))
            for i, version in enumerate(VERSIONS):
                if song["id"] not in songs:
                    return
                song.update(step="Enhancing the sound", percent=25 + 25 * i)
                audio = master.trim(mix) if version == "original" else master.enhance(mix, version)
                sf.write(folder / f"{version}.flac", audio, SR, subtype="PCM_24")
                # Previews are equally loud, so the louder one doesn't just seem better.
                level = master.measure_lufs(audio)
                quiet = audio * 10 ** (min(master.PREVIEW_LUFS - level, 0) / 20)
                sf.write(folder / "preview.wav", quiet, SR, subtype="PCM_24")
                master.encode(folder / "preview.wav", folder / f"{version}_preview.mp3", "mp3", "320")
            song.update(status="done", step="Done", percent=100, seconds=round(len(mix) / SR, 1))
            (folder / "preview.wav").unlink()
            (folder / "song.json").write_text(json.dumps(song), encoding="utf-8")
    except KitError as error:
        song.update(status="error", error=str(error))
    except Exception:
        if song["id"] in songs:
            logging.getLogger("uvicorn.error").exception("Song %s failed", song["id"])
        song.update(status="error", error="Something went wrong while making this song.")
    finally:
        shutil.rmtree(folder / "stems", ignore_errors=True)
        if song["id"] not in songs or song["status"] == "error":
            shutil.rmtree(folder, ignore_errors=True)


def find(song_id: str) -> dict:
    if song_id not in songs:
        raise HTTPException(404, "This song no longer exists.")
    return songs[song_id]


def finished(song_id: str) -> dict:
    song = find(song_id)
    if song["status"] != "done":
        raise HTTPException(409, "This song isn't ready.")
    return song


@router.post("/api/songs", status_code=202)
def create(files: Annotated[list[UploadFile] | None, File()] = None, archive: Annotated[UploadFile | None, File()] = None,
           kit: Annotated[str, Form(pattern=r"^([0-9a-f]{12})?$")] = "",
           title: Annotated[str, Form(max_length=120)] = "", artist: Annotated[str, Form(max_length=120)] = ""):
    if sum(map(bool, (files, archive, kit))) != 1:
        raise HTTPException(422, "Choose a kit folder or ZIP.")
    clean = [re.sub(r"[\x00-\x1f\x7f]", "", text).strip() for text in (title, artist)]
    song_id = uuid.uuid4().hex[:12]
    folder = folder_of(song_id)
    (folder / "stems").mkdir(parents=True)
    try:
        if files:
            count = save_uploads(files, folder / "stems")
        else:
            source = archive.file if archive else next((JOBS / kit).glob("*_BandLab_Kit.zip"), None)
            if source is None:
                raise HTTPException(404, "This kit no longer exists.")
            count = unpack_stems(source, folder / "stems")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    song = {"id": song_id, "title": clean[0] or "Untitled", "artist": clean[1], "tracks": count, "status": "queued",
            "step": "Waiting to start", "percent": 0, "error": None, "created": time.time()}
    songs[song_id] = song
    threading.Thread(target=make, args=(song,), daemon=True).start()
    return song


@router.get("/api/songs")
def list_songs():
    return sorted(songs.values(), key=lambda s: -s["created"])


@router.get("/api/songs/{song_id}")
def get_song(song_id: str):
    return find(song_id)


@router.get("/api/songs/{song_id}/preview/{version}")
def get_preview(song_id: str, version: Version):
    finished(song_id)
    return FileResponse(folder_of(song_id) / f"{version}_preview.mp3", media_type="audio/mpeg")


@router.get("/api/songs/{song_id}/file")
def get_file(song_id: str, version: Version = "light", format: Literal["mp3", "mp4"] = "mp3", quality: QUALITIES = "320"):
    song = finished(song_id)
    path = folder_of(song_id) / f"{version}_{quality}.{format}"
    with encoding:
        if not path.is_file():
            part = path.with_suffix(".part")
            try:
                master.encode(path.with_name(f"{version}.flac"), part, format, quality, song["title"], song["artist"])
                part.replace(path)
            except KitError as error:
                raise HTTPException(500, str(error))
    name = re.sub(r'[<>:"/\\|?*]', "", song["title"]).strip(" .") or "song"
    return FileResponse(path, filename=f"{name}.{format}", media_type="audio/mpeg" if format == "mp3" else "audio/mp4")


@router.delete("/api/songs/{song_id}", status_code=204)
def delete(song_id: str):
    song = find(song_id)
    del songs[song_id]
    if song["status"] in ("done", "error"):  # otherwise its thread notices and tidies up
        shutil.rmtree(folder_of(song_id), ignore_errors=True)


@router.get("/songs")
def page():
    return FileResponse(Path(__file__).parent / "web" / "songs.html", headers={"Cache-Control": "no-cache"})
