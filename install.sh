#!/bin/sh
# Per-user install, deliberately independent of the project after copying.
set -eu
umask 077
cd "$(dirname "$0")"
case "${1:-}" in ""|--codex) ;; *) echo "Usage: ./install.sh [--codex]" >&2; exit 2;; esac
dest="$HOME/.local/share/mcp/vst-view"
cli="$HOME/.local/bin/vst-view"
if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -f "$dest/.vst-view-managed" ]; }; then
  echo "已有其他安装占用 $dest" >&2; exit 1
fi
if { [ -e "$cli" ] || [ -L "$cli" ]; } && [ "$(readlink "$cli" || :)" != "$dest/launcher.sh" ]; then
  echo "已有其他命令占用 $cli" >&2; exit 1
fi
command -v uv >/dev/null || { echo '需要安装 uv' >&2; exit 1; }
make
mkdir -p "$dest/build" "$HOME/.local/bin"
touch "$dest/.vst-view-managed"
if [ ! -x "$dest/.venv/bin/python" ]; then
  uv venv --python 3.12 "$dest/.venv"
fi
uv pip sync -q --python "$dest/.venv/bin/python" requirements.lock
for f in LICENSE cli.py view.py reaper.py server.py read_fx.lua requirements.txt requirements.lock; do
  install -m 600 "$f" "$dest/$f"
done
install -m 600 vendor/pluginterfaces/LICENSE.txt "$dest/LICENSE-vst3.txt"
install -m 700 build/vst-render "$dest/build/vst-render"
install -m 700 launcher.sh "$dest/launcher.sh"
if [ ! -L "$cli" ]; then ln -s "$dest/launcher.sh" "$cli"; fi
"$cli" --help >/dev/null
echo "已安装 $cli"
if [ "${1:-}" = --codex ]; then
  command -v codex >/dev/null || { echo '未找到 Codex CLI，尚未配置 MCP' >&2; exit 1; }
  if codex mcp get vst-view >/dev/null 2>&1; then
    echo "保留已有的 vst-view 配置，可用 codex mcp get vst-view 核对命令"
  else
    config="${CODEX_HOME:-$HOME/.codex}/config.toml"
    if [ -f "$config" ]; then
      backup="$(mktemp "$config.before-vst-view.XXXXXX")"
      cat "$config" > "$backup"
      echo "已备份 $backup"
    fi
    codex mcp add vst-view -- "$cli" serve
  fi
fi
