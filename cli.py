"""CLI for viewing native VST3 editors and REAPER FX."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import view


def parser():
    p = argparse.ArgumentParser(prog="vst-view", description="查看 VST3 原生界面 · macOS")
    p.add_argument("--version", action="version", version=f"vst-view {view.VERSION}")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("serve", help="用标准输入输出运行 MCP 服务")
    plugins = sub.add_parser("plugins", help="列出已安装插件，可按名称筛选")
    plugins.add_argument("query", nargs="?", default="")
    fx = sub.add_parser("fx", help="列出 REAPER 顶层 VST3 轨道和插槽")
    show = sub.add_parser("show", help="显示界面，或用 -o 写入 PNG")
    for cmd in (plugins, fx, show):
        cmd.add_argument("--json", action="store_true", help="以 JSON 输出结果或图片元数据")
    for cmd in (show, fx):
        cmd.add_argument("--project", type=Path, help="读取指定 .rpp，省略时读取当前 REAPER")
    show.add_argument("track", nargs="?", help="轨道名、从 1 开始的轨号、master")
    show.add_argument("--fx", type=int, help="从 1 开始，包含其它格式的插槽，默认 1")
    show.add_argument("--at", type=float, help="实时工程的自动化取值时间，单位为秒，不移动播放头")
    show.add_argument("--plugin", help="按已安装名称打开默认界面，不读工程")
    show.add_argument("--bundle", type=Path, help="加载本机指定 .vst3 路径，仅对可信插件使用")
    show.add_argument("--wait-ms", type=int, default=900, help="等待编辑器绘制，默认 900 毫秒")
    show.add_argument("-o", "--output", help="输出 .png，- 表示原始 PNG 字节流")
    show.add_argument("--force", action="store_true", help="允许覆盖指定 PNG")
    mode = show.add_mutually_exclusive_group()
    mode.add_argument("--open", action="store_true", help="用 macOS 预览打开")
    mode.add_argument("--inline", choices=("iterm", "kitty"), help="使用对应终端图像协议")
    mode.add_argument("--no-open", action="store_true", help="仅打印文件路径")
    return p


def inline(png, mode):
    msg = base64.b64encode(png)
    if mode == "iterm":
        sys.stdout.buffer.write(b"\x1b]1337;File=inline=1;width=auto:" + msg + b"\x07\n")
    else:
        for i in range(0, len(msg), 4096):
            opts = b"a=T,f=100,q=2," if i == 0 else b""
            more = b"1" if i + 4096 < len(msg) else b"0"
            sys.stdout.buffer.write(
                b"\x1b_G" + opts + b"m=" + more + b";" + msg[i : i + 4096] + b"\x1b\\"
            )
        sys.stdout.buffer.write(b"\n")


def save(png, path, force):
    if path is None:
        folder = Path.home() / "Library/Caches/vst-view"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Keep two different automation snapshots open side by side in Preview.
        key = hashlib.sha256(png).hexdigest()[:20]
        path = folder / f"preview-{key}.png"
        force = True
    if path.suffix.lower() != ".png":
        raise ValueError("输出必须使用 .png 扩展名")
    if not force:
        with path.open("xb") as handle:
            handle.write(png)
    else:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            try:
                handle.write(png)
                handle.flush()
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
    return path.absolute()


def main():
    p = parser()
    a = p.parse_args()
    if a.action == "serve":
        import asyncio
        import server
        import logging

        logging.disable(logging.CRITICAL)
        asyncio.run(server.main())
        return
    if a.action == "plugins":
        rows = view.list_plugins(a.query)
        print(json.dumps(rows, ensure_ascii=False) if a.json else "\n".join(rows))
        return
    if a.action == "fx":
        rows = view.list_fx(a.project)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for r in rows:
                print(f"{r['track']:>6}  {r['name']}  ·  FX {r['fx']}  ·  {r['plugin']}")
        return
    if sum(s is not None for s in (a.track, a.plugin, a.bundle)) != 1:
        p.error("选择一条轨道，或使用 --plugin 或 --bundle")
    if a.track is None and (a.fx is not None or a.project is not None or a.at is not None):
        p.error("--fx、--project、--at 需要指定轨道")
    if a.output == "-" and (a.json or a.open or a.inline or sys.stdout.isatty()):
        p.error("-o - 仅用于二进制管道")
    if a.inline and a.json:
        p.error("--inline 和 --json 不能同时使用")
    out = Path(a.output).expanduser() if a.output and a.output != "-" else None
    if out and out.exists() and not a.force:
        p.error("目标文件已存在。指定其他文件名或使用 --force")
    if a.bundle:
        data, meta = view.local_bundle(a.bundle, a.wait_ms)
    else:
        data, meta = view.render(
            plugin=a.plugin,
            track=a.track,
            fx=1 if a.fx is None else a.fx,
            project=a.project,
            wait_ms=a.wait_ms,
            at=a.at,
        )
    if a.output == "-":
        sys.stdout.buffer.write(data)
        return
    if a.inline:
        inline(data, a.inline)
        if out is None:
            return
    path = save(data, out, a.force)
    print(json.dumps({**meta, "path": str(path)}, ensure_ascii=False) if a.json else path)
    if a.open or (sys.stdout.isatty() and not (out or a.no_open or a.inline or a.json)):
        subprocess.run(["/usr/bin/open", "-a", "Preview", str(path)], check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print("vst-view:", exc, file=sys.stderr)
        sys.exit(1)
