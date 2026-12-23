"""yt-dlp wrapper: URL validation, metadata lookup, and conversion.

Everything goes through the yt-dlp Python API; nothing is passed to a shell.
"""

import gc
import logging
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from mutagen import MutagenError
from mutagen.id3 import APIC, ID3, TIT2, TPE1
from yt_dlp.utils import YoutubeDLError, sanitize_filename

import config

logger = logging.getLogger(__name__)

QUALITIES = {
    "mp3": ("128", "192", "320"),
    "mp4": ("480", "720", "1080"),
}

MAX_ATTEMPTS = 5
RETRY_DELAY_SECONDS = 1
MAX_COVER_BYTES = 5 * 1024 * 1024

_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_ID_PATHS = {"shorts", "live", "embed"}
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


class ConverterError(Exception):
    """A failure with a stable code and a message that is safe to show users."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ConversionCancelled(Exception):
    """Raised from a progress callback to stop a conversion."""


@dataclass(frozen=True)
class Progress:
    status: str  # "downloading" or "converting"
    percent: float
    speed: float | None = None  # bytes per second
    eta: int | None = None  # seconds left in the current stream


@dataclass(frozen=True)
class Converted:
    path: Path
    filename: str  # suggested name for the user; never used as a path on the server


ProgressCallback = Callable[[Progress], None]


def normalize_url(url: str) -> str:
    """Return the canonical watch URL, or raise if this is not a YouTube video link.

    Rebuilding the URL from the video ID means no other user input reaches yt-dlp.
    """
    invalid = ConverterError("invalid_url", "That doesn't look like a YouTube video link.")
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        has_extras = parts.port is not None or parts.username is not None
    except ValueError:
        raise invalid from None
    if parts.scheme not in ("http", "https") or has_extras:
        raise invalid

    segments = [s for s in parts.path.split("/") if s]
    video_id = ""
    if host in _SHORT_HOSTS and len(segments) == 1:
        video_id = segments[0]
    elif host in _YOUTUBE_HOSTS:
        if segments == ["watch"]:
            video_id = parse_qs(parts.query).get("v", [""])[0]
        elif len(segments) == 2 and segments[0] in _ID_PATHS:
            video_id = segments[1]

    if not _VIDEO_ID.fullmatch(video_id):
        raise invalid
    return f"https://www.youtube.com/watch?v={video_id}"


def validate_options(fmt: str, quality: str) -> None:
    if fmt not in QUALITIES:
        raise ConverterError("invalid_format", "Format must be mp3 or mp4.")
    if quality not in QUALITIES[fmt]:
        allowed = ", ".join(QUALITIES[fmt])
        raise ConverterError("invalid_quality", f"Quality for {fmt} must be one of: {allowed}.")


def friendly_error(raw: str) -> ConverterError:
    """Translate a yt-dlp error message into something a user can act on."""
    text = raw.lower()
    rules = (
        (("private video",), "private", "This video is private."),
        (("confirm your age", "age-restricted"), "age_restricted",
         "This video is age-restricted and can't be converted."),
        (("not a bot", "http error 429"), "blocked",
         "YouTube is temporarily limiting requests from your connection. Try again later."),
        (("http error 403",), "blocked",
         "YouTube refused the request. Wait a moment and try again."),
        (("ffmpeg", "ffprobe"), "ffmpeg", "FFmpeg is missing or couldn't convert this video."),
        (("unavailable", "not available", "removed", "terminated"), "unavailable",
         "This video is unavailable."),
        (("certificate_verify_failed",), "network",
         "Couldn't make a secure connection to YouTube."),
        (("getaddrinfo", "timed out", "connection", "resolve", "unreachable"), "network",
         "Couldn't reach YouTube. Check your connection and try again."),
    )
    for needles, code, message in rules:
        if any(needle in text for needle in needles):
            return ConverterError(code, message)
    return ConverterError("failed", "Something went wrong while processing this video.")


def check_limits(info: dict) -> None:
    if info.get("is_live") or info.get("live_status") == "is_upcoming":
        raise ConverterError("live", "Live and upcoming streams can't be converted.")
    if (info.get("duration") or 0) > config.MAX_DURATION_SECONDS:
        minutes = config.MAX_DURATION_SECONDS // 60
        raise ConverterError("too_long", f"This video is longer than the {minutes}-minute limit.")


def check_size(streams: list[dict]) -> None:
    """Reject files already known to be too big; ProgressTracker catches the rest."""
    known = sum(s.get("filesize") or s.get("filesize_approx") or 0 for s in streams)
    if known > config.MAX_FILESIZE_MB * 1024 * 1024:
        raise _too_large()


def _too_large() -> ConverterError:
    return ConverterError(
        "too_large", f"This file is larger than the {config.MAX_FILESIZE_MB} MB limit."
    )


class ProgressTracker:
    """Combines yt-dlp's per-stream progress into one figure that never goes backwards.

    MP4 downloads fetch video and audio separately, and yt-dlp reports each from 0 to 100%.
    """

    def __init__(self, streams: list[dict], callback: ProgressCallback):
        sizes = [s.get("filesize") or s.get("filesize_approx") for s in streams]
        # Without every size we can't weight by bytes, so count streams equally.
        weights = sizes if sizes and all(sizes) else [1] * len(streams)
        total = sum(weights) or 1
        self._share = {s["format_id"]: w / total for s, w in zip(streams, weights)}
        self._fraction: dict[str, float] = {}
        self._bytes: dict[str, int] = {}
        self._percent = 0.0
        self._callback = callback

    def on_download(self, data: dict) -> None:
        stream = data["info_dict"].get("format_id")
        done = data.get("downloaded_bytes") or 0
        self._bytes[stream] = max(done, self._bytes.get(stream, 0))
        if sum(self._bytes.values()) > config.MAX_FILESIZE_MB * 1024 * 1024:
            raise _too_large()

        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if data["status"] == "finished":
            self._fraction[stream] = 1.0
        elif total:
            self._fraction[stream] = min(done / total, 1.0)
        percent = 100 * sum(self._share.get(s, 0) * f for s, f in self._fraction.items())
        self._percent = max(self._percent, min(percent, 100.0))
        eta = data.get("eta")
        self._callback(
            Progress(
                "downloading",
                round(self._percent, 1),
                data.get("speed"),
                None if eta is None else int(eta),
            )
        )

    def on_postprocess(self, data: dict) -> None:
        if data["status"] == "started" and data.get("postprocessor") in ("ExtractAudio", "Merger"):
            self._callback(Progress("converting", 100.0))


def _base_options() -> dict:
    return {
        "quiet": True,
        "noprogress": True,
        "noplaylist": True,
        "logger": logger,
        "socket_timeout": 20,
        "retries": 3,
        # Verify TLS against the OS trust store. certifi's bundle rejects connections on
        # machines where antivirus or a company proxy re-signs HTTPS with a local root.
        "compat_opts": {"no-certifi"},
        # At equal resolution, prefer H.264: it plays everywhere, unlike AV1 and VP9.
        # Must be the same for every instance: yt-dlp keeps sort settings in a class
        # attribute, so differing values leak between conversions in parallel threads.
        "format_sort": ["res", "vcodec:h264"],
    }


def build_options(fmt: str, quality: str, output_dir: Path) -> dict:
    options = _base_options() | {"outtmpl": {"default": str(output_dir / "output.%(ext)s")}}
    if fmt == "mp3":
        return options | {
            "format": "bestaudio/best",
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": quality}
            ],
        }
    return options | {
        # AAC audio when there is any, since few players handle Opus inside MP4.
        "format": (
            f"bestvideo[height<={quality}]+bestaudio[acodec^=mp4a]"
            f"/bestvideo[height<={quality}]+bestaudio/best[height<={quality}]"
        ),
        "merge_output_format": "mp4",
    }


def download_name(title: str | None, fmt: str) -> str:
    # 120 characters leaves room for the folder under Windows' 260-character path limit.
    name = sanitize_filename(title or "").strip()[:120].rstrip(" .")
    return f"{name or 'video'}.{fmt}"


def get_metadata(url: str) -> dict:
    url = normalize_url(url)
    try:
        with yt_dlp.YoutubeDL(_base_options()) as ydl:
            info = ydl.extract_info(url, download=False)
    except YoutubeDLError as exc:
        raise friendly_error(str(exc)) from exc
    return {
        "id": info["id"],
        "title": info.get("title"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader"),
    }


def _download(url: str, options: dict, on_progress: ProgressCallback) -> dict:
    """Run one attempt and return what yt-dlp knows about the video."""
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
        check_limits(info)
        streams = info.get("requested_formats") or [info]
        check_size(streams)
        tracker = ProgressTracker(streams, on_progress)
        ydl.add_progress_hook(tracker.on_download)
        ydl.add_postprocessor_hook(tracker.on_postprocess)
        ydl.process_ie_result(info, download=True)
        return info


def _download_with_retry(url: str, options: dict, on_progress: ProgressCallback) -> dict:
    """Retry with a fresh lookup when YouTube refuses the media link.

    Some lookups return links that answer 403 to any full download. Such a link never
    recovers, so yt-dlp's own retries don't help, but a new lookup usually gets a good one.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return _download(url, options, on_progress)
        except YoutubeDLError as exc:
            if "HTTP Error 403" not in str(exc) or attempt == MAX_ATTEMPTS:
                raise
            logger.info("Media link refused (attempt %d of %d)", attempt, MAX_ATTEMPTS)
            time.sleep(RETRY_DELAY_SECONDS)


