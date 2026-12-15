"""Explicit opt-in rendering test for the installed server. Only test trusted FX."""

import argparse
import asyncio
import base64
import hashlib
from pathlib import Path
import shutil
import struct
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def smoke(session, args):
    await session.initialize()
    tools = await session.list_tools()
    assert {t.name for t in tools.tools} == {"vst_list_plugins", "vst_list_fx", "vst_render"}

    async def call(name, params):
        result = await session.call_tool(name, params)
        if result.isError:
            raise RuntimeError(str(result.content[0])[:300])
        return result

    async def render(file, source, **params):
        response = await call("vst_render", params)
        img = response.content[0]
        meta = response.structuredContent
        assert img.type == "image" and img.mimeType == "image/png"
        data = base64.b64decode(img.data, validate=True)
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[-8:-4] == b"IEND"
        assert struct.unpack(">II", data[16:24]) == (meta["width"], meta["height"])
        assert meta["source"] == source and meta["stateRestored"] == (source != "default")
        assert not {"controller", "component", "params"}.intersection(meta)
        if "at" in params:
            assert meta["at"] == params["at"] and meta["overrides"] > 0
        with (args.out / (file + ".png")).open("xb") as f:
            f.write(data)
        digest = hashlib.sha256(data).hexdigest()
        print(
            file,
            meta["className"],
            meta["width"],
            meta["height"],
            meta["overrides"],
            digest[:12],
            flush=True,
        )
        return digest

    plugins = (await call("vst_list_plugins", {})).structuredContent["plugins"]
    print(len(plugins), "installed bundles")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.plugin:
        await render("default", "default", plugin=args.plugin)
    if args.project:
        project = str(args.project.resolve())
        saved = (await call("vst_list_fx", dict(project=project))).structuredContent["fx"]
        print(len(saved), "saved instances")
        await render("saved", "rpp", project=project, track=args.track, fx=args.fx)
    if args.live:
        live = (await call("vst_list_fx", {})).structuredContent["fx"]
        print(len(live), "live instances")
        bad = await session.call_tool("vst_render", dict(track=args.track, fx=999999))
        assert bad.isError and all(c.type != "image" for c in bad.content)
        if args.all:
            for row in live:
                await render(
                    f"track-{row['track']}-fx-{row['fx']}", "live", track=row["track"], fx=row["fx"]
                )
        else:
            await render("live", "live", track=args.track, fx=args.fx)
        digests = [
            await render(f"at-{t}", "live", track=args.track, fx=args.fx, at=t) for t in args.at
        ]
        if len(digests) > 1:
            assert len(set(digests)) > 1, "Expected different images for automated sections"


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--plugin")
    p.add_argument("--project", type=Path)
    p.add_argument("--track", default="main")
    p.add_argument("--fx", type=int, default=1)
    p.add_argument("--live", action="store_true")
    p.add_argument(
        "--all",
        action="store_true",
        help="Load every VST3 in the active project. Use only with trusted plugins.",
    )
    p.add_argument(
        "--at",
        type=float,
        nargs="+",
        default=[],
        help="Time(s) with known active automation and different settings",
    )
    a = p.parse_args()
    if (a.at or a.all) and not a.live:
        p.error("--at and --all require --live")
    server = StdioServerParameters(command=shutil.which("vst-view"), args=["serve"])
    async with stdio_client(server) as pipes:
        async with ClientSession(*pipes) as session:
            await smoke(session, a)


if __name__ == "__main__":
    asyncio.run(main())
