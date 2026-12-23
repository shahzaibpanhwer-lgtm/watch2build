"""M0 tests. No network, no third-party packages. Run: python3 -m unittest discover -s tests -v"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "vidsense"
SCRIPTS = SKILL / "scripts"
sys.path[:0] = [str(SCRIPTS), str(ROOT)]
sys.dont_write_bytecode = True

import build_zip  # noqa: E402
import doctor  # noqa: E402
import ingest  # noqa: E402

FFMPEG = shutil.which("ffmpeg")


def make_clip(path, size="320x240", args=()):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration=1",
                    *args, "-pix_fmt", "yuv420p", str(path)], check=True)


def cli(*args, script=SCRIPTS / "vidsense.py", home=None, cwd=None, env=None):
    env = {**os.environ, **(env or {})}
    if home:
        env["VIDSENSE_HOME"] = str(home)
    p = subprocess.run([sys.executable, "-B", str(script), *map(str, args)],
                       capture_output=True, encoding="utf-8", env=env, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


class Temp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)


class Doctor(Temp):
    def test_reports_everything_pr04_lists(self):
        code, out, _ = cli("doctor", "--offline", home=self.dir)
        data = json.loads(out)
        for key in ("tools", "network", "cpu_count", "ram", "disk_free_gb", "paths", "session", "profile", "unavailable"):
            self.assertIn(key, data)
        self.assertEqual(code, 0 if data["tools"]["ffmpeg"]["ok"] and data["tools"]["ffprobe"]["ok"] else 3)

    def test_missing_ffmpeg_is_exit_3_with_install_steps(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            data = doctor.run(offline=True)
        self.assertFalse(data["ok"])
        self.assertIn("ffmpeg", data["install_steps"][0])
        self.assertTrue(any("ffmpeg" in u for u in data["unavailable"]))

    def test_unavailable_features_are_named(self):
        tools = {n: {"ok": False} for n in ("ffmpeg", "ffprobe", "tesseract", "yt-dlp", "faster-whisper")}
        text = " ".join(doctor.unavailable(tools, {"huggingface.co": "blocked", "www.youtube.com": "blocked"}))
        for word in ("ffmpeg", "transcription", "OCR", "URL"):
            self.assertIn(word, text)

    def test_offline_never_opens_a_connection(self):
        with mock.patch.object(doctor.urllib.request, "urlopen", side_effect=AssertionError("network used")):
            self.assertEqual(set(doctor.check_network(True).values()), {"not checked"})

    def test_network_outcomes(self):
        err = doctor.urllib.error
        for effect, expected in ((err.HTTPError("u", 405, "x", {}, None), "answers"),
                                 (err.URLError(OSError("Tunnel connection failed: 403 Forbidden")), "blocked"),
                                 (err.URLError(OSError("Name or service not known")), "unreachable")):
            with mock.patch.object(doctor.urllib.request, "urlopen", side_effect=effect):
                self.assertTrue(doctor.check_host("pypi.org").startswith(expected))

    def test_profile_choice(self):
        self.assertEqual(doctor.pick_profile(2, 4.0)["name"], "standard")   # PR-06 baseline
        self.assertEqual(doctor.pick_profile(2, 2.0)["name"], "low")
        self.assertEqual(doctor.pick_profile(2, None)["name"], "low")       # unknown is not assumed good
        self.assertEqual(doctor.pick_profile(2, 2.0)["speech_model"], "base")

    def test_session_detection(self):
        s = doctor.session_type
        self.assertEqual(s({"CLAUDECODE": "1"}, lambda p: False), "claude-code-local")
        self.assertEqual(s({"CLAUDECODE": "1", "CLAUDE_CODE_REMOTE": "true"}, lambda p: False), "claude-code-cloud")
        self.assertEqual(s({}, lambda p: p == "/mnt/user-data"), "claude-chat-sandbox")
        self.assertEqual(s({}, lambda p: False), "unknown")

    def test_falls_back_when_home_not_writable(self):
        blocker = self.dir / "file"
        blocker.write_text("x")
        with mock.patch.dict(os.environ, {"VIDSENSE_HOME": str(blocker / "sub")}):
            self.assertNotEqual(doctor.index_home(), blocker / "sub")


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class CheckVideo(Temp):
    def test_finds_video_and_extracts_frame(self):
        d = self.dir / "it's a “dir”"
        d.mkdir()
        make_clip(d / "ویڈیو test.mp4")
        code, out, err = cli("check-video", "--search", d, home=self.dir / "home")
        self.assertEqual(code, 0, err)
        v = json.loads(out)["videos"][0]
        self.assertEqual((v["width"], v["height"], v["has_audio"]), (320, 240, False))
        self.assertEqual(len(v["sha256"]), 64)
        self.assertGreater(Path(v["frame"]).stat().st_size, 500)

    def test_validates_content_not_extension(self):
        make_clip(self.dir / "clip.mp4")
        renamed = (self.dir / "clip.mp4").rename(self.dir / "clip.bin")
        self.assertTrue(ingest.probe(renamed)["ok"])
        fake = self.dir / "fake.mp4"
        fake.write_bytes(b"not a video" * 100)
        code, out, _ = cli("check-video", fake, home=self.dir / "h")
        self.assertEqual(code, 2)
        self.assertIn("corrupt", json.loads(out)["videos"][0]["error"])

    def test_playlist_disguised_as_video_is_refused(self):
        make_clip(self.dir / "real.mp4")
        p = self.dir / "list.mp4"
        p.write_text(f"ffconcat version 1.0\nfile '{self.dir / 'real.mp4'}'\n")
        self.assertFalse(ingest.probe(p)["ok"])

    def test_audio_only_is_refused(self):
        p = self.dir / "a.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(p)], check=True)
        self.assertIn("no video", ingest.probe(p)["error"])

    def test_dash_file_name(self):
        make_clip(self.dir / "x.mp4")
        (self.dir / "x.mp4").rename(self.dir / "-y.mp4")
        code, out, _ = cli("check-video", "--", "-y.mp4", home=self.dir / "h", cwd=self.dir)
        self.assertEqual(code, 0, out)

    def test_nothing_found_is_clear(self):
        code, out, _ = cli("check-video", "--search", self.dir, home=self.dir / "h")
        self.assertEqual(code, 2)
        self.assertIn("No video", json.loads(out)["message"])

    def test_missing_path(self):
        code, out, _ = cli("check-video", self.dir / "gone.mp4", home=self.dir / "h")
        self.assertEqual(code, 2)
        self.assertIn("not found", json.loads(out)["videos"][0]["error"])


class Package(Temp):
    def test_zip_layout_and_runs_from_anywhere(self):
        z = build_zip.build(self.dir / "v.zip")
        with zipfile.ZipFile(z) as f:
            names = f.namelist()
            f.extractall(self.dir / "far away")
        self.assertIn("vidsense/SKILL.md", names)
        self.assertTrue(all(n.startswith("vidsense/") and "__pycache__" not in n for n in names))
        code, out, err = cli("doctor", "--offline", home=self.dir / "h", cwd=self.dir,
                             script=self.dir / "far away/vidsense/scripts/vidsense.py")
        self.assertIn(code, (0, 3), err)
        json.loads(out)

    def test_build_refuses_extra_frontmatter(self):
        with self.assertRaises(ValueError):
            build_zip.check_skill("---\nname: vidsense\ndescription: x\nargument-hint: y\n---\n")

    def test_skill_md_rules(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        build_zip.check_skill(text)
        self.assertNotIn("CLAUDE_SKILL_DIR", text)


class Rules(unittest.TestCase):
    def test_no_shell(self):
        for f in SCRIPTS.glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.keyword) and node.arg == "shell":
                    self.fail(f"shell= used in {f.name}")
                if isinstance(node, ast.Attribute) and node.attr in ("system", "popen") \
                        and isinstance(node.value, ast.Name) and node.value.id == "os":
                    self.fail(f"os.{node.attr} used in {f.name}")

    def test_status_file_covers_every_requirement(self):
        pat = r"\b(?:PR|FR|NFR|SEC|PRV|SK|TST)-\d\d\b"
        wanted = set(re.findall(r"\*\*(" + pat + r")\*\*", (ROOT / "SRS.md").read_text(encoding="utf-8")))
        rows = re.findall(r"^\| (" + pat + r") \| (?:done|partial|not started) \|",
                          (ROOT / "REQUIREMENTS_STATUS.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(wanted), 68)
        self.assertEqual(sorted(wanted), sorted(rows))


if __name__ == "__main__":
    unittest.main()
