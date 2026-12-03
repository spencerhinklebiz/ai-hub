"""Font files: the bundled set (web/fonts), plus fonts sent from the phone.

Everything is mirrored into the shared fonts folder that the Resolume plugin reads:
  macOS/Linux: ~/Documents/Lyric Visualizer/Fonts      Windows: %USERPROFILE%\\Documents\\Lyric Visualizer\\Fonts
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
BUNDLED = WEB / "fonts"
FONT_EXT = {".ttf", ".otf"}


def shared_dir() -> Path:
    return Path.home() / "Documents" / "Lyric Visualizer" / "Fonts"


def name_from_file(filename: str) -> str:
    """Same rule as the app: 'My-Font_Bold.ttf' -> 'My Font Bold'."""
    return re.sub(r"[-_]+", " ", Path(filename).stem).strip()


def safe_filename(name: str, ext: str) -> str:
    base = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip().replace(" ", "-") or "font"
    return base + (ext if ext in FONT_EXT else ".ttf")


def sync_shared(dest: Path | None = None) -> Path:
    dest = dest or shared_dir()
    dest.mkdir(parents=True, exist_ok=True)
    for f in BUNDLED.glob("*.ttf"):
        target = dest / f.name
        if not target.exists() or target.stat().st_size != f.stat().st_size:
            shutil.copyfile(f, target)
    for name in ("OFL.txt", "LICENSE-APACHE-2.0.txt", "LICENSES.md"):
        if (BUNDLED / name).exists():
            shutil.copyfile(BUNDLED / name, dest / name)
    return dest


class FontBook:
    """Family name -> font file. Knows each file by its internal family name and by its file name."""

    def __init__(self, dirs: list[Path], family_of=None):
        self.dirs = dirs
        self.family_of = family_of  # callable(path) -> internal family name, optional
        self.files: dict[str, Path] = {}
        self.scan()

    def scan(self):
        for d in self.dirs:
            if not d.exists():
                continue
            for f in sorted(d.iterdir()):
                if f.suffix.lower() in FONT_EXT:
                    self.files.setdefault(name_from_file(f.name).lower(), f)
                    if self.family_of:
                        try:
                            fam = self.family_of(f)
                            if fam:
                                self.files.setdefault(fam.lower(), f)
                        except Exception:  # unreadable font: skip it
                            pass

    def path(self, name: str) -> Path | None:
        return self.files.get((name or "").lower())

    def add(self, name: str, filename: str, data: bytes, dest: Path) -> Path:
        dest.mkdir(parents=True, exist_ok=True)
        p = dest / safe_filename(name, Path(filename).suffix.lower())
        p.write_bytes(data)
        self.files[name.lower()] = p
        return p
