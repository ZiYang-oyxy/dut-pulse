#!/usr/bin/env bash
# Real DUT sanity:
#   DUT_PULSE_DSN=postgres://... bash scripts/probe-real.sh root@<DUT_IP>
# Requires: passwordless ssh from this host to the DUT, project venv,
# 一个可连的 PG 实例(local docker 或远端 timescaledb)。
set -euo pipefail
TARGET="${1:?usage: $0 ssh_target}"
: "${DUT_PULSE_DSN:?must set DUT_PULSE_DSN=postgres://...}"

cd "$(dirname "$0")/.."
[[ -d .venv ]] || { python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" --quiet; }

echo "» init schema (idempotent)"
.venv/bin/python -m backend.cli init-db

echo "» add host (idempotent)"
.venv/bin/python -m backend.cli add-host "$TARGET" --hostname "${TARGET#*@}" \
  >/dev/null 2>&1 || true

echo "» sample now"
.venv/bin/python -m backend.cli sample-now "$TARGET"

echo "» list hosts"
.venv/bin/python -m backend.cli list-hosts
