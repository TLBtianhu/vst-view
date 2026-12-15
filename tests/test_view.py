import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cli
import view
import reaper


class EditorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(view, "FOLDERS", (self.root,)))
        for name in [
            "Test/EQ 1.vst3",
            "Test/EQ 2.vst3",
            "Verb.vst3",
            "Verb.vst3/Contents/nested.vst3",
        ]:
            folder = self.root / name / "Contents"
            folder.mkdir(parents=True)
            (folder / "Info.plist").touch()
        (self.root / "alias.vst3").symlink_to(self.root / "Verb.vst3")

    def test_discovery(self):
        self.assertEqual(view.list_plugins(), ["EQ 1.vst3", "EQ 2.vst3", "Verb.vst3"])
        self.assertEqual(view._installed("eq 1").name, "EQ 1.vst3")
        for query in ("eq", "../Verb.vst3", "alias", "", "/tmp/foo.vst3"):
            with self.assertRaises(ValueError):
                view._installed(query)
        with self.assertRaises(ValueError):
            view._installed("erb", exact=True)

    def test_render_metadata(self):
        state = dict(
            component="private",
            controller="private",
            params=[{"id": 1, "value": 0.1}],
            classId="abcd",
            bundle="Verb.vst3",
        )
        with (
            patch.object(view.reaper, "read_fx", return_value=state),
            patch.object(view, "_run", return_value=(b"png", {"stateRestored": True})) as run,
        ):
            _, meta = view.render(track="5", at=0)
            self.assertEqual(meta["at"], 0)
            self.assertFalse({"component", "params", "controller"}.intersection(meta))
            self.assertEqual(run.call_args.args[0]["component"], "private")

    def test_bad_request(self):
        with patch.object(view, "_run") as run:
            for kw in [
                dict(plugin="Verb", track="5"),
                dict(plugin="Verb", at=1),
                dict(track="main", project="x.rpp", at=0),
                dict(track="main", at=float("nan")),
                dict(plugin="Verb", wait_ms=-1),
                dict(plugin="Verb", wait_ms=10001),
            ]:
                with self.assertRaises(ValueError):
                    view.render(**kw)
            run.assert_not_called()

    def test_save(self):
        path = self.root / "out.png"
        cli.save(b"first", path, False)
        with self.assertRaises(FileExistsError):
            cli.save(b"other", path, False)
        self.assertEqual(path.read_bytes(), b"first")
        cli.save(b"replaced", path, True)
        self.assertEqual(path.read_bytes(), b"replaced")
        with self.assertRaises(ValueError):
            cli.save(b"png", self.root / "mix.rpp", True)

    def test_cache_per_image(self):
        with patch.object(Path, "home", return_value=self.root):
            a = cli.save(b"first", None, False)
            b = cli.save(b"second", None, False)
            self.assertNotEqual(a, b)
            self.assertEqual(a, cli.save(b"first", None, False))
            self.assertEqual(a.read_bytes(), b"first")

    def test_mcp_temp_directory(self):
        endpoint = self.root / "reaperctl.abcd1234"
        os.mkfifo(endpoint)
        with patch("subprocess.run") as query, patch.dict(os.environ, {}, clear=True):
            query.return_value.stdout = f"n{reaper._REAPER}\nn{endpoint}\n".encode()
            self.assertEqual(Path(reaper._live_env(123)["TMPDIR"]), self.root)
            endpoint.unlink()
            with self.assertRaisesRegex(RuntimeError, "pipe"):
                reaper._live_env(123)
