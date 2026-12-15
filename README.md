<p align="center"><img alt="VST View" width="94" src="packaging/icon.svg"></p>
<h1 align="center">VST View</h1>
<p align="center">从命令行和 MCP 查看 VST3 插件的原生界面</p>
<p align="center"><a href="https://github.com/TLBtianhu/vst-view/releases/latest">下载最新版</a> · <a href="packaging/README.txt">使用手册</a> · <a href="#english">English</a> · <a href="LICENSE">MIT</a></p>

想看一条人声轨叠了十几个频段之后的 EQ 总曲线，或者对比主歌和副歌的自动化？VST View 在一个独立进程中加载本机插件，恢复 REAPER 的设置，让插件自己画出界面，再把 PNG 发给终端或 MCP 客户端。无需移动播放头，也不用在工程里来回打开插件窗口。

```sh
vst-view fx                         # 列出当前工程的 VST3 插槽
vst-view show main --at 12.5        # 查看 main 轨在第 12.5 秒的第一格效果器
vst-view show main --at 30          # 在「预览」里并排比较
vst-view show master --fx 2 -o limiter.png
```

## 安装

支持 **Apple 芯片 Mac，macOS 14.4 及以上**。需要已登录的图形桌面和本机可用的 arm64 VST3 插件。发行版内置运行时，可以离线安装。请从 [Releases](https://github.com/TLBtianhu/vst-view/releases/latest) 选择一种安装方式。

| 使用场景 | 下载与操作 |
| --- | --- |
| Codex、命令行或其他 stdio 客户端 | 下载文件名以 `macos-arm64.zip` 结尾的安装包，解压并双击 `Install.command`。选 `1` 接入 Codex，选 `2` 仅安装工具并生成客户端配置。 |
| 支持二进制 MCPB 扩展的客户端 | 导入 `.mcpb` 文件。这个版本由客户端管理，不安装全局命令。 |
| 自行编译 | 按下方[源码构建](#源码构建)操作。GitHub 自动生成的 Source code 压缩包只包含源码。 |

发布包使用本地临时签名，未经 Apple Developer ID 签名或公证。请核对来源及发行页的 `SHA256SUMS.txt`。安装程序无需管理员权限。若终端找不到命令，可用 `"$HOME/.local/bin/vst-view" --help`，或把 `~/.local/bin` 加入 PATH。

## 查看插件

```sh
vst-view plugins                     # 只扫描名称，不加载插件
vst-view show --plugin "Pro-Q 4"     # 查看本机插件的初始界面
vst-view fx --project "/path/to/song.rpp"
vst-view show main --project "/path/to/song.rpp" -o saved.png
vst-view show 5 --fx 1 --inline iterm
vst-view show main --json --no-open
```

- **插件初始状态**和**已保存的 RPP** 都不需要打开 REAPER。RPP 模式只读取磁盘中的保存状态。
- **当前工程**需要运行一个安装在 `/Applications/REAPER.app` 的 REAPER。工具投递临时只读脚本，取得插件状态。`--at` 按工程零点起算的秒数读取已启用、可映射到 VST3 参数的包络，应用到临时实例。
- 轨号与插槽均从 1 开始。其他格式的插件也占插槽。支持轨道及总输出的顶层 VST3，暂不展开容器、输入链或 Take FX。
- 交互终端默认用「预览」打开图片。`--inline iterm` 和 `--inline kitty` 支持对应的终端图像协议。`-o -` 可把二进制 PNG 送入管道。

## 接入 MCP

本地 stdio 命令为 `vst-view serve`。ZIP 版安装后可在 `~/.local/share/mcp/vst-view/mcp-config.json` 找到带完整路径的配置。合并 `vst-view` 这一项，保留其他客户端配置。

| 工具 | 请求示例 |
| --- | --- |
| `vst_list_plugins` | `{"query":"Pro-Q"}` |
| `vst_list_fx` | `{}` 或 `{"project":"/path/to/song.rpp"}` |
| `vst_render` | `{"plugin":"Pro-Q 4"}` 或 `{"track":"main","fx":1,"at":12.5}` |

`vst_render` 返回 `image/png` 内容块和 JSON 元数据。`source` 区分初始、已保存和实时工程状态，`stateRestored` 表示是否已恢复状态，`overrides` 是已回读核对的自动化参数数量。插件绘制较慢时可以指定 `wait_ms`，默认 900 毫秒。

## 范围与隐私

能看到 EQ 总曲线、旋钮位置、动态处理的设定范围。工具不运行音频处理，因此没有实时频谱、侧链触发或实际增益衰减读数。

插件只在本机独立进程内加载。渲染器只采集自己的编辑器窗口，窗口可能短暂可见。独立进程不提供安全沙箱，请只打开可信工程与插件。MCP 客户端会收到请求的图片、插件名及相关轨道信息，使用云端模型前请留意工程保密要求。

## 源码构建

需要 Xcode 命令行工具、支持目标系统的 macOS SDK 和 uv。

```sh
uv venv --python 3.12 .venv
uv pip sync --python .venv/bin/python requirements.lock
make test
.venv/bin/python cli.py plugins
./install.sh                 # 安装源码版
# ./install.sh --codex       # 可选，同时注册 Codex MCP
```

[打包说明](packaging/BUILD.md)介绍了如何构建独立的 ZIP 和 MCPB。`reaper.py` 与 `read_fx.lua` 读取工程，`native/` 负责 VST3 宿主和窗口渲染，`view.py` 为 CLI 与 MCP 提供共用接口。

项目代码使用 [MIT 许可证](LICENSE)。Steinberg 的 [VST 3 接口头文件](vendor/README.md)保留其原始许可。发行包附有第三方许可声明，不包含任何商业插件或授权文件。

## English

VST View is a local MCP server and CLI that renders native VST3 editors as PNG images. Inspect an installed plug-in, recall an instance from a saved REAPER project, or sample supported automation envelopes in the active project without moving the playhead. No audio is processed, so live meters and analyzer traces are unavailable.

[Download a release](https://github.com/TLBtianhu/vst-view/releases/latest) for Apple Silicon and macOS 14.4 or later. Import the MCPB in a compatible client, or unzip the installer and run `/bin/sh Install.command --cli`. Use `--codex` instead to register the server with Codex. The stdio command is `~/.local/bin/vst-view serve`. Supply the absolute executable path in your client. The builds are ad hoc signed and not notarized. Only load trusted plug-ins and projects. Your MCP client receives the requested screenshots and related metadata.
