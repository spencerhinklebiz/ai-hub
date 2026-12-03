import io
import urllib.error
import zipfile
from pathlib import Path

import pytest

from ldvj import updater


def make_install(tmp: Path, version="0.4.0") -> Path:
    root = tmp / "ldvj-assistant"
    (root / "ldvj").mkdir(parents=True)
    (root / "profiles").mkdir()
    (root / "ldvj" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (root / "ldvj" / "engine.py").write_text("old engine\n")
    (root / "requirements.txt").write_text("numpy\n")
    (root / "profiles" / "default.yaml").write_text("old default\n")
    (root / "profiles" / "my-rig.yaml").write_text("MY RIG\n")
    (root / ".venv").mkdir()
    (root / ".venv" / "marker").write_text("venv\n")
    return root


def zipball(version="0.5.0", extra=None, top="spencerhinklebiz-ai-hub-abc123/", sub="ldvj-assistant/") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(top + "README.md", "repo readme")
        z.writestr(top + sub + "ldvj/__init__.py", f'__version__ = "{version}"\n')
        z.writestr(top + sub + "ldvj/engine.py", "new engine\n")
        z.writestr(top + sub + "requirements.txt", "numpy\n")
        z.writestr(top + sub + "profiles/default.yaml", "new default\n")
        z.writestr(top + sub + "profiles/my-rig.yaml", "SHOULD NOT LAND\n")
        info = zipfile.ZipInfo(top + sub + "Start LDVJ Assistant.command")
        info.external_attr = 0o755 << 16
        z.writestr(info, "#!/bin/bash\n")
        for k, v in (extra or {}).items():
            z.writestr(top + k, v)
    return buf.getvalue()


def test_versions_and_notes():
    assert updater.parse_version('__version__ = "0.10.2"') == (0, 10, 2)
    assert (0, 10, 0) > (0, 9, 9)
    log = "# What's new\n\n## v0.6.0\n- six\n\n## v0.5.0\n- five\n\n## v0.4.0\n- four\n"
    notes = updater.notes_since(log, (0, 4, 0))
    assert "six" in notes and "five" in notes and "four" not in notes


def test_install_keeps_your_rig_and_venv(tmp_path):
    root = make_install(tmp_path)
    changed = updater.install_from_zip(zipball(), root)
    assert (root / "ldvj" / "engine.py").read_text() == "new engine\n"
    assert (root / "profiles" / "default.yaml").read_text() == "new default\n"
    assert (root / "profiles" / "my-rig.yaml").read_text() == "MY RIG\n"
    assert (root / ".venv" / "marker").exists()
    assert updater.parse_version((root / "ldvj" / "__init__.py").read_text()) == (0, 5, 0)
    assert (root / "Start LDVJ Assistant.command").stat().st_mode & 0o111
    assert "requirements.txt" not in changed            # unchanged files aren't rewritten
    assert not (root / "README.md").exists()            # only the assistant's folder comes across


def test_a_wrong_download_changes_nothing(tmp_path):
    root = make_install(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x/other/thing.py", "nope")
    with pytest.raises(updater.UpdateError):
        updater.install_from_zip(buf.getvalue(), root)
    assert (root / "ldvj" / "engine.py").read_text() == "old engine\n"


PUBLIC = "https://api.github.com/repos/spencerhinklebiz/ldvj-assistant/"
PRIVATE = "https://api.github.com/repos/spencerhinklebiz/ai-hub/"


def _not_public_yet(url):
    if url.startswith(PUBLIC):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


def test_check_falls_back_to_the_token_until_the_public_repo_is_there(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: None)

    def fetch(url, token, accept=None):
        _not_public_yet(url)
        assert token is None                       # tried without a token, in case it's public
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    assert updater.check(root, fetch=fetch)["needs_token"]

    monkeypatch.setattr(updater, "load_token", lambda r=None: "tok")
    calls = []

    def fetch(url, token, accept=None):
        calls.append((url, token))
        _not_public_yet(url)
        if url.split("?")[0].endswith("__init__.py"):
            return b'__version__ = "0.5.0"\n'
        return b"## v0.5.0\n- shiny\n## v0.4.0\n- old\n"
    r = updater.check(root, fetch=fetch)
    assert r["newer"] and r["latest"] == "0.5.0" and "shiny" in r["notes"] and "old" not in r["notes"]
    assert calls[0] == (PUBLIC + "contents/ldvj/__init__.py?ref=main", None)        # public first, no token
    assert calls[1][0].startswith(PRIVATE + "contents/ldvj-assistant/") and calls[1][1] == "tok"
    assert "ref=claude/loving-wright-9msy09" in calls[1][0]

    def denied(url, token, accept=None):
        _not_public_yet(url)
        raise urllib.error.HTTPError(url, 401, "nope", {}, None)
    assert "token" in updater.check(root, fetch=denied)["error"]


def test_public_repo_needs_no_token(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    updater.set_channel("sandbox", root)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: None)
    calls = []

    def fetch(url, token, accept=None):
        calls.append((url, token))
        assert token is None and url.startswith(PUBLIC)
        if "zipball" in url:
            return zipball("0.5.0", top="spencerhinklebiz-ldvj-assistant-abc/", sub="")
        return b'__version__ = "0.5.0"\n' if "__init__" in url else b""
    r = updater.check(root, fetch=fetch)
    assert r["newer"] and r["source"] == "spencerhinklebiz/ldvj-assistant" and "needs_token" not in r
    assert "ref=sandbox" in calls[0][0]
    res = updater.install(root, fetch=fetch)
    assert res["version"] == "0.5.0" and calls[-1][0] == PUBLIC + "zipball/sandbox"
    assert (root / "ldvj" / "engine.py").read_text() == "new engine\n"
    assert (root / "profiles" / "my-rig.yaml").read_text() == "MY RIG\n"


def test_a_public_ai_hub_needs_no_token_either(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: None)
    seen = []

    def fetch(url, token, accept=None):
        seen.append((url, token))
        _not_public_yet(url)
        if "zipball" in url:
            return zipball("0.5.0")
        return b'__version__ = "0.5.0"\n' if "__init__" in url else b""
    r = updater.check(root, fetch=fetch)
    assert r["newer"] and r["source"] == "spencerhinklebiz/ai-hub"
    assert updater.install(root, fetch=fetch)["version"] == "0.5.0"
    assert all(t is None for _, t in seen)
    assert seen[-1][0] == PRIVATE + "zipball/claude/loving-wright-9msy09"


def test_install_downloads_the_channel(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: "tok")
    seen = []

    def fetch(url, token, accept=None):
        seen.append(url)
        _not_public_yet(url)
        return zipball("0.5.0")
    res = updater.install(root, fetch=fetch)
    assert res["version"] == "0.5.0"
    assert seen == [PUBLIC + "zipball/main", PRIVATE + "zipball/claude/loving-wright-9msy09"]


def test_switching_channels(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    assert updater.channel(root) == "stable" and updater.default_port(root) == 8765
    updater.set_channel("sandbox", root)
    assert updater.settings(root)["branch"] == "claude/ldvj-sandbox" and updater.channel(root) == "sandbox"
    assert updater.default_port(root) == 8766          # a sandbox copy can run next to the stable one
    updater.set_channel("stable", root)
    assert updater.settings(root)["branch"] == "claude/loving-wright-9msy09"
