"""Read synthetic projects and simulated ReaScript replies without opening REAPER."""

import base64
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reaper

UID = "0123456789ABCDEF" * 2


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def state(component, controller):
    return (
        struct.pack("<II", len(component), 1)
        + component
        + struct.pack("<II", len(controller), 0)
        + controller
    )


def vst(component=b"\x00x", controller=b""):
    payload = state(component, controller)
    header = (
        struct.pack("<III", 123, 0xFEED5EEE, 8)
        + bytes(64)
        + struct.pack("<I", 4)
        + bytes(32)
        + struct.pack("<III", len(payload), 1, 0)
    )
    return "\n".join(
        [
            "BYPASS 0 0 0",
            f'<VST "VST3: A B" "A B.vst3" 0 "" 123{{{UID}}} ""',
            b64(header[:96]),
            b64(header[96:]),
            b64(payload),
            b64(b"label"),
            ">",
        ]
    )


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "mix.RPP"
        self.path.write_text(
            f"""<REAPER_PROJECT 0.1
<MASTERFXLIST
{vst()}
>
<TRACK
NAME "Main 主唱"
<FXCHAIN
BYPASS 0 0 0
<JS meter
>
{vst(b"opaque", b"ui")}
>
<ITEM
NAME "item label"
<TAKEFX
{vst()}
>
>
>
>
""",
            encoding="utf-8",
        )

    def test_inventory(self):
        rows = reaper.list_fx(self.path)
        self.assertEqual([(r["track"], r["fx"]) for r in rows], [("master", 1), ("1", 2)])
        self.assertEqual(rows[1]["name"], "Main 主唱")
        self.assertNotIn("component", rows[1])
        with self.assertRaisesRegex(ValueError, "No top-level VST3"):
            reaper.read_fx(1, 1, self.path)

    def test_routing_and_records(self):
        row = reaper.read_fx("main 主唱", 2, self.path)
        self.assertEqual(row, reaper.read_fx(1, 2, self.path))
        self.assertEqual(row["component"], b64(b"opaque"))
        self.assertEqual(row["controller"], b64(b"ui"))
        self.assertEqual(row["classId"], UID)
        self.assertEqual(reaper.read_fx("master", project=self.path)["controller"], "")

    def test_invalid_data(self):
        with self.assertRaises(ValueError):
            reaper._state(state(b"x", b"y")[:-1])
        with self.assertRaises(ValueError):
            reaper._unwrap([b64(b"x")])
        self.path.write_text("<REAPER_PROJECT\n<TRACK")
        with self.assertRaises(ValueError):
            reaper.list_fx(self.path)

    def test_live(self):
        reply = "\0".join(
            [
                "T",
                "3",
                "Vox",
                "F",
                "1",
                "VST3: A B",
                "/X/A B.vst3<123{" + UID,
                b64(state(b"x", b"y")),
                "185=0.42",
                "",
            ]
        )
        with patch.object(reaper, "_probe", return_value=reply):
            row = reaper.read_fx("Vox")
        self.assertEqual(row["bundle"], "A B.vst3")
        self.assertEqual(row["controller"], b64(b"y"))
        self.assertEqual(row["params"], [{"id": 185, "value": 0.42}])

    def test_at(self):
        def reply(target, slot, at):
            value = {0.0: 0.50, 12.75: 0.375}[at]
            return "\0".join(
                [
                    "T",
                    "5",
                    "main",
                    "F",
                    "1",
                    "VST3: EQ",
                    "EQ.vst3<123{" + UID,
                    b64(state(b"x", b"y")),
                    f"233={value}",
                    "",
                ]
            )

        with patch.object(reaper, "_probe", side_effect=reply):
            for at, expected in [(0, 0.5), (12.75, 0.375)]:
                row = reaper.read_fx("main", at=at)
                self.assertEqual(row["params"], [{"id": 233, "value": expected}])

    def test_invalid_at(self):
        with patch.object(reaper, "_probe") as probe:
            for invalid in [-1, float("nan"), float("inf"), "123", False]:
                with self.assertRaisesRegex(ValueError, "seconds"):
                    reaper.read_fx("main", at=invalid)
            with self.assertRaisesRegex(ValueError, "live REAPER"):
                reaper.read_fx("main", project=self.path, at=0)
            probe.assert_not_called()

    def test_multiple_processes(self):
        with patch("subprocess.run") as run, patch("subprocess.Popen") as launch:
            run.return_value.returncode = 0
            run.return_value.stdout = b"112\n313\n"
            with self.assertRaisesRegex(RuntimeError, "Multiple REAPER"):
                reaper.read_fx("main", at=12.75)
            launch.assert_not_called()

    def test_multiple_names(self):
        with patch.object(reaper, "_probe", return_value="T\x001\0Vox\0T\x002\0Vox\0"):
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                reaper.read_fx("Vox")

    def test_not_running(self):
        with patch("subprocess.run") as run, patch("subprocess.Popen") as launch:
            run.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, "not running"):
                reaper.list_fx()
            launch.assert_not_called()
