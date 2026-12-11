#!/bin/bash
# Double-click while Resolume is open (Preferences > Webserver on). Starts Autopilot moves one fade early.
source "$(dirname "$0")/_setup.sh"
.venv/bin/python -m rlt early "$@"
read -r -p "Stopped. Press Return to close."
