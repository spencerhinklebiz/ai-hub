#!/bin/bash
# Double-click: opens Movies/Loop Maker. Drop clips into "Drop clips here"; DXV loops appear in "Loops".
source "$(dirname "$0")/_setup.sh"
.venv/bin/python -m rlt watch "$@"
read -r -p "Stopped. Press Return to close."
