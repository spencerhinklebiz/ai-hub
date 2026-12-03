#!/bin/bash
# Double-click on a Mac: starts the Lyric Visualizer listening to the music, and opens its control page.
# The first run installs what it needs and downloads the speech model (a few minutes, needs internet once).
cd "$(dirname "$0")/bridge" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (a few minutes)…"
  python3 -m venv .venv || { echo "Setup failed. Is Python 3 installed? (python.org)"; read -r; exit 1; }
fi
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "Installing what the Lyric Visualizer needs…"
  .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt && touch .venv/.installed \
    || { echo "Setup failed. Check the internet connection and try again."; read -r; exit 1; }
fi
echo "If the Mac asks to let Terminal use the microphone, click Allow (that's how it hears the music)."
# open the control page once the Lyric Visualizer answers (not before, or the browser may show an old saved copy)
(for _ in $(seq 1 120); do curl -s -o /dev/null http://localhost:8770/api/info && break; sleep 1; done; open "http://localhost:8770") &
exec .venv/bin/python -m lyricviz --listen "$@"
