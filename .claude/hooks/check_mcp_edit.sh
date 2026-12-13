#!/usr/bin/env bash
# PostToolUse hook for Edit|Write: check an edited mcp_alquimia/ file against the
# rules in .claude/rules/mcp-*.md. Exit 2 sends the findings back to Claude.
set -u

file_path=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))')
package="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}/mcp_alquimia"

case "$file_path" in
  "$package"/*.py | "$package"/*.c | "$package"/*.h) ;;
  *) exit 0 ;;
esac
[ -f "$file_path" ] || exit 0
cd "$package" || exit 0

lint=""
if [[ "$file_path" == *.py ]]; then
  lint=$(uv run --frozen --quiet --group lint ruff check --output-format concise --quiet "$file_path" 2>&1)
fi
conventions=$(.venv/bin/python build_tools/check_conventions.py --diff "$file_path" 2>&1)
findings=$(printf '%s\n%s' "$lint" "$conventions" | sed '/^$/d')

if [ -n "$findings" ]; then
  printf 'Convention check failed for %s; fix these before continuing:\n%s\n' "$file_path" "$findings" >&2
  exit 2
fi
exit 0
