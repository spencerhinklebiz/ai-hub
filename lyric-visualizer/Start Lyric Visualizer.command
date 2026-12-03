#!/bin/bash
# Double-click on a Mac: starts the Lyric Visualizer and opens its control page (first run installs what it needs).
cd "$(dirname "$0")/bridge" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (a minute or two)…"
  python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt || { echo "Setup failed. Is Python 3 installed? (python.org)"; read -r; exit 1; }
fi
(sleep 3; open "http://localhost:8770") &
exec .venv/bin/python -m lyricviz "$@"
