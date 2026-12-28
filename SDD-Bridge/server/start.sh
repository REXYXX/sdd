#!/usr/bin/env bash
# Run from any directory. Keep Python dependencies beside the app, not in system Python.
set -euo pipefail
cd -- "$(dirname -- "$0")"
py=.venv/bin/python
if [[ ! -x "$py" ]]; then
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else "Python 3.10+ required")'
    python3 -m venv .venv || {
        echo "Install Python 3.10+ with venv and pip, then retry." >&2
        exit 1
    }
fi
if ! "$py" -c 'import asyncssh' >/dev/null 2>&1; then
    options=(--disable-pip-version-check --no-input --only-binary=:all:)
    if [[ -d wheels ]]; then
        options+=(--no-index --find-links wheels)
    fi
    "$py" -m pip install "${options[@]}" -q -r requirements.txt >&2
fi
if (( $# == 0 )) && [[ -t 0 ]]; then
    exec "$py" -B -u -X utf8 gateway.py
fi
exec "$py" -B -u -X utf8 gateway.py start "$@"
