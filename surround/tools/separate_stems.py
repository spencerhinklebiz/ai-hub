"""Batch stem separation for your own sets (best quality, done ahead of time).

Runs Demucs on every audio file in a folder and writes 4 stems per track
(drums, bass, vocals, other) into  <out>/<track name>/<track name> - <stem>.wav
Drop a track's folder into Ableton, put each stem on its own track, and route
each track to its own output (or to ISV Surround's inputs).

Setup once:   pip install demucs
Use:          python tools/separate_stems.py ~/Music/Set --out ~/Music/Set-stems
Options:      --model htdemucs_ft (slower, a little better)   --dry-run   --two (vocals + rest only)
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AUDIO = {".wav", ".aiff", ".aif", ".mp3", ".flac", ".m4a", ".ogg"}


def tracks(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in AUDIO and not p.name.startswith("."))


def command(track: Path, tmp: Path, model: str, two: bool) -> list[str]:
    cmd = [sys.executable, "-m", "demucs", "-n", model, "-o", str(tmp), "--float32"]
    if two:
        cmd += ["--two-stems", "vocals"]
    return cmd + [str(track)]


def collect(track: Path, tmp: Path, model: str, out: Path) -> list[Path]:
    src = tmp / model / track.stem
    dest = out / track.stem
    dest.mkdir(parents=True, exist_ok=True)
    moved = []
    for f in sorted(src.glob("*.wav")):
        target = dest / f"{track.stem} - {f.stem}.wav"
        shutil.move(str(f), target)
        moved.append(target)
    return moved


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--model", default="htdemucs")
    ap.add_argument("--two", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    out = a.out or a.folder.with_name(a.folder.name + "-stems")
    items = tracks(a.folder)
    if not items:
        print(f"No audio files in {a.folder}")
        return 1
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for i, t in enumerate(items, 1):
            if (out / t.stem).exists() and any((out / t.stem).glob("*.wav")):
                print(f"[{i}/{len(items)}] {t.name}: already done")
                continue
            cmd = command(t, tmp, a.model, a.two)
            print(f"[{i}/{len(items)}] {t.name}")
            if a.dry_run:
                print("   ", " ".join(cmd))
                continue
            r = subprocess.run(cmd)
            if r.returncode != 0:
                print(f"    Demucs failed on {t.name}. Is it installed? pip install demucs")
                continue
            for f in collect(t, tmp, a.model, out):
                print(f"    {f.name}")
    print(f"Stems are in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
