#!/usr/bin/env bash
# PostToolUse hook (Edit|Write|MultiEdit): format and lint the Python file Claude just changed.
# Remaining lint errors are sent back to Claude (exit 2) so it fixes them right away.
set -uo pipefail

file_path=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))' 2>/dev/null)

case "$file_path" in
  *.py | *.pyi) ;;
  *) exit 0 ;;
esac
[ -f "$file_path" ] || exit 0

cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

uv run --quiet ruff format "$file_path" >/dev/null 2>&1
if ! output=$(uv run --quiet ruff check --fix "$file_path" 2>&1); then
  echo "ruff found problems in $file_path (CLAUDE.md §8). Fix them:" >&2
  echo "$output" >&2
  exit 2
fi
exit 0
