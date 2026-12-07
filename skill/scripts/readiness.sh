#!/bin/sh
if command -v selfgraph >/dev/null 2>&1; then
  exec selfgraph readiness "$@"
fi
for cmd in .venv/bin/selfgraph .venv/Scripts/selfgraph; do
  if [ -x "$cmd" ] || [ -x "$cmd.exe" ]; then
    exec "$cmd" readiness "$@"
  fi
done
for py in python3 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c "import selfgraph" >/dev/null 2>&1; then
    exec "$py" -m selfgraph readiness "$@"
  fi
done
if command -v npx >/dev/null 2>&1 && npx --no @hydradb/selfgraph --version >/dev/null 2>&1; then
  exec npx --no @hydradb/selfgraph readiness "$@"
fi
echo "readiness.sh: no selfgraph command found on PATH, in ./.venv, in python3 or python, or in a local npm install." >&2
echo "Activate the environment that has SelfGraph, or install the command: pipx install selfgraph, or npm install @hydradb/selfgraph." >&2
exit 127
