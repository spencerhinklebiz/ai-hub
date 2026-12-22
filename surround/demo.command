#!/bin/bash
# Double-click on a Mac to try ISV Surround with a built-in test track (no hardware).
cd "$(dirname "$0")"
( sleep 2; open "http://localhost:8080" ) &
./.venv/bin/python -m isv_surround --demo
