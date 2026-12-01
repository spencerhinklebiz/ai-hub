"""Reading cue names off a screenshot of Lightkey (or anything else with named buttons).

Two readers:
  mac     the Mac's own text recognition (Vision). Free, works offline, nothing leaves the
          computer. Needs pyobjc-framework-Vision (in requirements.txt on macOS).
  claude  Claude reads the picture. Better at tight tiles, wrapped labels and telling frame
          titles from cue names. Needs an Anthropic API key (Setup tab) and the internet.

Both give the same thing back: frames (panel titles) with the cue names under them, and which
names were cut off ("Blinders Strob…"): those need finishing by hand before Lightkey will
answer to them.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYCHAIN_SERVICE = "ldvj-assistant-anthropic"
CLAUDE_MODEL = os.environ.get("LDVJ_CLAUDE_MODEL", "claude-opus-5-5")
MAX_CLAUDE_BYTES = 3_500_000          # base64 grows it by a third; the API takes 5 MB per image

# words on Lightkey's own screen that are never cue names
UI_WORDS = {"live", "design", "output", "cues", "cue", "effects", "presets", "fixtures", "groups",
            "palettes", "settings", "edit", "done", "add", "new", "delete", "duplicate", "master",
            "blackout", "tap", "bpm", "fade", "go", "stop", "search", "all", "none", "off", "on"}
ELLIPSIS = re.compile(r"\s*(…|\.\.\.|\.\.)\s*$")


class OCRUnavailable(RuntimeError):
    """This reader can't run here (wrong computer, missing package, no key)."""


# ------------------------------------------------------------------ images
def image_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) of a PNG or JPEG, without an imaging library."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 <= len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def media_type(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    raise ValueError("that isn't a picture I can read (PNG or JPEG please)")


# ------------------------------------------------------------------ layout
def _clean(text: str) -> tuple[str, bool]:
    t = " ".join(text.split())
    truncated = bool(ELLIPSIS.search(t))
    return ELLIPSIS.sub("", t).strip(), truncated


def _is_name(text: str) -> bool:
    if len(text) < 2 or not re.search(r"[A-Za-z]", text):
        return False
    if text.lower() in UI_WORDS:
        return False
    # 120.0 BPM, 00:12, 75%
    return not re.fullmatch(r"[\d:.%\s/-]+[A-Za-z]{0,3}", text)


