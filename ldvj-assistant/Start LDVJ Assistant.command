#!/bin/bash
# Double-click to start the LD/VJ Assistant. The first run sets everything up (a minute or two).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 isn't installed. A window will ask to install Apple's developer tools: click Install, then run this again."
  xcode-select --install
  read -r -p "Press Return to close."
  exit 1
fi
if [ ! -d .venv ]; then
  echo "First run: setting up (this takes a minute or two)..."
  python3 -m venv .venv || { read -r -p "Setup failed. Press Return to close."; exit 1; }
  .venv/bin/pip install --upgrade pip >/dev/null
  .venv/bin/pip install -r requirements.txt || { read -r -p "Install failed (see above). Press Return to close."; exit 1; }
fi
( sleep 3; open "http://localhost:8765" ) &
echo "LD/VJ Assistant is running. Leave this window open; close it (or press Ctrl+C) to stop."
.venv/bin/python -m ldvj run "$@"