def fetch_cover(video_id: str) -> bytes | None:
    """Get the video's thumbnail as a JPEG, or None if there isn't one to be had."""
    # The first is widescreen but missing for some videos; the second always exists.
    for name in ("maxresdefault", "hqdefault"):
        try:
            with yt_dlp.YoutubeDL(_base_options()) as ydl:
                url = f"https://i.ytimg.com/vi/{video_id}/{name}.jpg"
                with ydl.urlopen(url) as response:
                    image = response.read(MAX_COVER_BYTES + 1)
        except (YoutubeDLError, OSError) as exc:
            logger.info("No %s thumbnail: %s", name, exc)
            continue
        if image.startswith(b"\xff\xd8") and len(image) <= MAX_COVER_BYTES:
            return image
    return None


def tag_mp3(path: Path, title: str | None, artist: str | None, cover: bytes | None) -> None:
    tags = ID3()
    if title:
        tags.add(TIT2(text=title))
    if artist:
        tags.add(TPE1(text=artist))
    if cover:
        tags.add(APIC(mime="image/jpeg", type=3, desc="Cover", data=cover))  # 3 = front
    # Windows Explorer and some older players can't read version 2.4.
    tags.update_to_v23()
    tags.save(path, v2_version=3)


def _add_tags(path: Path, url: str, info: dict) -> None:
    """Tags are a bonus: without them the file still plays, so failures are only logged."""
    video_id = url[-11:]
    artist = info.get("artist") or info.get("uploader")
    try:
        tag_mp3(path, info.get("title"), artist, fetch_cover(video_id))
    except (MutagenError, OSError):
        logger.warning("Couldn't tag %s", path, exc_info=True)


