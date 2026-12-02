"""Build and run the plugin's core tests (no Resolume needed).

    python3 tests/run_tests.py [--ffgl /path/to/ffgl]
Feeds the C++ side the exact OSC bytes the bridge sends, and the shared layout cases."""
import argparse
import socket
import struct
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parent / "bridge"))


def bridge_datagrams(path: Path):
    from lyricviz.osc import OSCOut
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(2)
    out = OSCOut([("127.0.0.1", rx.getsockname()[1])])
    out.style({"case": "upper", "reveal": "karaoke", "anim": "fade", "color": "#ffffff", "accent": "#ff00aa", "size": 0.75,
              "motion": "kinetic"})
    out.card({"id": 4, "font": "Permanent Marker", "layout": "phrase",
              "words": [{"text": "Don't"}, {"text": "let"}, {"text": "go", "emph": True}]})
    out.word(1)
    out.level(0.25)
    with open(path, "wb") as f:
        for _ in range(4):
            d = rx.recv(65536)
            f.write(struct.pack(">I", len(d)) + d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffgl", default="", help="FFGL SDK checkout (downloaded if omitted)")
    a = ap.parse_args()
    build = ROOT / "build"
    cfg = ["cmake", "-S", str(ROOT), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release"] + ([f"-DFFGL_SDK_DIR={a.ffgl}"] if a.ffgl else [])
    subprocess.run(cfg, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", str(build), "--config", "Release", "-j8"], check=True)
    tmp = Path(tempfile.mkdtemp())
    cases = tmp / "cases.txt"
    cases.write_text(subprocess.run([sys.executable, str(HERE / "cases_to_text.py")], check=True, capture_output=True, text=True).stdout)
    motion = tmp / "motion.txt"
    mc = json.loads((ROOT.parent / "shared" / "motion_cases.json").read_text())
    motion.write_text("".join(f"{c['id']} {c['layout']} {c['expect']['scale']!r} {c['expect']['dx']!r} {c['expect']['dy']!r} {c['expect']['rot']!r}\n"
                              for c in mc["cards"]))
    dgrams = tmp / "bridge.osc"
    bridge_datagrams(dgrams)
    exe = build / ("plugin_tests.exe" if sys.platform == "win32" else "plugin_tests")
    if not exe.exists():
        exe = build / "Release" / "plugin_tests.exe"
    r = subprocess.run([str(exe), str(ROOT.parent / "web" / "fonts"), str(cases), str(tmp / "hold.pgm"), str(dgrams), str(motion)])
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
