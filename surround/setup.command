#!/bin/bash
# Double-click on a Mac to install ISV Surround (once). Needs Python 3.9 or newer.
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/ and run this again."
  read -n 1 -s -r -p "Press any key to close."; exit 1
fi
python3 -m venv .venv && ./.venv/bin/pip install --upgrade pip -q && ./.venv/bin/pip install -r requirements.txt
echo; echo "Done. Double-click start.command (or demo.command to try it with no hardware)."
read -n 1 -s -r -p "Press any key to close."
