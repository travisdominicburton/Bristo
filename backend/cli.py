"""Phase 1 proof of concept: URL and format in, file out."""

import argparse
import sys
import uuid

import config
from services.downloader import (
    QUALITIES,
    ConverterError,
    Progress,
    convert,
    get_metadata,
    validate_options,
)

DEFAULT_QUALITY = {"mp3": "192", "mp4": "720"}


def show_progress(progress: Progress) -> None:
    speed = f"{progress.speed / 1024 / 1024:5.1f} MB/s" if progress.speed else ""
    eta = f"ETA {progress.eta}s" if progress.eta is not None else ""
    line = f"{progress.status.capitalize():<12}{progress.percent:5.1f}%  {speed}  {eta}"
    print(f"\r{line:<60}", end="", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert a YouTube or TikTok video to MP3 or MP4.")
    parser.add_argument("url")
    parser.add_argument("--format", choices=QUALITIES, default="mp3")
    parser.add_argument("--quality", help="mp3: 128/192/320 kbps, mp4: 480/720/1080 height")
    args = parser.parse_args()
    # Titles can contain characters a Windows console code page can't encode.
    sys.stdout.reconfigure(errors="replace")

    quality = args.quality or DEFAULT_QUALITY[args.format]
    try:
        validate_options(args.format, quality)
        meta = get_metadata(args.url)
        print(f"{meta['title']} by {meta['uploader']} ({meta['duration']}s)")
        # The prefix keeps the API's automatic cleanup away from these files.
        output_dir = config.DOWNLOAD_DIR / f"cli-{uuid.uuid4().hex}"
        result = convert(args.url, args.format, quality, output_dir, show_progress)
    except ConverterError as exc:
        print(f"\nError [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1
    print(f"\nDone: {result.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
