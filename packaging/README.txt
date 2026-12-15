VST View  1.0.0       原生 VST3 界面查看器 · MCP 与命令行
──────────────────────────────────────────────────

适用于 Apple 芯片 Mac，macOS 14.4 及以上。请在已登录的图形桌面使用。
安装和运行工具无需联网，无需安装 Python、Node、Homebrew 或开发工具。
请自备支持 arm64 的正版 VST3 插件。插件本身可能另需授权或联网。
查看插件初始界面可以不装 REAPER。实时读取工程才需要打开 REAPER。

一  选择一种安装方式

拿到 .mcpb
    如果客户端支持导入 MCPB 二进制扩展，直接导入文件，检查权限后启用。
    导入后可以请助手「用 vst-view 列出已安装的 VST3」。
    这种方式由客户端管理，不会安装全局命令。如需命令行，请用 ZIP 版。
    同一客户端只需配置一份服务。

拿到 .zip
    解压后双击 Install.command，输入 1 接入 Codex，输入 2 使用其他客户端。
    安装到个人目录，无需管理员权限。选择 1 时会尝试调用 Codex CLI，
    先备份原有的 config.toml，发现同名服务则保留原配置。
    如果没有 Codex CLI，安装窗口会给出手动填写的命令和参数。
    安装完成后，重新载入客户端的 MCP 服务或打开新会话即可使用。
    也可以在解压目录执行 /bin/sh Install.command --cli 或 --codex。
    不想安装时，可直接在解压目录执行 ./server/vst-view plugins。

其他 stdio 客户端
    选择 2 后，配置示例在 ~/.local/share/mcp/vst-view/mcp-config.json。
    把其中的 vst-view 条目合并进客户端配置，保留其他已有服务。
    图形设置中，命令填 ~/.local/bin/vst-view 对应的完整绝对路径，
    启动参数单独填 serve。客户端需支持接收 MCP 图片内容。

二  可以这样提问

    用 vst-view 列出我的 VST3，再看 Pro-Q 4 的默认界面。
    看一下 REAPER 当前工程都有哪些轨道用了 VST3。
    给我看 main 轨第一格 EQ 在 10 秒和 30 秒的两张图。
    帮我看一下 master 的第 2 格效果器。只读，不改参数。

    上面是示例，请换成自己的插件名、轨道名和时间。
    找不到插件时先列出已安装的名称。查不到轨道时先列插槽。

三  命令行

    在终端运行以下命令，首行只对当前终端生效。

    export PATH="$HOME/.local/bin:$PATH"
    vst-view --version
    vst-view plugins
    vst-view show --plugin "Pro-Q 4"
    vst-view fx
    vst-view show main --at 10.5
    vst-view show master --fx 2 -o limiter.png
    vst-view show main --project "/path/to/song.rpp" -o main.png
    vst-view show main --inline iterm
    vst-view show --help

    交互终端默认用「预览」打开。-o 指定图片文件，默认不覆盖。
    --inline 可选 iterm 或 kitty，仅适用于支持相应图像协议的终端。
    默认缓存放在 ~/Library/Caches/vst-view/，可随时清理。
    插件绘制慢时可试 --wait-ms 2200 。MCP 对应参数是 wait_ms。

四  工具与范围

    vst_list_plugins    {"query":"Pro-Q"}
    vst_list_fx         {} 或 {"project":"/path/to/song.rpp"}
    vst_render          {"plugin":"Pro-Q 4"}
                        {"track":"main","fx":1,"at":10.5}
                        {"track":"master","fx":2,"project":"/path/to/song.rpp"}

    返回 PNG 及元数据。工程模式下，轨号与 FX 插槽从 1 开始计数，
    其他格式的效果器也占插槽。仅支持轨道与总输出顶层的 VST3。
    查看当前工程请只运行一个 REAPER，默认路径为 /Applications/REAPER.app。
    工具会向 REAPER 投递临时只读脚本。不会播放、移动播放头或写入工程。
    at 是从工程零点计的秒数，只对打开中的工程有效，按启用的、可映射到
    VST3 参数的自动化包络取值。离线 RPP 只读取上次保存的状态。
    支持查看 EQ 总曲线及设置的动态范围。没有音频输入，无法反映播放时
    的频谱、真实压缩量、瞬时动态衰减和侧链触发情况。

五  信任与隐私

    工具在独立进程中运行插件原生代码，只获取这个进程的插件窗口。
    桌面上可能短暂出现它的窗口。独立进程没有安全沙箱，只加载可信插件
    和工程。工具不主动上传内容，MCP 客户端会收到请求的图片、插件名称
    与工程相关信息，如轨道名。请留意客户端是否会将内容发送到云端。
    安装包未使用 Apple Developer ID 签名，也没有经过 Apple 公证。
    如 macOS 拦截，请先核对来源和分享者提供的 SHA-256。无需关闭系统保护。
    源码与更新 https://github.com/TLBtianhu/vst-view
    VST View 使用 MIT 许可证，详见 LICENSE。第三方许可见 THIRD-PARTY-NOTICES.txt。

六  移除

    MCPB 版在客户端的扩展管理里移除即可。
    ZIP 版如已注册 Codex 服务，先确认服务指向本工具，再运行
    codex mcp remove vst-view 。其他客户端只移除对应的服务条目。
    随后移除 ~/.local/bin/vst-view 链接，以及带有 .vst-view-standalone
    标记的 ~/.local/share/mcp/vst-view 目录。预览缓存可选清除。
    卸载不涉及 REAPER 工程、音频或任何 VST3 插件。
