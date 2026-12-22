#!/bin/sh
set -eu
cd -- "$(dirname -- "$0")"
for python in python3.11 python3.12 python3; do
    if command -v "$python" >/dev/null 2>&1; then
        exec "$python" -I -B -X utf8 install.py
    fi
done
echo "CPython 3.11 or 3.12 with venv is required." >&2
exit 1
