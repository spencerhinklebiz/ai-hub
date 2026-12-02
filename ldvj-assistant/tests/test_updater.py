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


def zipball(version="0.5.0", extra=None) -> bytes:
    buf = io.BytesIO()
    top = "spencerhinklebiz-ai-hub-abc123/"
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(top + "README.md", "repo readme")
        z.writestr(top + "ldvj-assistant/ldvj/__init__.py", f'__version__ = "{version}"\n')
        z.writestr(top + "ldvj-assistant/ldvj/engine.py", "new engine\n")
        z.writestr(top + "ldvj-assistant/requirements.txt", "numpy\n")
        z.writestr(top + "ldvj-assistant/profiles/default.yaml", "new default\n")
        z.writestr(top + "ldvj-assistant/profiles/my-rig.yaml", "SHOULD NOT LAND\n")
        info = zipfile.ZipInfo(top + "ldvj-assistant/Start LDVJ Assistant.command")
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


def test_check(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: None)
    assert updater.check(root)["needs_token"]

    monkeypatch.setattr(updater, "load_token", lambda r=None: "tok")
    calls = []

    def fetch(url, token, accept=None):
        calls.append((url, token))
        if url.split("?")[0].endswith("__init__.py"):
            return b'__version__ = "0.5.0"\n'
        return b"## v0.5.0\n- shiny\n## v0.4.0\n- old\n"
    r = updater.check(root, fetch=fetch)
    assert r["newer"] and r["latest"] == "0.5.0" and "shiny" in r["notes"] and "old" not in r["notes"]
    assert all(u.startswith("https://api.github.com/repos/spencerhinklebiz/ai-hub/") and t == "tok" for u, t in calls)
    assert "ref=claude/loving-wright-9msy09" in calls[0][0]

    def denied(url, token, accept=None):
        raise urllib.error.HTTPError(url, 401, "nope", {}, None)
    assert "token" in updater.check(root, fetch=denied)["error"]


def test_install_downloads_the_channel(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    monkeypatch.setattr(updater, "_in_git", lambda r: False)
    monkeypatch.setattr(updater, "load_token", lambda r=None: "tok")
    seen = []

    def fetch(url, token, accept=None):
        seen.append(url)
        return zipball("0.5.0")
    res = updater.install(root, fetch=fetch)
    assert res["version"] == "0.5.0"
    assert seen == ["https://api.github.com/repos/spencerhinklebiz/ai-hub/zipball/claude/loving-wright-9msy09"]


def test_switching_channels(tmp_path, monkeypatch):
    root = make_install(tmp_path)
    assert updater.channel(root) == "stable" and updater.default_port(root) == 8765
    updater.set_channel("sandbox", root)
    assert updater.settings(root)["branch"] == "claude/ldvj-sandbox" and updater.channel(root) == "sandbox"
    assert updater.default_port(root) == 8766          # a sandbox copy can run next to the stable one
    updater.set_channel("stable", root)
    assert updater.settings(root)["branch"] == "claude/loving-wright-9msy09"
