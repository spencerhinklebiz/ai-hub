#!/bin/bash
# Double-click on a Mac: starts Room Visuals and opens the director page (first run installs what it needs).
cd "$(dirname "$0")/bridge" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (a few minutes; the AI model downloads the first time you go live)…"
  python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip \
    && .venv/bin/pip install -q -r requirements.txt -r requirements-live.txt \
    || { echo "Setup failed. Is Python 3 installed? (python.org)"; read -r; exit 1; }
fi
(sleep 3; open "http://localhost:8790/sandbox/") &
exec .venv/bin/python -m roomviz "$@"
