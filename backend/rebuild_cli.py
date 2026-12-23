"""Rebuild a beat from the command line: python rebuild_cli.py "My Beat.mp3" [--bpm 140]"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from services.downloader import ConverterError
from services.rebuild.pipeline import rebuild


def main() -> int:
    parser = argparse.ArgumentParser(description="Split instrumentals you own for BandLab.")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--bpm", type=float, help="use this tempo instead of detecting it")
    parser.add_argument("--out", type=Path, default=Path("."), help="folder for the ZIPs")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    failures = 0
    for file in options.files:
        def show(stage: str, percent: float) -> None:
            print(f"\r{file.name}: {stage:<12} {percent:3.0f}%", end="", flush=True)

        with tempfile.TemporaryDirectory() as folder:
            try:
                result, summary = rebuild(file, file.stem, options.bpm, Path(folder), show)
            except ConverterError as error:
                print(f"\r{file.name}: {error.message}")
                failures += 1
                continue
            target = options.out / result.filename
            shutil.move(result.path, target)
        print(f"\r{file.name}: {summary['bpm']:g} BPM, {summary['key']}, "
              f"{len(summary['stems'])} stems -> {target}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
