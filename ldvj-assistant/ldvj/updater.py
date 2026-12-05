"""Check for updates / install update.

Updates come from GitHub. First choice is the public LD/VJ Assistant repo, which needs
no token at all. Until that repo is public, they come from the ai-hub repo: with no token
if ai-hub is public, otherwise with a read-only access token; the token is kept in the macOS Keychain (or, on
other systems, a file only you can read) and only ever sent to api.github.com.

What an update keeps: profiles/my-rig.yaml, the .venv folder, and your settings.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the ldvj-assistant folder
REPO = "spencerhinklebiz/ai-hub"
BRANCH = "claude/loving-wright-9msy09"                 # the update channel
SUBDIR = "ldvj-assistant"

# Where updates come from, in order. The public one needs no token; the private one is
# the fallback while the public repo isn't there (or isn't public) yet.
PUBLIC = {"repo": "spencerhinklebiz/ldvj-assistant", "subdir": "", "token": False,
          "branches": {"stable": "main", "sandbox": "sandbox"}}
PRIVATE = {"repo": REPO, "subdir": SUBDIR, "token": True,
           "branches": {"stable": BRANCH, "sandbox": "claude/ldvj-sandbox"}}
SOURCES = [PUBLIC, PRIVATE]
KEEP = {".venv", ".update.json", ".update-token", ".anthropic-key", ".ldvj-settings.json", "profiles/my-rig.yaml", "recordings", "learned"}
KEYCHAIN_SERVICE = "ldvj-assistant-github"


# ---------------------------------------------------------------- settings
def _settings_path(root: Path = ROOT) -> Path:
    return root / ".update.json"


CHANNELS = {"stable": BRANCH, "sandbox": "claude/ldvj-sandbox"}


def set_channel(name: str, root: Path = ROOT) -> dict:
    """stable (tested) or sandbox (new features, less tested)."""
    branch = CHANNELS.get(name, name)        # stored as the private branch name, which older copies read
    p = _settings_path(root)
    data = json.loads(p.read_text()) if p.exists() else {}
    data["branch"] = branch
    p.write_text(json.dumps(data, indent=2))
    return settings(root)


def channel(root: Path = ROOT) -> str:
    b = settings(root)["branch"]
    return next((k for k, v in CHANNELS.items() if v == b), b)


def _sources(root: Path = ROOT) -> list[dict]:
    """Where to look for this copy's channel: [{repo, subdir, branch, token}], best first.
    A custom repo/branch in .update.json is used as it is (with a token)."""
    s = settings(root)
    ch = channel(root)
    if ch in CHANNELS:
        return [{"repo": src["repo"], "subdir": src["subdir"], "branch": src["branches"][ch],
                 "token": src["token"]} for src in SOURCES]
    return [{"repo": s["repo"], "subdir": SUBDIR if s["repo"] == REPO else "", "branch": s["branch"], "token": True}]


# Stable and sandbox can be installed side by side, each in its own folder: each copy remembers
# its channel in .update.json (kept through updates) and opens on its own port, so both can run.
PORTS = {"stable": 8765, "sandbox": 8766}


def default_port(root: Path = ROOT) -> int:
    return PORTS.get(channel(root), 8765)


def settings(root: Path = ROOT) -> dict:
    p = _settings_path(root)
    data = {"repo": REPO, "branch": BRANCH}
    if p.exists():
        try:
            data.update(json.loads(p.read_text()))
        except Exception:
            pass
    return data


# ------------------------------------------------------------------- token
def _token_file(root: Path = ROOT) -> Path:
    return root / ".update-token"


def save_token(token: str, root: Path = ROOT) -> None:
    token = token.strip()
    if sys.platform == "darwin" and shutil.which("security"):
        subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE,
                        "-a", "github", "-w", token], check=True, capture_output=True)
        return
    f = _token_file(root)
    f.write_text(token)
    f.chmod(0o600)


def load_token(root: Path = ROOT) -> str | None:
    if os.environ.get("LDVJ_GITHUB_TOKEN"):
        return os.environ["LDVJ_GITHUB_TOKEN"]
    if sys.platform == "darwin" and shutil.which("security"):
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", "github", "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    f = _token_file(root)
    return f.read_text().strip() if f.exists() else None


# ----------------------------------------------------------------- versions
def parse_version(text: str) -> tuple[int, ...]:
    m = re.search(r'__version__\s*=\s*"([0-9.]+)"', text)
    if not m:
        raise ValueError("no version found")
    return tuple(int(x) for x in m.group(1).split("."))


def vstr(v: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in v)


def notes_since(changelog: str, current: tuple[int, ...]) -> str:
    """The CHANGELOG sections newer than the installed version."""
    out, keep = [], False
    for line in changelog.splitlines():
        m = re.match(r"^##\s+v?([0-9.]+)", line)
        if m:
            keep = tuple(int(x) for x in m.group(1).split(".")) > current
        if keep:
            out.append(line)
    return "\n".join(out).strip()


# --------------------------------------------------------------------- http
def _ssl_context():
    if os.environ.get("SSL_CERT_FILE"):          # a proxy or company network with its own certificate
        return ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _get(url: str, token: str | None, accept: str = "application/vnd.github.raw") -> bytes:
    headers = {"Accept": accept, "User-Agent": "ldvj-assistant-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, context=_ssl_context(), timeout=30) as r:
        return r.read()


class UpdateError(Exception):
    pass


def _explain(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return "GitHub refused the token. Check it has read access (Contents: Read) to the ai-hub repo."
        if e.code == 404:
            return "GitHub can't find the update channel. If a token is saved, it may not cover the ai-hub repo."
        return f"GitHub answered {e.code}."
    if isinstance(e, urllib.error.URLError):
        return f"Couldn't reach GitHub ({e.reason}). Check the internet connection."
    return str(e)


def _in_git(root: Path) -> bool:
    return any((p / ".git").exists() for p in [root, *root.parents][:3])


# -------------------------------------------------------------------- check
def _try_sources(root: Path, fetch, attempt):
    """Run attempt(source, token) on each update source in turn: the public one first (no
    token), then the private one if a token is saved. Returns (result, source) or raises the
    most useful error."""
    token = load_token(root)
    soft, hard, skipped = [], [], False
    for src in _sources(root):
        if src["token"] and not token:
            try:                                   # no token: works too if that repo is public
                return attempt(src, None), src
            except Exception:
                skipped = True                     # private: it needs a token we don't have
                continue
        try:
            return attempt(src, token if src["token"] else None), src
        except Exception as e:
            # the public repo failing (not there yet, not public yet) only means: try the next one
            (hard if src["token"] else soft).append(e)
    if hard:
        raise hard[-1]
    if skipped:
        raise NeedsToken()
    raise soft[-1]


class NeedsToken(Exception):
    pass


def _api(src: dict) -> str:
    sub = f"/{src['subdir']}" if src["subdir"] else ""
    return f"https://api.github.com/repos/{src['repo']}/contents{sub}"


def check(root: Path = ROOT, fetch=_get) -> dict:
    cur = parse_version((root / "ldvj" / "__init__.py").read_text())
    base = {"current": vstr(cur), "git": _in_git(root), "channel": channel(root)}

    def attempt(src, token):
        latest = parse_version(fetch(f"{_api(src)}/ldvj/__init__.py?ref={src['branch']}", token).decode())
        try:
            changelog = fetch(f"{_api(src)}/CHANGELOG.md?ref={src['branch']}", token).decode()
        except Exception:
            changelog = ""
        return latest, changelog
    try:
        (latest, changelog), src = _try_sources(root, fetch, attempt)
    except NeedsToken:
        return {**base, "needs_token": True}
    except Exception as e:
        return {**base, "error": _explain(e)}
    return {**base, "latest": vstr(latest), "newer": latest > cur, "source": src["repo"],
            "notes": notes_since(changelog, cur) if latest > cur else ""}


# ------------------------------------------------------------------ install
def install_from_zip(data: bytes, root: Path = ROOT, subdir: str = SUBDIR) -> list[str]:
    """Unpack a GitHub zipball over the install, keeping your rig and settings.
    subdir: where the app sits in the repo ("" when it is the whole repo).
    Returns the paths that changed."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    want = f"/{subdir}/ldvj/__init__.py" if subdir else "/ldvj/__init__.py"
    prefix = next((n.split("/", 1)[0] + (f"/{subdir}/" if subdir else "/") for n in names
                   if n.endswith(want) and n.count("/") == want.count("/")), None)
    if prefix is None:
        raise UpdateError("The download doesn't look like the LD/VJ Assistant.")
    staging = Path(tempfile.mkdtemp(prefix="ldvj-update-"))
    try:
        files = []
        for info in zf.infolist():
            if not info.filename.startswith(prefix) or info.is_dir():
                continue
            rel = info.filename[len(prefix):]
            if not rel or rel in KEEP or rel.split("/")[0] in KEEP or ".." in Path(rel).parts:
                continue
            dest = staging / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(info))
            mode = (info.external_attr >> 16) & 0o777
            if mode & 0o111 or rel.endswith(".command"):
                dest.chmod(0o755)
            files.append(rel)
        if "ldvj/__init__.py" not in files:
            raise UpdateError("The download is missing files; nothing was changed.")
        changed = []
        for rel in files:
            src, dst = staging / rel, root / rel
            if dst.exists() and dst.read_bytes() == src.read_bytes():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            changed.append(rel)
        return changed
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def install(root: Path = ROOT, fetch=_get) -> dict:
    if _in_git(root):
        r = subprocess.run(["git", "-C", str(root), "pull", "--ff-only"], capture_output=True, text=True)
        if r.returncode != 0:
            raise UpdateError(f"git pull failed: {r.stderr.strip()[:300]}")
        changed = ["(git pull)"]
    else:
        def attempt(src, token):
            return fetch(f"https://api.github.com/repos/{src['repo']}/zipball/{src['branch']}", token,
                         accept="application/vnd.github+json")
        try:
            data, src = _try_sources(root, fetch, attempt)
        except NeedsToken as e:
            raise UpdateError("Add a GitHub token first.") from e
        except Exception as e:
            raise UpdateError(_explain(e)) from e
        changed = install_from_zip(data, root, subdir=src["subdir"])
    if "requirements.txt" in changed or changed == ["(git pull)"]:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(root / "requirements.txt")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise UpdateError(f"Installing new requirements failed: {r.stderr.strip()[-300:]}")
    return {"changed": changed,
            "version": vstr(parse_version((root / "ldvj" / "__init__.py").read_text()))}


def restart() -> None:
    """Start the new version in place of this one (same command-line options)."""
    os.execv(sys.executable, [sys.executable, "-m", "ldvj", *sys.argv[1:]])
