#!/usr/bin/env bash
# Set up a Lyric Visualizer AI worker on a rented Linux machine (or a spare Mac with the Apple requirements instead).
# Run from the lyric-visualizer folder. Then start it with:
#   LYRICVIZ_WORKER_TOKEN=<a long random secret> python -m lyricviz.worker --https
# and give the bridge --worker-url https://<this machine>:8775 --worker-fingerprint <the printed fingerprint>
# (with the same token in LYRICVIZ_WORKER_TOKEN). Open port 8775 to your venue's address only.
set -euo pipefail
python3 -m venv .venv
. .venv/bin/activate
pip install -U pip
pip install -r bridge/requirements.txt -r bridge/requirements-live.txt
if command -v nvidia-smi >/dev/null 2>&1; then
  pip install torch diffusers safetensors   # NVIDIA: run with --engine torch
fi
cd bridge
python -m lyricviz.localgen bench --frames 6   # downloads the model the first time, then shows the speed
