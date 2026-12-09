#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ -x .venv/bin/python ]; then
  exec .venv/bin/python s2v_web.py "$@"
fi
exec python3 s2v_web.py "$@"
