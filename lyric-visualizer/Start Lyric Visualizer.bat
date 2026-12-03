@echo off
rem Double-click on Windows: starts the Lyric Visualizer bridge (first run installs what it needs).
cd /d "%~dp0bridge"
if not exist .venv\Scripts\python.exe (
  echo First run: setting up...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\pip install -q -r requirements.txt
)
start "" "http://localhost:8770"
.venv\Scripts\python -m lyricviz %*
pause
