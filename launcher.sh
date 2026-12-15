#!/bin/sh
set -eu
d="$HOME/.local/share/mcp/vst-view"
exec "$d/.venv/bin/python" -Es "$d/cli.py" "$@"
