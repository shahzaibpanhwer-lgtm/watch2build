"""M3 tests: scan, text-aware dedup, sheets, chapters, coverage, budget, zoom. All clips are generated."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_m0 import FFMPEG, make_clip  # noqa: E402
from test_m1 import YTDLP, Home, Site  # noqa: E402

import index_store as store  # noqa: E402
import scan  # noqa: E402
import vidsense  # noqa: E402
import zoom  # noqa: E402

FONT = "fontcolor=white:fontsize={size}:x={x}:y={y}"


def text(words, size=40, x=100, y=100, when=None):
    words = words.replace(":", r"\:").replace("'", "")
    on = f":enable='between(t,{when[0]},{when[1]})'" if when else ""
    return f"drawtext=text='{words}':" + FONT.format(size=size, x=x, y=y) + on


def film(path, filters, seconds, size="1920x1080", rate=30, base="color=c=0x202020", extra=()):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"{base}{':' if '=' in base else '='}s={size}:r={rate}",
                    "-t", str(seconds), "-vf", ",".join(filters) or "null", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "26", "-pix_fmt", "yuv420p", *extra, str(path)], check=True)
    return path


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class View(Home):
    def go(self, path, *args, code=0):
        got, out = vidsense.execute(["run", str(path), "--time-budget", "300", *map(str, args)])
        self.assertEqual(got, code, out)
        return out

    def frames(self, out):
        return [json.loads(x) for x in (self.home / out["id"] / "frames.jsonl").read_text().splitlines()]

    def times(self, out):
        return [f["t"] for f in self.frames(out)]

    def seen_between(self, out, a, b):
        return any(a <= t < b for t in self.times(out))

    def test_t3_slides_that_differ_by_one_word(self):
        words = ["alpha", "bravo", "cargo", "delta", "eagle", "fancy", "gamma", "hotel"]
        fixed = [text(f"This slide has line number {i} that never changes", 32, 100, 200 + 60 * i) for i in range(8)]
        slides = [text("The answer is " + w, 32, 100, 100, (3 * i, 3 * i + 2.99)) for i, w in enumerate(words)]
        out = self.go(film(self.dir / "t3.mp4", fixed + slides, 24))
        for i in range(8):
            self.assertTrue(self.seen_between(out, 3 * i, 3 * i + 3), (i, self.times(out)))
        self.assertLess(len(self.times(out)), 20)

    def test_one_small_character_change_is_kept(self):
        f = [text("const port = 3000", 18, 300, 300, (0, 5)), text("const port = 3001", 18, 300, 300, (5.01, 99))]
        self.assertTrue(self.seen_between(self.go(film(self.dir / "c.mp4", f, 10)), 5, 10))

    def test_t9_error_shown_under_one_second(self):
        for n, (a, b) in enumerate([(7.3, 8.1), (7.3, 7.8), (7.05, 7.4)]):
            f = [text("npm run build", 28), text("Error: Cannot find module express", 28, 100, 400, (a, b))]
            out = self.go(film(self.dir / f"t9{n}.mp4", f, 20))
            hits = [x for x in self.frames(out) if a - .13 <= x["t"] <= b + .13]
            self.assertTrue(hits, (a, b, self.times(out)))
            shown = [z["t"] for z in out["view"]["frames"]]
            self.assertTrue(any(a - .13 <= t <= b + .13 for t in shown), shown)   # and Claude gets it full size

    def test_text_change_beside_a_moving_picture(self):
        f = [text("step one install", 30, 100, 100, (0, 10)), text("step two install", 30, 100, 100, (10.01, 99))]
        p = self.dir / "w.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=0x202020:s=1920x1080:r=30", "-f", "lavfi", "-i",
                        "testsrc2=s=320x240:r=30", "-t", "20", "-filter_complex",
                        f"[0][1]overlay=1500:750,{','.join(f)}", "-pix_fmt", "yuv420p", "-preset", "ultrafast", str(p)], check=True)
        out = self.go(p)
        self.assertTrue(self.seen_between(out, 10, 14), self.times(out))
        self.assertLess(len(self.times(out)), 20)

    def test_every_text_state_is_kept_while_other_things_move(self):
        p = self.dir / "busy.mp4"
        words = ["alpha", "bravo", "cargo", "delta", "eagle", "fancy", "gamma", "hotel", "india", "joker"]
        f = [text(f"const name = {w}", 22, 100, 200, (4 * i, 4 * i + 3.99)) for i, w in enumerate(words)]
        f.append(text("slowly moving line", 22, 100, "300+200*sin(t/20)"))
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e1e1e:s=1920x1080:r=30", "-f", "lavfi", "-i",
                        "testsrc2=s=320x240:r=30", "-t", "40", "-filter_complex", f"[0][1]overlay=1560:800,{','.join(f)}",
                        "-pix_fmt", "yuv420p", "-preset", "ultrafast", str(p)], check=True)
        out = self.go(p)
        for i in range(10):
            self.assertTrue(self.seen_between(out, 4 * i, 4 * i + 4), (i, self.times(out)))
        self.assertLess(len(self.times(out)), 45)

    def test_full_size_frames_go_to_changes_not_to_the_clock(self):
        f = [text("the same page all the time", 30, 100, 100), text("Error: port 3000 is already in use", 30, 100, 400, (95, 101))]
        out = self.go(film(self.dir / "o.mp4", f, 240, rate=5), "--budget", "low")
        shown = [z["t"] for z in out["view"]["frames"]]
        self.assertTrue(any(95 <= t <= 101.2 for t in shown), shown)
        self.assertFalse({60, 180} & set(shown), shown)

    def test_static_video_is_not_repeated(self):
        out = self.go(film(self.dir / "s.mp4", [text("still")], 130, rate=5))
        self.assertEqual(self.times(out), [0, 60, 120])

    def test_blinking_cursor_is_ignored(self):
        f = [text("def main", 30), "drawbox=x=400:y=100:w=14:h=30:color=white:t=fill:enable='lt(mod(t,1),0.5)'"]
        self.assertLess(len(self.times(self.go(film(self.dir / "b.mp4", f, 30)))), 6)

    def test_scrolling_text_is_followed(self):
        lines = [text(f"line {i} of the program", 28, 100, f"{i * 50}-t*150") for i in range(60)]
        t = self.times(self.go(film(self.dir / "scroll.mp4", lines, 16)))
        self.assertLessEqual(max(b - a for a, b in zip(t, t[1:])), 3)   # 150 px/s: a line is visible for 7 s

    def test_camera_footage_is_sampled_not_flooded(self):
        t = self.times(self.go(film(self.dir / "m.mp4", [], 60, "1280x720", base="testsrc2")))
        self.assertTrue(8 <= len(t) <= 60, len(t))      # at most one a second

    def test_colour_only_change(self):
        f = ["drawbox=x=300:y=300:w=80:h=40:color=0x00a000:t=fill:enable='lt(t,5)'",
             "drawbox=x=300:y=300:w=80:h=40:color=0xc02020:t=fill:enable='gte(t,5)'"]
        self.assertTrue(self.seen_between(self.go(film(self.dir / "col.mp4", f, 10)), 5, 10))

    def test_sheets_fit_every_model_and_are_labelled(self):
        for size, name in (("1920x1080", "h"), ("1080x1920", "v")):
            f = [text(f"page {i}", 60, 100, 500, (2 * i, 2 * i + 1.99)) for i in range(12)]
            out = self.go(film(self.dir / f"{name}.mp4", f, 24, size))
            for s in out["view"]["sheets"]:
                info = vidsense.ingest.probe_image(self.home / out["id"] / s["file"])
                self.assertLessEqual(max(info), 1568)
                self.assertLessEqual(s["tokens"], 1568)
                self.assertEqual(s["tokens"], zoom.tokens(*info))
            self.assertEqual(sum(len(s["times"]) for s in out["view"]["sheets"]), len(self.times(out)))

    def test_zoomed_frames_are_native_size(self):
        out = self.go(film(self.dir / "n.mp4", [text("x")], 5))
        for f in out["view"]["frames"]:
            self.assertEqual(vidsense.ingest.probe_image(self.home / out["id"] / f["file"]), (1920, 1080))

    def test_budget_is_respected_and_changeable(self):
        f = [text(f"page {i}", 60, 100, 500, (i, i + .99)) for i in range(60)]
        p = film(self.dir / "p.mp4", f, 60, "1280x720", 10)
        used = {}
        for level, limit in (("low", 20000), ("normal", 60000)):
            out = self.go(p, "--budget", level)
            used[level] = out["view"]["tokens"]
            self.assertLessEqual(used[level], limit)
        self.assertGreater(used["normal"], used["low"])
        self.assertIn("scan", out["reused"])

    def test_range_limits_everything(self):
        f = [text(f"page {i}", 60, 100, 500, (5 * i, 5 * i + 4.99)) for i in range(8)]
        p = film(self.dir / "r.mp4", f, 40, "640x360", 10)
        out = self.go(p, "--start", "0:10", "--end", "0:20")
        self.assertTrue(all(10 <= t <= 20 for t in self.times(out)))
        self.assertEqual(out["view"]["range"], [10, 20])
        self.assertIn("scan", self.go(p, "--start", "12", "--end", "18")["reused"])     # inside what we have
        wide = self.go(p, "--start", "0", "--end", "40")
        self.assertNotIn("scan", wide["reused"])
        self.assertIn("scan", self.go(p)["reused"])
        for bad in (("--start", "50"), ("--start", "20", "--end", "10"), ("--start", "abc"), ("--start", "-5")):
            self.go(p, *bad, code=2)

    def test_resume_matches_an_uninterrupted_run(self):
        f = [text(f"page {i}", 60, 100, 200, (7 * i, 7 * i + 6.99)) for i in range(30)]
        p = film(self.dir / "l.mp4", f, 200, "640x360", 5)
        whole = self.go(p)
        rows = self.frames(whole)
        store.delete(self.home)
        code, out = vidsense.execute(["run", str(p), "--time-budget", "0"])
        steps = 1
        while code == 5 and steps < 99:
            code, out = vidsense.execute(["resume", out["id"], "--time-budget", "0"])
            steps += 1
        self.assertEqual(code, 0)
        self.assertGreater(steps, 5)
        self.assertEqual(self.frames(out), rows)
        self.assertEqual(out["view"], whole["view"])

    def test_question_guides_the_first_look_only(self):
        p = film(self.dir / "q.mp4", [text("x")], 5, "640x360", 5)
        self.go(p, "--question", "which port?")
        self.assertIn("look", self.go(p, "--question", "something else?")["reused"])

    def test_unreadable_part_is_reported_as_a_gap(self):
        p = film(self.dir / "f.mp4", ["noise=alls=20:allf=t"], 200, "320x240", 5, extra=["-g", "10", "-movflags", "+faststart"])
        data = p.read_bytes()
        (self.dir / "cut.mp4").write_bytes(data[:len(data) // 2])
        out = self.go(self.dir / "cut.mp4", code=6)
        self.assertTrue(out["view"]["coverage"]["gaps"], out["view"])
        self.assertGreater(out["view"]["coverage"]["gaps"][-1][1], 190)


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class Long(Home):
    def test_t8_hour_long_lecture_with_planted_slides(self):
        facts = [30, 700, 1500, 1810, 2400, 3000, 3560]
        f = [text(f"chapter {i}", 30, 40, 40, (300 * i, 300 * i + 299.9)) for i in range(12)]
        f += [text(f"PLANTED FACT {t}", 24, 40, 200, (t, t + 8)) for t in facts]
        p = film(self.dir / "t8.mp4", f, 3600, "640x360", 2)
        for level in ("low", "normal"):
            code, out = vidsense.execute(["run", str(p), "--time-budget", "300", "--budget", level])
            self.assertEqual(code, 0, out)
            view = out["view"]
            on_sheets = [t for s in view["sheets"] for t in s["times"]]
            for t in facts:
                self.assertTrue(any(t <= x <= t + 8.5 for x in on_sheets), (level, t))
            self.assertLessEqual(view["coverage"]["max_gap_s"], 60)
            thirds = {int(z["t"] // 1200) for z in view["frames"]}
            self.assertEqual(thirds, {0, 1, 2})
        chapters = json.loads((self.home / out["id"] / "chapters.json").read_text())
        self.assertEqual((chapters[0]["start"], chapters[-1]["end"]), (0, 3600))
        self.assertTrue(all(a["end"] == b["start"] for a, b in zip(chapters, chapters[1:])))
        self.assertGreaterEqual(len(chapters), 6)


class Pure(unittest.TestCase):
    def test_coverage(self):
        self.assertEqual(scan.coverage([0, 60, 110], 0, 170)["gaps"], [])
        got = scan.coverage([0, 61, 100], 0, 200)
        self.assertEqual((got["max_gap_s"], got["gaps"]), (100, [[0, 61], [100, 200]]))
        self.assertEqual(scan.coverage([], 0, 30)["gaps"], [[0, 30]])

    def test_selection_keeps_coverage_before_importance(self):
        rows = [{"t": t, "score": 0.0} for t in range(0, 3600, 60)] + [{"t": 5 + i / 10, "score": 1.0} for i in range(300)]
        chosen = [r["t"] for r in scan.choose(sorted(rows, key=lambda r: r["t"]), 90, 0, 3600)]
        self.assertEqual(len(chosen), 90)
        self.assertEqual(scan.coverage(chosen, 0, 3600)["gaps"], [])

    def test_token_formula(self):
        for size, want in (((1536, 864), 1705), ((1280, 720), 1196), ((1920, 1080), 2691)):
            self.assertEqual(zoom.tokens(*size), want)
        self.assertLessEqual(zoom.tokens(3840, 2160), 4784)

    def test_clock(self):
        self.assertEqual([vidsense.clock(x) for x in ("1:02", "1:00:00", "7.5", "0")], [62, 3600, 7.5, 0])

    def test_speech_cues_raise_importance(self):
        frame = {"t": 10, "since": 10, "change": .01, "text": .01, "reason": "text"}
        say = lambda s: [{"start": 9, "end": 12, "text": s, "flags": []}]  # noqa: E731
        plain = scan.score(frame, 5, say("hello there friends"), set())
        for s in ("as you can see here", "یہاں دیکھیں", "यहाँ देखिए", "yahan dekho", "we get an error"):
            self.assertGreater(scan.score(frame, 5, say(s), set()), plain, s)
        self.assertGreater(scan.score(frame, 5, say("the port is 3000"), {"port"}), plain)


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class Zoom(Home):
    def setUp(self):
        super().setUp()
        f = [text(f"page {i}", 60, 100, 500, (2 * i, 2 * i + 1.99)) for i in range(15)]
        self.clip = film(self.dir / "z.mp4", f, 30)
        self.id = vidsense.execute(["run", str(self.clip)])[1]["id"]

    def zoom(self, *args):
        return vidsense.execute(["zoom", self.id, *map(str, args)])

    def test_window_and_crop(self):
        code, out = self.zoom("--at", "0:15", "--window", "3")
        self.assertEqual(code, 0, out)
        self.assertTrue(3 <= len(out["frames"]) <= 8)
        self.assertTrue(all(12 <= f["t"] <= 18 for f in out["frames"]))
        code, out = self.zoom("--at", "15", "--window", "0", "--crop", "100,480,600,200")
        self.assertEqual((code, len(out["frames"])), (0, 1))
        self.assertEqual(vidsense.ingest.probe_image(self.home / self.id / out["frames"][0]["file"]), (600, 200))

    def test_bad_input(self):
        for args in (("--at", "99:00"), ("--at", "5", "--crop", "0,0,9999,10"), ("--at", "5", "--crop", "a,b"),
                     ("--at", "5", "--crop", "0,0,0,0"), ("--at", "5", "--window", "-1")):
            self.assertEqual(self.zoom(*args)[0], 2, args)

    def test_asks_before_exceeding_the_budget(self):
        for _ in range(20):
            code, out = self.zoom("--at", "15", "--window", "4")
            if code:
                break
        self.assertEqual(code, 2)
        self.assertIn("budget", out["error"])
        self.assertEqual(self.zoom("--at", "15", "--window", "0", "--budget", "high")[0], 0)

    def test_changed_or_missing_video(self):
        make_clip(self.clip)
        self.assertIn("changed", self.zoom("--at", "1")[1]["error"])
        self.clip.unlink()
        self.assertEqual(self.zoom("--at", "1")[0], 2)


@unittest.skipUnless(FFMPEG and YTDLP, "ffmpeg and yt-dlp needed")
class Retention(Site):
    def test_download_is_kept_for_zoom_then_removed_after_a_day(self):
        out = self.call("run", self.url())[1]
        folder = self.home / out["id"]
        self.assertEqual(len(list(folder.glob("video.*"))), 1)
        self.assertEqual(self.call("zoom", out["id"], "--at", "0", "--window", "0")[0], 0)
        old = time.time() - 25 * 3600
        for p in folder.glob("video.*"):
            os.utime(p, (old, old))
        self.call("list")
        self.assertEqual(list(folder.glob("video.*")), [])
        self.assertEqual(self.call("run", self.url())[1]["reused"][-1], "evidence")      # index still answers
        code, z = self.call("zoom", out["id"], "--at", "0", "--window", "0")
        self.assertEqual(code, 2)
        self.assertIn("again", z["error"])


if __name__ == "__main__":
    unittest.main()
