#!/usr/bin/env bash
# Local dev launcher: starts uvicorn with auto-reload, listens on :18000.
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -U pip --quiet
  .venv/bin/pip install -e ".[dev]" --quiet
fi
exec .venv/bin/uvicorn backend.app:app --reload --host 127.0.0.1 --port 18000
