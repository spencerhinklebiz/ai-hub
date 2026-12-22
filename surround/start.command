#!/bin/bash
# Double-click on a Mac to start ISV Surround with the audio interface.
cd "$(dirname "$0")"
( sleep 2; open "http://localhost:8080" ) &
./.venv/bin/python -m isv_surround "$@"
