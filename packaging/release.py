"""Package a frozen binary twice. Never recurse over a user's working tree."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PyInstaller.archive.readers import CArchiveReader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MANIFEST = json.loads((HERE / "manifest.json").read_text())
VER = MANIFEST["version"]
NAME = f"vst-view-{VER}-macos-arm64"
TOOL = os.environ.get("MCPB", "mcpb")


def check_payload(exe):
    reader = CArchiveReader(str(exe))
    assert {"read_fx.lua", "build/vst-render"} <= set(reader.toc)
    # Look through compressed Python bytecode, not just native executable strings.
    tokens = [str(Path.home()), str(ROOT.parent), str(exe.parent.parent)]
    if Path.home().parent == Path("/Users"):
        tokens.append("/Users/" + Path.home().name)
    patterns = {s.encode() for s in tokens if len(s) > 5}

    def check(name, data):
        if any(value in data for value in patterns):
            raise ValueError(f"Local build path in {name}")

    check(exe.name, exe.read_bytes())
    for k in reader.toc:
        blob = reader.extract(k)
        check(k, blob)
        if k == "base_library.zip":
            with ZipFile(io.BytesIO(blob)) as z:
                for n in z.namelist():
                    check(n, z.read(n))
    pyz = reader.open_embedded_archive("PYZ.pyz")
    for key in pyz.toc:
        data = pyz.extract(key, raw=True)
        if data:
            check(key, data)
    assert subprocess.check_output([exe, "--version"], text=True).strip() == f"vst-view {VER}"


def notices():
    license_file = (
        Path(sys.base_prefix)
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "LICENSE.txt"
    )
    lines = [
        "Third-party notices for VST View",
        "VST 3 interface headers · Steinberg Media Technologies GmbH",
        "https://github.com/steinbergmedia/vst3_pluginterfaces/tree/4f547e8e102b47de4a8b8aaf343c73b700786372",
        (ROOT / "vendor/pluginterfaces/LICENSE.txt").read_text(),
        "Python " + sys.version.split()[0],
        license_file.read_text(),
    ]
    packages = [
        s.split("==", 1)[0]
        for s in (ROOT / "requirements.lock").read_text().splitlines()
        if "==" in s and not s.startswith("#")
    ]
    packages.extend(["pyinstaller", "setuptools", "packaging"])
    for name in sorted(set(packages)):
        d = metadata.distribution(name)
        lines.extend(
            ["-" * 68, f"{d.name} {d.version}", f"https://pypi.org/project/{d.name}/{d.version}/"]
        )
        files = [
            f
            for f in d.files
            if f.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")) and "dist-info" in str(f)
        ]
        if not files:
            raise ValueError(f"Missing license for {name}")
        for f in files:
            lines.extend([str(f), f.read_text(encoding="utf-8")])
    return "\n\n".join(lines)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n"


def main():
    exe = Path(sys.argv[1]).resolve(strict=True)
    check_payload(exe)
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vv-pack-") as tmp:
        folder = Path(tmp) / "bundle"
        (folder / "server").mkdir(parents=True)
        shutil.copyfile(exe, folder / "server/vst-view")
        (folder / "server/vst-view").chmod(0o755)
        shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
        for name in ["manifest.json", "README.txt"]:
            shutil.copyfile(HERE / name, folder / name)
        (folder / "THIRD-PARTY-NOTICES.txt").write_text(notices(), encoding="utf-8")
        subprocess.run(
            [
                "/usr/bin/sips",
                "-s",
                "format",
                "png",
                HERE / "icon.svg",
                "--out",
                folder / "icon.png",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run([TOOL, "validate", folder / "manifest.json"], cwd=folder, check=True)
        mcpb = Path(tmp) / (NAME + ".mcpb")
        subprocess.run([TOOL, "pack", folder, mcpb], cwd=tmp, check=True)
        with ZipFile(mcpb) as archive:
            assert archive.testzip() is None
            assert {name for name in archive.namelist() if not name.endswith("/")} == {
                "LICENSE",
                "README.txt",
                "manifest.json",
                "icon.png",
                "THIRD-PARTY-NOTICES.txt",
                "server/vst-view",
            }
            assert archive.read("server/vst-view") == exe.read_bytes()
            assert archive.getinfo("server/vst-view").external_attr >> 16 & 0o111
        shutil.copyfile(HERE / "Install.command", folder / "Install.command")
        (folder / "Install.command").chmod(0o755)
        files = sorted(p for p in folder.rglob("*") if p.is_file())
        sums = folder / "SHA256SUMS.txt"
        sums.write_text(
            "".join(
                checksum(p).split("  ", 1)[0] + "  " + p.relative_to(folder).as_posix() + "\n"
                for p in files
            )
        )
        zip_path = Path(tmp) / (NAME + ".zip")
        with ZipFile(zip_path, "w", compression=ZIP_DEFLATED, compresslevel=6) as z:
            for p in files + [sums]:
                z.write(p, NAME + "/" + p.relative_to(folder).as_posix())
        for artifact in (mcpb, zip_path):
            shutil.copyfile(artifact, out / artifact.name)
            print(checksum(artifact).strip())
        (out / "SHA256SUMS.txt").write_text(checksum(mcpb) + checksum(zip_path))


if __name__ == "__main__":
    main()
