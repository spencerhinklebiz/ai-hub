#!/bin/bash
# Double-click while Resolume is open: shows what Autopilot Early can see, and saves it for tuning.
source "$(dirname "$0")/_setup.sh"
.venv/bin/python -m rlt probe --save "$HOME/Desktop/resolume-composition.json"
read -r -p "Press Return to close."
