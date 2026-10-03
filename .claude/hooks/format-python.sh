#!/usr/bin/env bash
# Formats and lint-fixes any Python file an AI assistant just edited, so style never drifts.
# Receives the tool call as JSON on stdin; never blocks the edit.
file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)
case "$file" in
  *.py)
    uv run --quiet ruff format "$file" >/dev/null 2>&1
    uv run --quiet ruff check --fix "$file" >/dev/null 2>&1
    ;;
esac
exit 0
