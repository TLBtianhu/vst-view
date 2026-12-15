# 生成 VST View 离线分享包

成品位于上一级的 `dist/`。给 Codex 或终端用户发 ZIP，支持导入二进制 MCPB 的客户端可直接使用 .mcpb。两个包使用同一个可执行文件。首次使用的说明是 [README.txt](README.txt)。

## 在 Apple 芯片 Mac 上重建

需要可编译 macOS 14.4 目标的 Xcode 命令行工具、uv、Node.js 和 npm。只有构建端需要这套环境。请从 vst-view 源码根目录执行。

```sh
set -e
tmp="$(mktemp -d -t vst-view-share)"
uv venv --python 3.12 "$tmp/env"
py="$tmp/env/bin/python"
uv pip install --python "$py" -r requirements.lock pyinstaller==6.22.3
npm install --prefix "$tmp/mcpbcli" --ignore-scripts --no-fund --no-audit @anthropic-ai/mcpb@2.1.2
make -B
"$py" -m unittest discover -s tests -v
PYTHON="$py" ./packaging/freeze.sh "$tmp"
MCPB="$tmp/mcpbcli/node_modules/.bin/mcpb" "$py" packaging/release.py "$tmp/bin/vst-view"
(cd dist && shasum -a 256 -c SHA256SUMS.txt)
```

版本号在 `view.VERSION`、`packaging/manifest.json` 和安装说明中维护。打包前核对这三处。架构切换时要重新编译宿主和 Python 运行时。发布工具只复制清单内的资源，不递归归档工作区。不要向收件人发送开发目录、临时目录或示例工程。

- [MCPB 清单规范](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md)中的二进制模式用于启动同一份程序，参数为 `serve`。
- 打包过程会检查压缩后的 Python 模块，防止构建路径泄漏。将 uv 安装的 Python 构建前缀换为通用目录时，只处理临时副本。
- 桌面客户端能否直接安装取决于其对本地、二进制、未公证扩展的支持。当前文件使用本地临时签名，不含 Apple Developer ID 或 Apple 公证。
- 验收时在临时 HOME、CODEX_HOME 中测试 ZIP 安装，检查原有同名命令不被替换。使用 MCPB CLI 解包扩展，以清单指定的命令和参数启动服务，分别测试默认插件、已保存的工程和当前工程。实时读取要使用真实的 REAPER 运行用户环境。
- 仅在本机可信插件上运行 `tests/smoke_mcp.py`。将待测程序目录放在 PATH 最前面，测试结果保存在临时目录。
