#!/bin/sh
# Use a clean environment containing requirements.lock and pyinstaller==6.22.3.
set -eu
cd "$(dirname "$0")/.."
: "${PYTHON:=python3}"
out="${1:?Pass the absolute path to a private temporary build directory}"
case "$out" in /*) ;; *) echo "Pass an absolute output path" >&2; exit 1;; esac
[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || exit 2
mkdir -p "$out/source"
make
cp cli.py reaper.py view.py server.py "$out/source/"
# uv relocates the Python config module to the builder's home. Freeze a clean
# copy for runtime ABI queries, without changing the installed interpreter.
"$PYTHON" - "$out/source" <<'PYCONF'
import importlib, sys, sysconfig
from pathlib import Path
name = sysconfig._get_sysconfigdata_name()
src = importlib.import_module(name).build_time_vars
values = {k: v.replace(sys.base_prefix, "/usr/local") if isinstance(v,str) else v for k,v in src.items()}
Path(sys.argv[1], name+".py").write_text("build_time_vars = "+repr(values)+"\n")
PYCONF
"$PYTHON" -m PyInstaller --clean --noconfirm --onefile --console --name vst-view \
    --distpath "$out/bin" --workpath "$out/work" --specpath "$out" \
    --add-binary "$PWD/build/vst-render:build" --add-data "$PWD/read_fx.lua:." \
    --hidden-import anyio._backends._asyncio --collect-data jsonschema_specifications \
    --copy-metadata mcp --exclude-module tkinter --exclude-module pytest \
    "$out/source/cli.py"
/usr/bin/codesign --verify --strict "$out/bin/vst-view"
"$out/bin/vst-view" plugins --json >/dev/null
