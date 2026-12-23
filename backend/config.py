"""Settings, read from environment variables (or backend/.env) with safe defaults."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def load_env_file(path: Path) -> None:
    """Load simple KEY=value lines. Variables that are already set win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())


load_env_file(BASE_DIR / ".env")

DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR") or BASE_DIR / "downloads")
MAX_DURATION_SECONDS = int(os.getenv("MAX_DURATION_SECONDS") or 2 * 60 * 60)
MAX_FILESIZE_MB = int(os.getenv("MAX_FILESIZE_MB") or 1024)
MAX_CONCURRENT_JOBS = int(os.getenv("MAX_CONCURRENT_JOBS") or 2)
MAX_REBUILD_MINUTES = float(os.getenv("MAX_REBUILD_MINUTES") or 6)
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB") or 200)
FILE_TTL_MINUTES = float(os.getenv("FILE_TTL_MINUTES") or 30)
JOB_RATE_LIMIT = os.getenv("JOB_RATE_LIMIT") or "10/minute"
METADATA_RATE_LIMIT = os.getenv("METADATA_RATE_LIMIT") or "30/minute"
ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in (os.getenv("ALLOWED_ORIGINS") or "http://localhost:5173").split(",")
    if origin.strip()
]
