#!/usr/bin/env bash
# Run main.py inside a uv-managed environment. First run sets up the project automatically.
# Usage:  ./run.sh [token]      (arguments are passed straight through to main.py)
# Change Python for first-time setup:  PYTHON=3.13 ./run.sh
set -euo pipefail

# Always run from the directory containing run.sh (.token and agent.json are looked up relative to it)
cd "$(dirname "${BASH_SOURCE[0]}")"

if ! command -v uv >/dev/null 2>&1; then
    echo "[run.sh] 'uv' not found. Install it: https://docs.astral.sh/uv/" >&2
    exit 1
fi

# One-time bootstrap: convert requirements.txt into a uv project
if [ ! -f pyproject.toml ]; then
    echo "[run.sh] Setting up uv project from requirements.txt ..."
    uv init --bare --python "${PYTHON:-3.14}" --pin-python
    uv add --quiet -r requirements.txt
fi

exec uv run main.py "$@"