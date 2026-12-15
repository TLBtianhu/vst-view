#!/bin/sh
# Install only the self-contained edition, never replace a development install.
set -eu
umask 077
cd "$(dirname "$0")"
mode="${1:-}"
if [ -z "$mode" ] && [ -t 0 ]; then
  trap 'printf "\n按回车关闭窗口。"; read -r end || true' EXIT
  printf '\nVST View  ·  macOS arm64\n\n  1   安装并接入 Codex\n  2   安装命令行工具，为其他 MCP 客户端生成配置\n  0   取消\n\n请选择 [1/2/0]  '
  read -r choice
  case "$choice" in 1) mode=--codex;; 2) mode=--cli;; *) exit 0;; esac
fi
case "$mode" in --codex|--cli) ;; *) echo '用法  /bin/sh Install.command --cli 或 --codex' >&2; exit 2;; esac
fail(){ printf '\n%s\n' "$*" >&2; exit 1; }
[ "$(/usr/bin/uname -s)" = Darwin ] && [ "$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ] ||
  fail "需要使用 Apple 芯片的 Mac。"
os=$(/usr/bin/sw_vers -productVersion)
major=${os%%.*}
minor=${os#*.}
if [ "$major" -lt 14 ] || { [ "$major" -eq 14 ] && [ "${minor%%.*}" -lt 4 ]; }; then
  fail "需要 macOS 14.4 或更新系统。"
fi
[ -n "${HOME:-}" ] && [ "$HOME" != / ] && [ "$(/usr/bin/id -u)" -ne 0 ] ||
  fail "请以自己的普通账户运行，不要使用 sudo。"
dest="$HOME/.local/share/mcp/vst-view"
cli="$HOME/.local/bin/vst-view"
if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -f "$dest/.vst-view-standalone" ]; }; then
  fail "已有其他版本占用 $dest，本次没有覆盖。"
fi
if { [ -e "$cli" ] || [ -L "$cli" ]; } && [ "$(/usr/bin/readlink "$cli" || :)" != "$dest/vst-view" ]; then
  fail "已有命令占用 $cli，本次没有覆盖。"
fi
/usr/bin/shasum -a 256 -c SHA256SUMS.txt >/dev/null || fail "文件校验失败，请向分享者重新索取完整压缩包。"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/mcp"
stage="$(mktemp -d "$HOME/.local/share/mcp/.vst-view-check.XXXXXX")"
cleanup(){ rm -f "$stage/vst-view" "$stage/mcp-config.json"; rmdir "$stage" 2>/dev/null || :; }
trap cleanup EXIT
if [ -z "${1:-}" ] && [ -t 0 ]; then
  trap 'cleanup; printf "\n按回车关闭窗口。"; read -r end || true' EXIT
fi
/usr/bin/install -m 700 server/vst-view "$stage/vst-view"
/usr/bin/codesign --verify --strict "$stage/vst-view" || fail "无法通过程序完整性检查。"
"$stage/vst-view" --version || fail "无法运行独立程序。请核对芯片和系统版本，并检查 macOS 的安全提示。"
"$stage/vst-view" serve </dev/null >/dev/null || fail "MCP 启动测试失败。"
cfg="$stage/mcp-config.json"
/usr/bin/plutil -create xml1 "$cfg"
/usr/bin/plutil -insert mcpServers -json '{"vst-view":{"args":["serve"]}}' "$cfg"
/usr/bin/plutil -insert mcpServers.vst-view.command -string "$cli" "$cfg"
/usr/bin/plutil -convert json -r "$cfg"
mkdir -p "$dest"
touch "$dest/.vst-view-standalone"
mv -f "$stage/vst-view" "$dest/vst-view"
mv -f "$cfg" "$dest/mcp-config.json"
for f in LICENSE README.txt THIRD-PARTY-NOTICES.txt; do /usr/bin/install -m 600 "$f" "$dest/$f"; done
if [ ! -L "$cli" ]; then ln -s "$dest/vst-view" "$cli"; fi
printf '\n已安装 %s\n' "$cli"
printf '可在终端运行  "$HOME/.local/bin/vst-view" plugins\n'
printf '其他客户端的配置示例已生成在 %s/mcp-config.json\n' "$dest"
if [ "$mode" = --cli ]; then
  echo '合并下方的 vst-view 条目即可，请保留客户端内已有的服务。'
  cat "$dest/mcp-config.json"
  echo
  exit 0
fi
codex_bin="$(command -v codex || :)"
if [ -z "$codex_bin" ]; then
  for p in "$HOME/.local/bin/codex" /opt/homebrew/bin/codex /usr/local/bin/codex \
     /Applications/Codex.app/Contents/Resources/codex \
     /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex; do
    if [ -x "$p" ]; then codex_bin="$p"; break; fi
  done
fi
if [ -z "$codex_bin" ]; then
  echo '已安装工具，但没有找到 Codex CLI。可在 Codex 的 MCP 设置中新增本地 stdio 服务。'
  printf '服务名  vst-view\n命令  %s\n参数  serve\n' "$cli"
  exit 0
fi
if "$codex_bin" mcp get vst-view >/dev/null 2>&1; then
  echo '检测到同名的 Codex 服务，已原样保留。请核对以下启动命令。'
  "$codex_bin" mcp get vst-view
  exit 0
fi
config="${CODEX_HOME:-$HOME/.codex}/config.toml"
if [ -f "$config" ]; then
  backup="$(mktemp "$config.before-vst-view.XXXXXX")"
  cat "$config" > "$backup"
  printf '已备份原配置到 %s\n' "$backup"
fi
"$codex_bin" mcp add vst-view -- "$cli" serve
"$codex_bin" mcp get vst-view >/dev/null
echo '已接入 Codex。重新加载 MCP 或打开新会话后，可以说「用 vst-view 列出我的 VST3 插件」。'
