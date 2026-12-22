"""Settings, read from environment variables with safe defaults."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR") or BASE_DIR / "downloads")
MAX_DURATION_SECONDS = int(os.getenv("MAX_DURATION_SECONDS") or 2 * 60 * 60)
MAX_FILESIZE_MB = int(os.getenv("MAX_FILESIZE_MB") or 1024)
