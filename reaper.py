"""Read top-level VST3 slots from a saved RPP or the running REAPER instance."""

from __future__ import annotations

import base64
import math
import os
import re
import struct
import subprocess
import tempfile
import time
from pathlib import Path

_REAPER = "/Applications/REAPER.app/Contents/MacOS/REAPER"
_FIELDS = re.compile(r""""([^"]*)"|'([^']*)'|`([^`]*)`|(\S+)""")
_ID = re.compile(r"\{([0-9A-Fa-f]{32})\}?$")


def _fields(line):
    return ["".join(parts) for parts in _FIELDS.findall(line)]


def _state(data):
    # Each record has a little-endian byte count and flags, then opaque bytes.
    states = {}
    for key in ("component", "controller"):
        if len(data) < 8:
            raise ValueError("Missing or truncated VST3 " + key + " header")
        size = struct.unpack_from("<I", data)[0]
        if size > len(data) - 8:
            raise ValueError("Truncated VST3 " + key + " state")
        states[key] = base64.b64encode(data[8 : 8 + size]).decode("ascii")
        data = data[8 + size :]
    if data:
        raise ValueError("Unsupported trailing data in VST3 state")
    return states


def _unwrap(lines):
    # REAPER independently encodes each base64 line. The routing header can
    # span several lines. Both pin tables contain a uint32 count and u64 masks.
    data = b"".join(base64.b64decode(line, validate=True) for line in lines)
    try:
        if struct.unpack_from("<I", data, 4)[0] != 0xFEED5EEE:
            raise ValueError("Unsupported REAPER VST routing header")
        offset = 8
        for _ in range(2):
            offset += 4 + 8 * struct.unpack_from("<I", data, offset)[0]
        size = struct.unpack_from("<I", data, offset)[0]
    except struct.error as exc:
        raise ValueError("Truncated REAPER VST routing header") from exc
    offset += 12
    if offset + size > len(data):
        raise ValueError("Truncated REAPER VST payload")
    # The remaining bytes are REAPER metadata, e.g. the preset label.
    return _state(data[offset : offset + size])


def _entry(key, name, slot, plugin, path, ident):
    match = _ID.search(ident)
    if not match:
        raise ValueError("Missing VST3 class ID for " + plugin)
    return dict(
        track=key,
        name=name,
        fx=slot,
        plugin=plugin,
        bundle=path.replace("\\", "/").split("/")[-1],
        classId=match[1].upper(),
    )


def _offline(project, slot):
    names = {"master": "MASTER"}
    rows = []
    stack = []
    track = 0
    root_seen = False
    body = None
    with Path(project).expanduser().open(encoding="utf-8-sig", errors="replace") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            if not stack:
                if root_seen or line.split(None, 1)[0] != "<REAPER_PROJECT":
                    raise ValueError("Expected a REAPER project")
                root_seen = True
            if line == ">":
                if not stack:
                    raise ValueError("Unbalanced RPP chunk")
                if stack.pop() == "VST":
                    body = None
                continue
            if body is not None:
                body.append(line)
                continue
            token = line.split(None, 1)[0]
            if stack == ["REAPER_PROJECT"] and token == "<TRACK":
                track += 1
                key = str(track)
                names[key] = "Track " + key
            elif stack == ["REAPER_PROJECT", "TRACK"] and token == "NAME":
                fields = _fields(line)
                if len(fields) > 1 and fields[1]:
                    names[key] = fields[1]
            elif (stack == ["REAPER_PROJECT"] and token == "<MASTERFXLIST") or (
                stack == ["REAPER_PROJECT", "TRACK"] and token == "<FXCHAIN"
            ):
                key = "master" if token == "<MASTERFXLIST" else str(track)
                index = 0
            elif stack in (
                ["REAPER_PROJECT", "MASTERFXLIST"],
                ["REAPER_PROJECT", "TRACK", "FXCHAIN"],
            ):
                if token == "BYPASS":
                    index += 1  # all slots, including JS, AU and containers
                elif token == "<VST" and slot in (0, index):
                    fields = _fields(line)
                    if len(fields) >= 6 and _ID.search(fields[5]):
                        row = _entry(key, names[key], index, fields[1], fields[2], fields[5])
                        if slot:
                            body = row["_lines"] = []
                        rows.append(row)
            if token.startswith("<"):
                stack.append(token[1:])
    if stack or not root_seen:
        raise ValueError("Incomplete RPP project")
    return names, rows


