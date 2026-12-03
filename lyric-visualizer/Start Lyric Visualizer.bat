@echo off
rem Double-click on Windows: starts the Lyric Visualizer listening to the music, and opens its control page.
rem The first run installs what it needs and downloads the speech model (a few minutes, needs internet once).
cd /d "%~dp0bridge"
if not exist .venv\Scripts\python.exe (
  echo First run: setting up...
  py -3 -m venv .venv || python -m venv .venv
)
if not exist .venv\.installed (
  echo Installing what the Lyric Visualizer needs...
  .venv\Scripts\python -m pip install -q --upgrade pip
  .venv\Scripts\pip install -q -r requirements.txt && echo done> .venv\.installed
)
start "" "http://localhost:8770"
.venv\Scripts\python -m lyricviz --listen %*
pause
