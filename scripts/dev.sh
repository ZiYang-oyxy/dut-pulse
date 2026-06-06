#!/usr/bin/env bash
# Local dev launcher: starts uvicorn with auto-reload, listens on :18000.
# 需 DUT_PULSE_DSN 指向一个可写的 PG (TimescaleDB);未设则 /health 返回 503。
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -U pip --quiet
  .venv/bin/pip install -e ".[dev]" --quiet
fi

if [[ -z "${DUT_PULSE_DSN:-}" ]]; then
  echo "[WARN] DUT_PULSE_DSN unset — service will start with /health=503"
  echo "       export DUT_PULSE_DSN='postgres://dutpulse:dutpulse@127.0.0.1:5432/dutpulse'"
fi

exec .venv/bin/uvicorn backend.app:app --reload --host 127.0.0.1 --port 18000