def _live_env(pid):
    # A stdio MCP client can omit TMPDIR. REAPER then uses /tmp, misses the
    # normal macOS IPC endpoint and creates a separate empty instance.
    files = subprocess.run(
        ["/usr/sbin/lsof", "-anP", "-Fn", "-p", str(pid)], capture_output=True, timeout=3
    )
    opened = [
        Path(os.fsdecode(line[1:])) for line in files.stdout.splitlines() if line.startswith(b"n/")
    ]
    pipes = [
        p
        for p in opened
        if re.fullmatch(r"reaperctl\.[0-9a-fA-F]+", p.name)
        and p.is_fifo()
        and p.stat().st_uid == os.getuid()
    ]
    if Path(_REAPER) not in opened or len(pipes) != 1:
        raise RuntimeError(
            "Cannot verify the running REAPER control pipe. Supply a saved .rpp file."
        )
    return {**os.environ, "TMPDIR": str(pipes[0].parent) + "/"}


def _probe(target, slot, at=None):
    running = subprocess.run(["/usr/bin/pgrep", "-x", "REAPER"], capture_output=True)
    if running.returncode != 0:
        raise RuntimeError("REAPER is not running. Open it or supply an RPP file.")
    if len(running.stdout.split()) != 1:
        raise RuntimeError(
            "Multiple REAPER instances detected. Use one instance or supply an RPP file."
        )
    env = _live_env(int(running.stdout.strip()))
    with tempfile.TemporaryDirectory(prefix="vst-view-", dir=env["TMPDIR"]) as tmp:
        root = Path(tmp)
        script = root / "read_fx.lua"
        script.write_bytes(Path(__file__).with_name(script.name).read_bytes())
        (root / "request").write_text(
            f"{slot}\n{at if at is not None else ''}\n{target}", encoding="utf-8"
        )
        result = root / "result"
        end = time.monotonic() + 8
        proc = subprocess.Popen(
            [_REAPER, "-nonewinst", "-noactivate", str(script)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        while not result.exists():
            if proc.poll() not in (None, 0):
                raise RuntimeError("Could not run the REAPER read-only action")
            if time.monotonic() >= end:
                raise TimeoutError("REAPER did not respond within 8 seconds")
            time.sleep(0.025)
        try:
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass  # Never signal a REAPER process.
        return result.read_bytes().decode("utf-8", "replace")


def _live(target, slot, at=None):
    names, rows = {}, []
    parts = iter(_probe(target, slot, at).split("\0"))
    for kind in parts:
        if kind == "T":
            key, name = next(parts), next(parts)
            names[key] = name
        elif kind == "F":
            index, plugin, ident, state, params = (next(parts) for _ in range(5))
            path, _, uid = ident.rpartition("<")
            row = _entry(key, name, int(index), plugin, path, uid.rstrip(">"))
            if slot:
                row["_state"] = state
                if params:
                    row["params"] = [
                        dict(id=int(k), value=float(v))
                        for k, v in (pair.split("=") for pair in params.split(","))
                    ]
            rows.append(row)
        elif kind == "E":
            raise RuntimeError(next(parts))
        elif kind:
            raise ValueError("Invalid REAPER action response")
    return names, rows


def list_fx(project=None):
    """List VST3s with absolute 1-based slot numbers, without fetching live state."""
    _, rows = _live("", 0) if project is None else _offline(project, 0)
    return rows


def read_fx(track, fx=1, project=None, *, at: float | None = None):
    """Resolve a track number, master or unique name, returning base64 VST3 states."""
    if at is not None:
        if project is not None:
            raise ValueError("at requires a live REAPER project. Omit the offline RPP path.")
        if (
            isinstance(at, bool)
            or not isinstance(at, (int, float))
            or not math.isfinite(at)
            or at < 0
        ):
            raise ValueError("at must be finite, non-negative seconds from project zero")
        at = float(at)
    target = str(track).strip()
    if not target or not re.fullmatch(r"[1-9]\d*", str(fx)):
        raise ValueError("Specify a track and a positive 1-based FX slot")
    slot = int(fx)
    if target.lower() == "master":
        target = "master"
    names, rows = _live(target, slot, at) if project is None else _offline(project, slot)
    if target not in names:
        matches = [k for k, name in names.items() if name.lower() == target.lower()]
        if len(matches) != 1:
            raise ValueError(f"Track {target!r} missing or ambiguous. Use a track number.")
        target = matches[0]
    for row in rows:
        if row["track"] == target and row["fx"] == slot:
            if project is None:
                state = _state(base64.b64decode(row.pop("_state"), validate=True))
            else:
                state = _unwrap(row.pop("_lines"))
            return dict(row, **state)
    raise ValueError(f"No top-level VST3 in track {target}, FX slot {slot}")
