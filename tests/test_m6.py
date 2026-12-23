"""M6 tests: the private folder for packages, the plugin files, the ZIP in the repository, and the comparison files."""
import json
import os
import re
import subprocess
import sys
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_m0 import FFMPEG, ROOT, SKILL, Temp, cli  # noqa: E402
from test_m1 import Home  # noqa: E402

import build_zip  # noqa: E402
import codefiles  # noqa: E402
import ingest  # noqa: E402
import report  # noqa: E402
import setup_env  # noqa: E402
import zoom  # noqa: E402


class Setup(Temp):
    def folder(self, ready=True):
        """A private Python without any packages, so it is easy to tell apart from the one that runs the tests."""
        folder, _, python, mark = setup_env.paths(self.dir / "h")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)], check=True)
        if ready:
            mark.write_text(setup_env.REQUIREMENTS.read_text(encoding="utf-8"), encoding="utf-8")
        return python

    def numpy_ok(self):
        code, out, err = cli("doctor", "--offline", home=self.dir / "h")
        return json.loads(out)["tools"]["numpy"]["ok"], code

    def test_commands_use_the_private_python(self):
        before = self.numpy_ok()[0]
        self.folder()
        self.assertTrue(before)
        self.assertEqual(self.numpy_ok(), (False, 3))

    def test_unfinished_folder_is_not_used(self):
        self.folder(ready=False)
        self.assertTrue(self.numpy_ok()[0])

    def test_missing_packages_say_how_to_install(self):
        self.folder()
        code, out, _ = cli("doctor", "--offline", home=self.dir / "h")
        packages, model = json.loads(out)["install_steps"]
        self.assertRegex(packages, r'vidsense\.py" setup$')
        self.assertRegex(model, r'vidsense\.py" get-model$')
        clip = self.dir / "a.mp4"
        clip.write_bytes(b"x")
        code, out, _ = cli("run", clip, home=self.dir / "h")
        self.assertEqual(code, 3)
        self.assertRegex(json.loads(out)["error"], r'vidsense\.py" setup$')

    def test_arguments_and_exit_code_survive_the_switch(self):
        self.folder()
        code, out, _ = cli("search", "0" * 16, "two words", "ä؟", home=self.dir / "h")
        self.assertEqual(code, 2)
        self.assertIn("no finished index", json.loads(out)["error"])

    def test_delete_all_keeps_the_packages(self):
        python = self.folder()
        self.assertEqual(cli("delete", "--all", home=self.dir / "h")[0], 0)
        self.assertTrue(python.exists())

    def test_tesseract_folder_on_windows(self):
        (self.dir / "Tesseract-OCR").mkdir()
        for windows, added in ((True, True), (False, False)):
            with mock.patch.dict(os.environ, PATH=str(self.dir), ProgramFiles=str(self.dir)):
                setup_env.find_tesseract(windows)
                self.assertEqual("Tesseract-OCR" in os.environ["PATH"], added)

    def test_errors_and_time_limit(self):
        home = self.dir / "h"
        bad = subprocess.CompletedProcess([], 1, "", "ensurepip is not available")
        with mock.patch.object(setup_env.subprocess, "run", return_value=bad), self.assertRaisesRegex(setup_env.SetupError, "python3-venv"):
            setup_env.install(home, time.monotonic() + 9)
        bad.stderr = "noise\nERROR: No matching distribution found for numpy\n[notice] update pip"
        with mock.patch.object(setup_env.subprocess, "run", return_value=bad), self.assertRaisesRegex(setup_env.SetupError, "No matching"):
            setup_env.install(home, time.monotonic() + 9)
        with mock.patch.object(setup_env.subprocess, "run", side_effect=subprocess.TimeoutExpired("pip", 1)):
            self.assertFalse(setup_env.install(home, time.monotonic()))
        self.assertFalse(setup_env.paths(home)[3].exists())


class CutOff(unittest.TestCase):
    def test_open_ends(self):
        for text, wanted in (("with connect() as conn:", True), ("a = [\n    1,\n    2", True), ("app.get('/', (a, b) => {\n  x()", True),
                             ("print(1)", False), ("s = '('\n# don't (\nprint(s)", False), ('{"a": [1]}', False), ("x = 1  # todo (", False),
                             ('x = "a"', False), ("x = [1, 2]  # one, two,", False), ("def a():\n    pass\n# next:", False), ("", False)):
            self.assertEqual(codefiles.cut_off(text), wanted, text)
        self.assertFalse(codefiles.cut_off("foo(\n# [not visible in video] lines 2-3\nbar", complete=False))

    def test_mark_is_added_once_and_read_back(self):
        mark = codefiles.after_mark("a.py", 53)
        self.assertEqual(mark, "# [not visible in video] after line 53")
        self.assertEqual(codefiles.after_mark("a.js", None), "// [not visible in video] after this line")
        self.assertEqual(codefiles.AFTER_LINE.sub("\n", f"a = 1\nwith b:\n{mark}\n"), "a = 1\nwith b:\n")
        middle = "a\n# [not visible in video] lines 2-3\nb\n"
        self.assertEqual(codefiles.AFTER_LINE.sub("\n", middle), middle)


