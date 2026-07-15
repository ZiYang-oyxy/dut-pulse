#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/backend/api/__pycache__" "$tmp/backend/keep"
touch "$tmp/backend/api/__pycache__/hosts.cpython-311.pyc"
touch "$tmp/backend/keep/data.txt"

# shellcheck source=../scripts/_migrations.sh
source "$repo/scripts/_migrations.sh"

cleanup_legacy_paths "$tmp"
[[ ! -e "$tmp/backend/api" ]]
[[ -f "$tmp/backend/keep/data.txt" ]]

# A second run is a no-op and must preserve neighboring content.
cleanup_legacy_paths "$tmp"
[[ -f "$tmp/backend/keep/data.txt" ]]

# Unexpected source/data must never be removed by a stale migration rule.
mkdir -p "$tmp/backend/api"
touch "$tmp/backend/api/hosts.py"
if cleanup_legacy_paths "$tmp"; then
    echo "cleanup unexpectedly accepted a non-pyc file" >&2
    exit 1
fi
[[ -f "$tmp/backend/api/hosts.py" ]]

echo "upgrade legacy cleanup smoke: OK"