def group_boxes(boxes: list[dict]) -> list[dict]:
    """Turn recognised text boxes into frames of cue names.

    boxes: [{"text", "x", "y", "w", "h"}] in pixels, y measured down from the top.
    Two-line tile labels are joined, larger text that has names under it becomes a frame
    title, and names ending in an ellipsis are marked truncated.
    Returns [{"title", "cues": [{"name", "truncated"}]}], top-left frame first."""
    items = []
    for b in boxes:
        text, trunc = _clean(b.get("text", ""))
        if text:
            items.append({**b, "text": text, "truncated": trunc})
    if not items:
        return []
    line_h = statistics.median(b["h"] for b in items)

    # join wrapped labels: a line straight under another, same size, centred on it
    items.sort(key=lambda b: (b["y"], b["x"]))
    joined, used = [], set()
    for i, a in enumerate(items):
        if i in used:
            continue
        cur = dict(a)
        for _ in range(2):                         # at most three lines per tile
            nxt = None
            for j in range(i + 1, len(items)):
                b = items[j]
                if j in used or cur["truncated"]:
                    continue
                gap = b["y"] - (cur["y"] + cur["h"])
                same_size = 0.75 < b["h"] / max(cur["h"], 1e-6) < 1.33
                ca, cb = cur["x"] + cur["w"] / 2, b["x"] + b["w"] / 2
                centred = abs(ca - cb) < 0.25 * max(cur["w"], b["w"]) + 0.3 * line_h
                if -0.2 * line_h <= gap < 0.45 * line_h and same_size and centred:
                    nxt = j
                    break
            if nxt is None:
                break
            b = items[nxt]
            used.add(nxt)
            x0, y0 = min(cur["x"], b["x"]), cur["y"]
            x1 = max(cur["x"] + cur["w"], b["x"] + b["w"])
            cur = {**cur, "text": f"{cur['text']} {b['text']}", "x": x0, "y": y0, "w": x1 - x0,
                   "h": b["y"] + b["h"] - y0, "lines": cur.get("lines", 1) + 1, "truncated": b["truncated"]}
        joined.append(cur)

    # frame titles: noticeably bigger text than a label line
    def size(b):
        return b["h"] / b.get("lines", 1)
    titles = [b for b in joined if size(b) >= 1.2 * line_h and re.search(r"[A-Za-z]{2}", b["text"])]
    names = [b for b in joined if b not in titles and _is_name(b["text"])]

    # titles on (about) the same height form a row of frames; a name belongs to the nearest
    # row above it, and in that row to the frame whose title starts left of it, closest
    rows: list[list[int]] = []
    for k in sorted(range(len(titles)), key=lambda k: titles[k]["y"]):
        if rows and abs(titles[k]["y"] - titles[rows[-1][0]]["y"]) < line_h:
            rows[-1].append(k)
        else:
            rows.append([k])

    frames: dict[int, dict] = {}
    order = []
    for n in names:
        best = None
        for row in reversed(rows):
            if titles[row[0]]["y"] > n["y"]:
                continue
            left_of = [k for k in row if titles[k]["x"] - 2 * line_h <= n["x"]]
            if left_of:
                best = max(left_of, key=lambda k: titles[k]["x"])
                break
        key = -1 if best is None else best
        if key not in frames:
            frames[key] = {"title": "" if best is None else titles[best]["text"], "cues": [],
                           "_pos": (0, 0) if best is None else (titles[best]["y"], titles[best]["x"])}
            order.append(key)
        frames[key]["cues"].append({"name": n["text"], "truncated": n["truncated"], "_pos": (n["y"], n["x"])})
    out = []
    for key in sorted(order, key=lambda k: frames[k]["_pos"]):
        f = frames[key]
        cues = sorted(f["cues"], key=lambda c: (round(c["_pos"][0] / line_h), c["_pos"][1]))
        out.append({"title": f["title"], "cues": [{"name": c["name"], "truncated": c["truncated"]} for c in cues]})
    return out


def flatten(frames: list[dict]) -> list[dict]:
    """Frames -> candidates for connect.match_names: [{"name", "context", "truncated"}], no repeats."""
    out, seen = [], set()
    for f in frames:
        for c in f.get("cues", []):
            name, trunc = _clean(c.get("name", ""))
            trunc = trunc or bool(c.get("truncated"))
            if not name or (name.lower(), f.get("title", "")) in seen:
                continue
            seen.add((name.lower(), f.get("title", "")))
            out.append({"name": name, "context": f.get("title", ""), "truncated": trunc})
    return out


# ------------------------------------------------------------- mac reader
def mac_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision  # noqa: F401
        return True
    except ImportError:
        return False


def mac_boxes(data: bytes) -> list[dict]:
    """Text boxes in pixels from the Mac's Vision text recognition."""
    if sys.platform != "darwin":
        raise OCRUnavailable("the built-in text recognition is a Mac feature")
    try:
        import Vision
        from Foundation import NSData
    except ImportError as e:
        raise OCRUnavailable("text recognition isn't installed: run  pip install pyobjc-framework-Vision") from e
    size = image_size(data)
    if not size:
        raise ValueError("couldn't read the picture's size (PNG or JPEG please)")
    w, h = size
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
        NSData.dataWithBytes_length_(data, len(data)), {})
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)            # cue names aren't dictionary words
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"text recognition failed: {err}")
    boxes = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        bb = obs.boundingBox()                        # 0-1, origin bottom-left
        boxes.append({"text": str(cands[0].string()), "conf": float(cands[0].confidence()),
                      "x": bb.origin.x * w, "y": (1 - bb.origin.y - bb.size.height) * h,
                      "w": bb.size.width * w, "h": bb.size.height * h})
    return boxes


