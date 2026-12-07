#!/bin/sh
if command -v selfgraph >/dev/null 2>&1; then
  exec selfgraph readiness "$@"
fi
for cmd in .venv/bin/selfgraph .venv/Scripts/selfgraph .venv/Scripts/selfgraph.exe; do
  if [ -x "$cmd" ]; then
    exec "$cmd" readiness "$@"
  fi
done
for py in python3 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c "import selfgraph.__main__" >/dev/null 2>&1; then
    exec "$py" -m selfgraph readiness "$@"
  fi
done
dir=$PWD
while [ -n "$dir" ]; do
  if [ -x "${dir%/}/node_modules/.bin/selfgraph" ]; then
    exec "${dir%/}/node_modules/.bin/selfgraph" readiness "$@"
  fi
  [ "$dir" = / ] && break
  dir=${dir%/*}
  dir=${dir:-/}
done
echo "readiness.sh: no selfgraph command found on PATH, in ./.venv, in python3 or python, or in node_modules/.bin." >&2
echo "Activate the environment that has SelfGraph, or install the command: pipx install selfgraph, or npm install @hydradb/selfgraph." >&2
exit 127