def _release_files(exc: BaseException | None) -> None:
    """Close files that a failed download left open.

    Tracebacks keep yt-dlp's internals alive, including the open partial file, and Windows
    refuses to delete a file that is open. Some of those internals are reference cycles,
    which only the garbage collector can free.
    """
    while exc is not None:
        exc.__traceback__ = None
        exc = exc.__context__
    gc.collect()


def convert(
    url: str, fmt: str, quality: str, output_dir: Path, on_progress: ProgressCallback
) -> Converted:
    """Download and convert one video into output_dir (which must not exist yet)."""
    url = normalize_url(url)
    validate_options(fmt, quality)
    output_dir.mkdir(parents=True)
    try:
        info = _download_with_retry(url, build_options(fmt, quality, output_dir), on_progress)
        result = output_dir / f"output.{fmt}"
        if not result.is_file():
            raise ConverterError("failed", "The converted file was not created.")
        if fmt == "mp3":
            _add_tags(result, url, info)
        if result.stat().st_size > config.MAX_FILESIZE_MB * 1024 * 1024:
            raise _too_large()
        return Converted(result, download_name(info.get("title"), fmt))
    except BaseException as exc:
        expected = isinstance(exc, (ConverterError, ConversionCancelled, YoutubeDLError))
        if isinstance(exc, Exception) and not expected:
            logger.exception("Unexpected conversion error")
        _release_files(exc)
        shutil.rmtree(output_dir, ignore_errors=True)
        if isinstance(exc, YoutubeDLError):
            raise friendly_error(str(exc)) from exc
        raise