# ---------------------------------------------------------- claude reader
PROMPT = """This is a screenshot of a lighting control app (usually Lightkey's Live view).
List the names of the cues, effects and presets you can see: the labels on the tiles/buttons
that a person would press to fire something.

- Copy each name exactly as shown: same spelling, capitals, spaces and punctuation.
- A label that wraps onto two lines inside one tile is one name.
- Group the names by the frame, panel or section title they sit under; use "" when there is none.
- If a name is cut off (ends with an ellipsis or runs out of its tile), give the part you can see
  without the ellipsis and set truncated to true.
- Leave out the app's own controls, menus, tabs, column headers, tempo/BPM readouts and fixture names."""

SCHEMA = {
    "type": "object",
    "properties": {
        "frames": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "cues": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "truncated": {"type": "boolean"}},
                    "required": ["name", "truncated"], "additionalProperties": False}},
            },
            "required": ["title", "cues"], "additionalProperties": False}},
    },
    "required": ["frames"], "additionalProperties": False,
}


def _key_file(root: Path = ROOT) -> Path:
    return root / ".anthropic-key"


def save_api_key(key: str, root: Path = ROOT) -> None:
    key = key.strip()
    if sys.platform == "darwin" and shutil.which("security"):
        subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE,
                        "-a", "anthropic", "-w", key], check=True, capture_output=True)
        return
    f = _key_file(root)
    f.write_text(key)
    f.chmod(0o600)


def load_api_key(root: Path = ROOT) -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    if sys.platform == "darwin" and shutil.which("security"):
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "anthropic", "-w"],
                           capture_output=True, text=True, check=False)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    f = _key_file(root)
    return f.read_text().strip() if f.exists() else None


def claude_available(root: Path = ROOT) -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(load_api_key(root))


def _shrink(data: bytes) -> tuple[bytes, str]:
    """Keep big Retina screenshots under the API's image size (macOS `sips`)."""
    mt = media_type(data)
    if len(data) <= MAX_CLAUDE_BYTES or not shutil.which("sips"):
        return data, mt
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "in", Path(d) / "out.jpg"
        src.write_bytes(data)
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85", "-Z", "2600",
                        str(src), "--out", str(dst)], check=True, capture_output=True)
        return dst.read_bytes(), "image/jpeg"


def claude_frames(data: bytes, client=None, root: Path = ROOT) -> list[dict]:
    """Ask Claude to read the screenshot. Returns frames like group_boxes()."""
    if client is None:
        try:
            import anthropic
        except ImportError as e:
            raise OCRUnavailable("the Claude reader isn't installed: run  pip install anthropic") from e
        key = load_api_key(root)
        if not key:
            raise OCRUnavailable("add your Anthropic API key first (Setup tab)")
        client = anthropic.Anthropic(api_key=key)
    img, mt = _shrink(data)
    request = {
        "model": CLAUDE_MODEL,
        "max_tokens": 16000,
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": mt,
                                         "data": base64.standard_b64encode(img).decode()}},
            {"type": "text", "text": PROMPT},
        ]}],
    }
    try:
        # a declined request is retried on another model inside the same call
        resp = client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"],
                                           fallbacks="default")
    except TypeError:                                # an older SDK without fallbacks
        resp = client.messages.create(**request)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude wouldn't read this picture; try the Mac reader")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("too many names in one picture: crop it to fewer frames and try again")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    return json.loads(text).get("frames", [])


# ------------------------------------------------------------------- both
def read_screenshot(data: bytes, reader: str = "auto", root: Path = ROOT) -> dict:
    """{"reader", "frames", "candidates"} from a screenshot. reader: auto, mac or claude."""
    media_type(data)                                 # refuse non-images early
    if reader == "auto":
        reader = "mac" if mac_available() else "claude" if claude_available(root) else ""
        if not reader:
            raise OCRUnavailable("no text reader here: on a Mac install pyobjc-framework-Vision, "
                                 "or add an Anthropic API key to use Claude")
    if reader == "mac":
        frames = group_boxes(mac_boxes(data))
    elif reader == "claude":
        frames = claude_frames(data, root=root)
    else:
        raise ValueError(f"unknown reader {reader}")
    return {"reader": reader, "frames": frames, "candidates": flatten(frames)}
