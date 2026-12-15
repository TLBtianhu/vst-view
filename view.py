"""Shared, non-interactive VST3 render path for CLI and MCP."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from typing import Iterator
import unicodedata

import reaper

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parent
RENDERER = ROOT / "build/vst-render"
FOLDERS = (Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3")
MAX_PNG = 24 * 1024 * 1024


def _key(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


def _bundles() -> Iterator[Path]:
    # Never load code to enumerate it. In particular, skip nested bundle contents.
    for folder in FOLDERS:
        if not folder.is_dir():
            continue
        root = folder.resolve()

        def walk(directory):
            for p in directory.iterdir():
                if p.is_symlink() or not p.is_dir() or p.name.startswith("."):
                    continue
                if p.suffix.lower() == ".vst3":
                    if (p / "Contents/Info.plist").is_file() and p.resolve().is_relative_to(root):
                        yield p
                else:
                    yield from walk(p)

        yield from walk(root)


def list_plugins(query=""):
    return sorted((p.name for p in _bundles() if _key(query) in _key(p.name)), key=_key)


def _installed(name: str, *, exact=False) -> Path:
    # The RPP names a plug-in; it never supplies an executable path.
    if not name or any(c in name for c in "/\\\x00") or name in (".", ".."):
        raise ValueError("Use an installed VST3 bundle name, without directory components.")
    key = _key(name.strip()).removesuffix(".vst3")
    if not key:
        raise ValueError("Missing VST3 name.")
    plugins = list(_bundles())
    found = [p for p in plugins if _key(p.stem) == key]
    if not found and not exact:
        found = [p for p in plugins if key in _key(p.stem)]
    if not found:
        raise ValueError(f"No installed VST3 matching {name!r}. Check 'vst-view plugins'.")
    if len(found) > 1:
        raise ValueError(
            "Ambiguous plug-in name. Use an exact, unique bundle name: "
            + ", ".join(p.name for p in found[:8])
        )
    return found[0]


def _project(path):
    if path is None:
        return None
    p = Path(path).expanduser().resolve(strict=True)
    if p.suffix.lower() != ".rpp" or not p.is_file():
        raise ValueError("Expected an existing .rpp file")
    return p


def list_fx(project=None):
    return reaper.list_fx(_project(project))


def _run(request: dict, plugin: Path, wait_ms: int):
    if not RENDERER.is_file():
        raise RuntimeError("Missing native renderer. Run make in the vst-view source directory.")
    with tempfile.TemporaryDirectory(prefix="vst-editor-") as tmp:
        out = Path(tmp) / "editor.png"
        data = json.dumps(
            {**request, "path": str(plugin), "wait_ms": wait_ms},
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf8")
        try:
            # Do not pass plug-in log output through the MCP stdio channel.
            # Keep incidental credentials of an MCP or shell client out of the plug-in.
            env = {
                k: os.environ[k]
                for k in (
                    "HOME",
                    "USER",
                    "LOGNAME",
                    "LANG",
                    "LC_ALL",
                    "TMPDIR",
                    "__CF_USER_TEXT_ENCODING",
                )
                if k in os.environ
            }
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            res = subprocess.run(
                [str(RENDERER), str(out)],
                input=data,
                cwd=tmp,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=12 + wait_ms / 1000,
            )
        except subprocess.TimeoutExpired as err:
            raise RuntimeError(
                f"{plugin.name} timed out. Check for a licence dialog or slow editor."
            ) from err
        meta_path = Path(str(out) + ".json")
        if not meta_path.is_file():
            raise RuntimeError(
                f"{plugin.name} editor process exited ({res.returncode}) without a result"
            )
        meta = json.loads(meta_path.read_text())
        if meta.get("error") or res.returncode:
            raise RuntimeError(f"{plugin.name}: {meta.get('error', 'renderer failed')}")
        if request.get("classId") and (
            not meta.get("stateRestored") or meta.get("classId") != request["classId"]
        ):
            raise RuntimeError("Requested project instance could not be restored")
        if out.stat().st_size > MAX_PNG:
            raise RuntimeError("Rendered PNG exceeds 24 MiB")
        png = out.read_bytes()
        if (
            png[:8] != b"\x89PNG\r\n\x1a\n"
            or png[12:16] != b"IHDR"
            or png[-8:-4] != b"IEND"
            or struct.unpack(">II", png[16:24]) != (meta["width"], meta["height"])
        ):
            raise RuntimeError("Invalid PNG returned by editor")
        return png, meta


def render(plugin=None, track=None, fx=1, project=None, wait_ms=900, at=None):
    if type(wait_ms) is not int or not 0 <= wait_ms <= 10000:
        raise ValueError("wait_ms must be 0–10000 ms")
    if (plugin is None) == (track is None):
        raise ValueError("Supply either a plug-in name or a REAPER track.")
    if at is not None and (
        project is not None or plugin is not None or not math.isfinite(at) or not 0 <= at <= 86400
    ):
        raise ValueError("at requires live REAPER and a time in 0–86400 seconds")
    if plugin is not None:
        if project is not None or fx != 1:
            raise ValueError("Project and FX slot require a REAPER track")
        path = _installed(plugin)
        meta = {"source": "default", "bundle": path.name}
        state = {}
    else:
        kwargs = {"at": at} if at is not None else {}
        row = reaper.read_fx(track, fx, _project(project), **kwargs)
        path = _installed(row["bundle"], exact=True)
        state = {k: row.pop(k) for k in ("component", "controller", "params") if k in row}
        state["classId"] = row["classId"]
        meta = {**row, "source": "rpp" if project is not None else "live"}
        if at is not None:
            meta["at"] = at
    png, details = _run(state, path, wait_ms)
    return png, {**meta, **details, "audioProcessing": False}


def local_bundle(path, wait_ms):
    """Explicitly supplied local executable. Only available from the local CLI."""
    p = Path(path).expanduser().resolve(strict=True)
    if p.suffix.lower() != ".vst3" or not (p / "Contents/Info.plist").is_file():
        raise ValueError("Expected a macOS .vst3 bundle")
    if not 0 <= wait_ms <= 10000:
        raise ValueError("wait_ms must be 0–10000 ms")
    png, details = _run({}, p, wait_ms)
    return png, {**details, "bundle": p.name, "source": "default", "audioProcessing": False}
