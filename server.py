"""Standalone VST editor viewer over MCP stdio."""

import asyncio
import base64
import json
import logging
import re
import sys
from pathlib import Path

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

import view


server = Server("vst-view", version=view.VERSION)
# Serialize access to the renderer and REAPER for concurrent calls.
operation = asyncio.Lock()
PROJECT = {
    "type": "string",
    "minLength": 1,
    "description": "Path to an existing .rpp file. Omit to use the active REAPER project.",
}


def tool(name, description, **properties):
    return types.Tool(
        name=name,
        description=description,
        inputSchema={"type": "object", "properties": properties, "additionalProperties": False},
    )


@server.list_tools()
async def list_tools():
    return [
        tool(
            "vst_list_plugins",
            "List locally installed plug-ins. Render only plug-ins you trust.",
            query={"type": "string", "default": ""},
        ),
        tool(
            "vst_list_fx",
            "List project effects. Track numbers and FX slots start at 1.",
            project=PROJECT,
        ),
        tool(
            "vst_render",
            "Return a static editor PNG and metadata for a trusted, locally installed "
            "plug-in. No audio playback or live spectrum. Use plugin for defaults or track "
            "with optional fx for the active REAPER project. Add project to read saved state.",
            plugin={"type": "string", "description": "Installed plug-in name, no path."},
            track={
                "type": "string",
                "description": "1-based track number as text, name, or master.",
            },
            fx={
                "type": "integer",
                "minimum": 1,
                "description": "Track mode only. 1-based absolute FX slot. Omit to use slot 1.",
            },
            project=PROJECT,
            at={
                "type": "number",
                "minimum": 0,
                "maximum": 86400,
                "description": "Time in seconds for an active REAPER track. Omit plugin and project.",
            },
            wait_ms={"type": "integer", "minimum": 0, "maximum": 10000, "default": 900},
        ),
    ]


def validate_render(args):
    if ("plugin" in args) == ("track" in args):
        raise ValueError("Specify exactly one of plugin or track.")
    if "at" in args:
        if "plugin" in args or "project" in args:
            raise ValueError("at requires a track in the active REAPER project.")
        args["at"] = float(args["at"])
        if not 0 <= args["at"] <= 86400:
            raise ValueError("at must be between 0 and 86400 seconds.")
    if "plugin" in args:
        name = args["plugin"].strip()
        if name in ("", ".", "..") or "/" in name or "\\" in name:
            raise ValueError("Use an installed plug-in name without a path.")
        if "project" in args or "fx" in args:
            raise ValueError("project and fx require track.")
        args["plugin"] = name
    else:
        track = args["track"].strip()
        if not track or (re.fullmatch(r"[+-]?\d+", track) and int(track) < 1):
            raise ValueError("Use a track name, master, or a track number starting at 1.")
        args["track"] = track
    # JSON Schema also accepts whole-valued floats for integer fields.
    for key in ("fx", "wait_ms"):
        if key in args:
            args[key] = int(args[key])


def dispatch(name, args):
    if any(isinstance(v, str) and "\0" in v for v in args.values()):
        raise ValueError("NUL characters are not allowed.")
    if name == "vst_list_plugins":
        return {"plugins": view.list_plugins(**args)}
    if name == "vst_render":
        validate_render(args)
    elif name != "vst_list_fx":
        raise ValueError("Unknown tool.")
    if "project" in args:
        path = Path(args["project"]).expanduser()
        resolved = path.resolve()
        if (
            path.suffix.lower() != ".rpp"
            or resolved.suffix.lower() != ".rpp"
            or not resolved.is_file()
        ):
            raise ValueError("project must point to an existing .rpp file.")
        args["project"] = str(resolved)
    if name == "vst_list_fx":
        return {"fx": view.list_fx(**args)}

    png, metadata = view.render(**args)
    return types.CallToolResult(
        content=[
            types.ImageContent(
                type="image", mimeType="image/png", data=base64.b64encode(png).decode("ascii")
            ),
            types.TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False)),
        ],
        structuredContent=metadata,
    )


@server.call_tool()
async def call_tool(name, arguments):
    async with operation:
        return await anyio.to_thread.run_sync(dispatch, name, arguments)


async def main():
    # Avoid double-wrapping the file descriptors. The frozen bootloader flushes
    # the original stdout after the server returns, so it must still be open.
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    async with stdio_server(
        stdin=anyio.wrap_file(sys.stdin), stdout=anyio.wrap_file(sys.stdout)
    ) as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
