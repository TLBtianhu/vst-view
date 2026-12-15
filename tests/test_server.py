"""Exercise the real SDK client and stdio server without launching a plug-in."""

import base64
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
STUB = (
    """
import base64
VERSION = "1.0.0"

def list_plugins(query=""):
    return [p for p in ["EQ", "Verb"] if query in p]

def list_fx(project=None):
    return [{"track": "歌", "fx": 2, "project": project}]

def render(plugin=None, track=None, fx=1, project=None, wait_ms=900, at=None):
    if plugin == "Broken":
        raise RuntimeError("editor unavailable")
    metadata = dict(locals())
    if at is None:
        del metadata["at"]
    return base64.b64decode(%r), metadata
"""
    % PNG
)


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        script = shutil.copy(ROOT / "server.py", folder)
        (folder / "view.py").write_text(STUB)
        self.project = folder / "工程 1.RPP"
        self.project.touch()
        params = StdioServerParameters(command=sys.executable, args=[script])
        self.stderr = self.enterContext((folder / "stderr").open("w+"))
        async with stdio_client(params, errlog=self.stderr) as streams:
            async with ClientSession(*streams) as self.client:
                info = await self.client.initialize()
                self.assertEqual(info.serverInfo.name, "vst-view")
                await self.check_roundtrip()
                await self.check_rejected_calls()
        self.stderr.seek(0)
        self.assertEqual(self.stderr.read(), "")

    async def check_roundtrip(self):
        tools = await self.client.list_tools()
        self.assertEqual(
            {t.name for t in tools.tools}, {"vst_list_plugins", "vst_list_fx", "vst_render"}
        )
        render = next(t for t in tools.tools if t.name == "vst_render")
        self.assertNotIn("default", render.inputSchema["properties"]["fx"])
        plugins = await self.client.call_tool("vst_list_plugins", {"query": "E"})
        self.assertEqual(plugins.structuredContent, {"plugins": ["EQ"]})
        for project in (None, str(self.project)):
            args = {"project": project} if project else {}
            fx = await self.client.call_tool("vst_list_fx", args)
            self.assertEqual(fx.structuredContent["fx"][0]["project"], project)

        defaults = dict(plugin=None, track=None, project=None, fx=1, wait_ms=900)
        for args in (
            {"plugin": "EQ"},
            {"track": "master"},
            {"track": "1"},
            {"track": "歌", "at": 0},
            {"track": "master", "at": 25.125},
            {"track": "1", "at": 86400},
            {"track": "歌", "project": str(self.project), "fx": 2, "wait_ms": 0},
        ):
            result = await self.client.call_tool("vst_render", args)
            self.assertFalse(result.isError, result)
            image, text = result.content
            self.assertEqual((image.type, image.mimeType), ("image", "image/png"))
            self.assertEqual(base64.b64decode(image.data, validate=True), base64.b64decode(PNG))
            self.assertEqual(json.loads(text.text), defaults | args)
            self.assertEqual(result.structuredContent, defaults | args)

    async def check_rejected_calls(self):
        bad_link = self.project.with_name("link.rpp")
        bad_link.symlink_to(self.project.parent / "view.py")
        for project in (
            bad_link,
            self.project.parent / "view.py",
            self.project.parent / "missing.rpp",
        ):
            result = await self.client.call_tool("vst_list_fx", {"project": str(project)})
            self.assertTrue(result.isError, result)
        for args in (
            {},
            {"track": "1", "plugin": "EQ"},
            {"plugin": "../EQ"},
            {"plugin": r"C:\EQ"},
            {"plugin": "EQ", "fx": 1},
            {"track": 1},
            {"track": "0"},
            {"track": "  "},
            {"track": "歌", "fx": 0},
            {"track": "1", "fx": True},
            {"plugin": "EQ", "wait_ms": 10001},
            {"track": "1", "at": -0.01},
            {"track": "1", "at": 86400.01},
            {"track": "1", "at": "12"},
            {"track": "1", "at": False},
            {"plugin": "EQ", "at": 0},
            {"track": "1", "project": str(self.project), "at": 0},
            {"plugin": "EQ", "output": "file.png"},
            {"plugin": "EQ", "project": str(self.project)},
        ):
            result = await self.client.call_tool("vst_render", args)
            self.assertTrue(result.isError, args)
        result = await self.client.call_tool("vst_render", {"plugin": "Broken"})
        self.assertTrue(result.isError)
        self.assertIn("editor unavailable", result.content[0].text)