class Times(unittest.TestCase):
    def test_picture_time_is_when_it_appeared(self):
        for row, wanted in (({"t": 10, "since": 9}, 9), ({"t": 20, "since": 9}, 20), ({"t": 5}, 5)):
            self.assertEqual(report.began(row), wanted)


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class Strip(Home):
    """A square moves 20 pixels to the right every second, on a 320x240 picture."""

    def setUp(self):
        super().setUp()
        self.clip = self.dir / "move.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=10:d=14", "-f", "lavfi", "-i",
                        "color=white:s=20x20:r=10:d=14", "-filter_complex", "[0][1]overlay=x='20*floor(t+0.001)':y=100",
                        "-pix_fmt", "yuv420p", str(self.clip)], check=True)
        code, data = self.run_cli("run", self.clip)[:2]
        self.assertEqual(code, 0)
        self.id = data["id"]

    def pixels(self, data, i):
        import numpy
        file = Path(data["index"]) / data["sheets"][i]["file"]
        w, h = ingest.probe_image(file)
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(file), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        return numpy.frombuffer(raw, numpy.uint8).reshape(h, w)

    def test_every_picture_shows_its_own_second(self):
        cols, rows, w, h = zoom.layout(320, 240)
        for every in (1, 0.5, 5):
            code, data = self.run_cli("strip", self.id, "--every", every)[:2]
            self.assertEqual(code, 0, data)
            total = sum(s["pictures"] for s in data["sheets"])
            self.assertEqual(total, {1: 14, 0.5: 28, 5: 3}[every])
            for n in range(total):
                sheet, cell = divmod(n, cols * rows)
                y, x = cell // cols * h, cell % cols * w
                part = self.pixels(data, sheet)[y + h // 3:y + h * 2 // 3, x:x + w]
                left = (part > 128).any(0).argmax() * 320 / w
                self.assertAlmostEqual(left, 20 * int(n * every), delta=3, msg=f"every {every}, picture {n}")

    def test_part_crop_and_limits(self):
        code, data = self.run_cli("strip", self.id, "--start", "3", "--end", "6", "--crop", "0,90,320,40")[:2]
        self.assertEqual((code, data["sheets"][0]["pictures"], data["sheets"][0]["to"]), (0, 3, "00:05"))
        self.assertTrue(all(s["tokens"] <= 1568 for s in data["sheets"]))
        for args in (("--start", "9", "--end", "3"), ("--every", "0"), ("--crop", "0,0,9999,10"), ("--start", "20"), ("--every", "nan")):
            self.assertEqual(self.run_cli("strip", self.id, *args)[0], 2, args)
        self.assertEqual(self.run_cli("strip", "0" * 16)[0], 2)

    def test_too_many_pictures_gives_a_step_that_works(self):
        code, data = self.run_cli("strip", self.id, "--every", "0.1", "--budget", "high")[:2]
        self.assertIn(code, (0, 2))
        if code == 2:
            step = re.search(r"--every ([\d.]+)\.$", data["error"])[1]
            self.assertEqual(self.run_cli("strip", self.id, "--every", step, "--budget", "high")[0], 0)

    def test_layouts_fit_every_shape(self):
        for size in ((1920, 1080), (1080, 1920), (320, 240), (960, 320), (3840, 2160), (400, 40), (100, 1000), (640, 640)):
            cols, rows, w, h = zoom.layout(*size)
            self.assertTrue(12 <= cols * rows <= 20 and max(cols * w, rows * h) <= 1568 and w <= size[0], size)
            self.assertLessEqual(zoom.tokens(cols * w, rows * h), 1568)
            self.assertAlmostEqual(w / h, size[0] / size[1], delta=0.12 * size[0] / size[1] + 0.1)


class Plugin(unittest.TestCase):
    def setUp(self):
        self.plugin, self.market = (json.loads((ROOT / ".claude-plugin" / f"{n}.json").read_text(encoding="utf-8"))
                                    for n in ("plugin", "marketplace"))

    def test_names_and_versions_match(self):
        entry, = self.market["plugins"]
        self.assertEqual({self.plugin["name"], entry["name"], SKILL.name}, {"vidsense"})
        self.assertEqual(entry["source"], "./")
        version = re.search(r"^  version: (\S+)$", (SKILL / "SKILL.md").read_text(encoding="utf-8"), re.M)[1]
        self.assertEqual(self.plugin["version"], version)

    def test_one_skill_and_nothing_that_runs_by_itself(self):
        self.assertEqual([p.parent for p in ROOT.rglob("SKILL.md")], [SKILL])
        for name in ("hooks", "commands", "agents", ".mcp.json"):
            self.assertFalse((ROOT / name).exists(), name)
            self.assertNotIn(name.strip(".").split(".")[0], self.plugin)


class Release(Temp):
    def test_zip_in_the_repository_is_up_to_date(self):
        def content(path):
            with zipfile.ZipFile(path) as z:
                return {i.filename: z.read(i) for i in z.infolist()}
        fresh, kept = content(build_zip.build(self.dir / "v.zip")), content(ROOT / "vidsense.zip")
        self.assertEqual(sorted(fresh), sorted(kept), "run: python3 build_zip.py")
        self.assertEqual([n for n in fresh if fresh[n] != kept[n]], [], "run: python3 build_zip.py")

    def test_readme_names_only_things_that_exist(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
            self.assertTrue((ROOT / link).exists(), link)
        self.assertIn("/plugin install vidsense", text)

    def test_comparison_has_a_key_for_every_question(self):
        data = json.loads((ROOT / "compare/questions.json").read_text(encoding="utf-8"))
        for video in data.values():
            for q in video["questions"]:
                self.assertTrue(q["ask"] and q["right"] and q["points"] > 0, q["id"])


if __name__ == "__main__":
    unittest.main()
