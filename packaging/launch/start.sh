#!/bin/sh
set -eu
cd -- "$(dirname -- "$0")"
python=./runtime/bin/python3.11
if [ ! -d runtime ]; then
    python=./.venv/bin/python
    if [ ! -x "$python" ]; then
        echo "Source edition. Run sh install-online.sh first." >&2
        exit 1
    fi
elif [ ! -x "$python" ]; then
    echo "Check extraction and permissions: chmod u+x runtime/bin/python3.11" >&2
    exit 1
fi
exec "$python" -I -B -X utf8 start.py "$@"
