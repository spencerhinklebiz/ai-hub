# Shared by the .command launchers: make sure Python and the libraries are there.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 isn't installed. A window will ask to install Apple's developer tools: click Install, then run this again."
  xcode-select --install
  read -r -p "Press Return to close."
  exit 1
fi
if [ ! -f .venv/.ready ]; then
  echo "First run: setting up (a minute or two)..."
  python3 -m venv .venv || { read -r -p "Setup failed. Press Return to close."; exit 1; }
  .venv/bin/pip install --upgrade pip >/dev/null
  .venv/bin/pip install -r requirements.txt || { read -r -p "Install failed (see above). Press Return to close."; exit 1; }
  touch .venv/.ready
fi
