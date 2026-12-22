#!/bin/sh
set -eu
cd -- "$(dirname -- "$0")"
if [ ! -x ./runtime/bin/python3.11 ]; then
    echo "Extract the entire portable ZIP and check Python permissions." >&2
    exit 1
fi
exec ./runtime/bin/python3.11 -I -B -X utf8 xtb_setup.py "$@"
