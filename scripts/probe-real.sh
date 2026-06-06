#!/usr/bin/env bash
# Real DUT sanity:
#   bash scripts/probe-real.sh root@<DUT_IP>
# Requires: passwordless ssh from this host to the DUT, project venv.
set -euo pipefail
TARGET="${1:?usage: $0 ssh_target}"
DB="${DUT_PULSE_DB:-/tmp/dut-pulse-probe.db}"

cd "$(dirname "$0")/.."
[[ -d .venv ]] || { python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" --quiet; }

echo "» init db at $DB"
.venv/bin/python -m backend.cli init-db --db "$DB"

echo "» add host (idempotent)"
.venv/bin/python -m backend.cli add-host "$TARGET" --hostname "${TARGET#*@}" --db "$DB" \
  >/dev/null 2>&1 || true

echo "» sample now"
.venv/bin/python -m backend.cli sample-now "$TARGET" --db "$DB"

echo "» list hosts"
.venv/bin/python -m backend.cli list-hosts --db "$DB"
