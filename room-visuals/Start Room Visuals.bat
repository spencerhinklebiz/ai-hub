@echo off
REM Double-click on Windows: starts Room Visuals and opens the director page.
cd /d "%~dp0bridge"
if not exist .venv\Scripts\python.exe (
  echo First run: setting up...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\pip install -q -r requirements.txt -r requirements-live.txt
)
start "" "http://localhost:8790/sandbox/"
.venv\Scripts\python -m roomviz %*
pause
