#!/usr/bin/env bash
# Start Goal Board on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")"

# Find a Python new enough for FastAPI (3.10+); the system python3 on macOS
# is often 3.9, which will not do.
find_python() {
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

if [ ! -d .venv ]; then
  if ! PYTHON=$(find_python); then
    echo "Goal Board needs Python 3.10 or newer, and none was found on PATH." >&2
    echo "Install one (e.g. 'brew install python@3.13') and run this again." >&2
    exit 1
  fi
  echo "Creating virtualenv in .venv using $PYTHON ..."
  "$PYTHON" -m venv .venv
  ./.venv/bin/pip install --quiet --upgrade pip
  echo "Installing dependencies ..."
  ./.venv/bin/pip install --quiet -r requirements.txt
fi

echo "Goal Board is starting on http://127.0.0.1:${PORT:-8000}"
exec ./.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port "${PORT:-8000}"
