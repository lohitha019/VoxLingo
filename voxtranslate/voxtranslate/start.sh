#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -d "$SCRIPT_DIR/.venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv "$SCRIPT_DIR/.venv"
  "$SCRIPT_DIR/.venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt"
fi
echo "Starting VoxLingo Studio at http://localhost:8000 ..."
exec "$SCRIPT_DIR/.venv/bin/uvicorn" app:app --app-dir "$SCRIPT_DIR" --host 0.0.0.0 --port 8000
