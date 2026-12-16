#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
project=stacks/uptime-kuma/bootstrap
exec uv run --locked --project "$project" python -B "$project/alerts.py" "$@"
