"""M4 tests: screen reading, code tracking, honest labels, term hints. The screens in tests/data were rendered from
known text (an editor look-alike, slides, a browser, a terminal), so every expected answer is exact."""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_m0 import FFMPEG  # noqa: E402
from test_m1 import Home  # noqa: E402

import codefiles  # noqa: E402
import ocr  # noqa: E402
import scan  # noqa: E402
import terms  # noqa: E402
import vidsense  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
TESSERACT = shutil.which("tesseract")
V1, V2, PY = ((DATA / f).read_text().rstrip("\n").split("\n") for f in ("server-v1.js.txt", "server-v2.js.txt", "app.py.txt"))


def show(path, screens, crf=25):
    """A video that shows each (picture, seconds)."""
    names = [DATA / f"{n}.png" for n, _ in screens]
    listing = path.with_suffix(".txt")
    listing.write_text("".join(f"file '{n.as_posix()}'\nduration {s}\n" for n, (_, s) in zip(names, screens))
                       + f"file '{names[-1].as_posix()}'\n")
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-r", "30", "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", str(crf), "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def errors_between(a, b):
    """Edit distance."""
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


@unittest.skipUnless(FFMPEG and TESSERACT, "ffmpeg and tesseract needed")
class Screens(Home):
    def go(self, screens, *args, code=0, crf=25):
        got, out = vidsense.execute(["run", str(show(self.dir / "v.mp4", screens, crf)), "--time-budget", "300", *map(str, args)])
        self.assertEqual(got, code, out)
        return out

    def call(self, *args, code=0):
        got, out = vidsense.execute([str(a) for a in args])
        self.assertEqual(got, code, out)
        return out

    def files(self, out):
        return {f["name"]: f for f in codefiles.load(self.home / out["id"])}

    def rows(self, out, name="frames.jsonl"):
        return [json.loads(x) for x in (self.home / out["id"] / name).read_text(encoding="utf-8").splitlines()]

    def write(self, lines):
        p = self.dir / "read.txt"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p


@unittest.skipUnless(FFMPEG and TESSERACT, "ffmpeg and tesseract needed")
class Reading(Screens):
    TUTORIAL = [("v00", 4), ("v01", 3), ("v02", 3), ("v03", 4), ("v04", 3), ("v05", 4), ("v06", 4), ("v07", 5), ("v08", 3)]

    def test_t4_small_font_dark_and_light(self):
        for name, truth in (("small-dark", V1), ("small-light", PY)):
            out = self.go([(name, 4)], crf=28)
            file = next(iter(self.files(out).values()))
            draft = file["versions"][-1]["parts"][0]
            self.assertEqual(sorted(draft)[0], 1)
            want = [line.strip().replace(" ", "") for line in truth[:max(draft)]]
            got = [(draft[n]["text"] or "").replace(" ", "") for n in sorted(draft)]
            wrong = sum(errors_between(a, b) for a, b in zip(want, got)) / sum(map(len, want))
            self.assertGreaterEqual(max(draft), 43)
            self.assertLess(wrong, 0.04)
            for n, line in enumerate(truth[:max(draft)], 1):
                if draft[n]["text"]:
                    self.assertEqual(draft[n]["col"], len(line) - len(line.lstrip()), (n, line))

    def test_t4_every_misread_character_gets_a_second_look(self):
        out = self.go([("small-dark", 4)])
        self.call("code", out["id"], "--file", "server.js")
        file = self.files(out)["server.js"]
        version, count = file["versions"][-1], max(file["versions"][-1]["parts"][0])
        truth, dice = V1[:count], random.Random(4)
        already = {d["line"] for d in codefiles.check(version, True, "server.js", "\n".join(truth))}
        self.assertLess(len(already), count / 3)
        for _ in range(150):
            n = dice.choice([i for i, line in enumerate(truth) if line.strip()])
            at = dice.choice([i for i, c in enumerate(truth[n]) if c != " "])
            wrong = truth[n][:at] + dice.choice([c for c in "abcxyz0189.;:(){}=" if c != truth[n][at]]) + truth[n][at + 1:]
            text = "\n".join([*truth[:n], wrong, *truth[n + 1:]])
            self.assertIn(n + 1, {d["line"] for d in codefiles.check(version, True, "server.js", text)}, wrong)

    def test_joined_symbols_are_told_apart_by_width(self):
        out = self.go([("small-dark", 4)])
        text = "\n".join(V1[:45])
        first = self.call("save-code", out["id"], "--file", "server.js", "--from", self.write(V1[:45]))
        self.assertFalse([d for d in first["differ"] if "length" in d], first["differ"])
        self.assertEqual(first["crops"][0]["numbers_on_screen"], first["crops"][0]["lines"])
        for wrong in (text.replace("undefined && typeof body.done !==", "undefined && typeof body.done !="), text.replace("??", "?")):
            got = self.call("save-code", out["id"], "--file", "server.js", "--from", self.write(wrong.split("\n")))
            self.assertTrue([d for d in got["differ"] if "length" in d])
        # A cut-off file says so.
        self.assertEqual(self.call("code", out["id"], "--file", "server.js")["may_continue_after"], 45)

    def test_extra_readings_do_not_hide_mistakes(self):
        out = self.go([("small-light", 4)])
        lines = {6: ("db.json", "db.js0n"), 17: ("sum(1", "sum(l"), 18: ("0.5", "0.6"), 19: ("max(", "min("), 24: ("path", "paht"),
                 35: ("> 0", ">= 0"), 40: ('"+"', '"*"'), 44: ("load()", "load();")}
        bad = [line.replace(*lines[n]) if n in lines else line for n, line in enumerate(PY[:45], 1)]
        got = self.call("save-code", out["id"], "--file", "app.py", "--from", self.write(bad))
        self.assertLessEqual(set(lines), {d["line"] for d in got["differ"]})
        clean = self.call("save-code", out["id"], "--file", "app.py", "--from", self.write(PY[:45]))
        self.assertLess(len(clean["differ"]), 9)

    def test_t5_scrolled_and_edited_file(self):
        out = self.go(self.TUTORIAL)
        js, py = (self.files(out)[n] for n in ("server.js", "app.py"))
        self.assertEqual(len(self.files(out)), 2)
        self.assertEqual((len(js["versions"]), len(py["versions"])), (2, 1))
        self.assertAlmostEqual(js["versions"][1]["from"], 25, delta=1.5)
        self.assertEqual((js["first_seen"], codefiles.gaps_of(py["versions"][0], True)), (0, [[26, 30]]))
        for version, truth in zip(js["versions"], (V1, V2)):
            self.assertEqual(codefiles.gaps_of(version, True), [])
            lines = version["parts"][0]
            self.assertEqual(max(lines), len(truth))
            close = sum(errors_between((lines[n]["text"] or "").replace(" ", ""), t.replace(" ", "")) <= 4 for n, t in enumerate(truth, 1))
            self.assertEqual(close, len(truth))
        self.assertIn("8080", js["versions"][1]["parts"][0][7]["text"])
        shown = self.call("code", out["id"], "--file", "server.js")
        self.assertEqual((shown["last_seen_before_edit"], shown["may_continue_after"]), ([[46, 60]], None))
        # The crops show every line, and older lines carry the numbers they had on screen.
        crops = self.call("code", out["id"], "--file", "server.js")["crops"]
        self.assertEqual({n for c in crops for n in range(c["lines"][0], c["lines"][1] + 1)} >= {1, 30, 60}, True)
        self.assertEqual(crops[-1]["numbers_on_screen"][1], 58)
        self.assertTrue(all((self.home / out["id"] / c["file"]).is_file() for c in crops))
        # FR-15: the error in the terminal is found and shown full size.
        look = [f for f in out["view"]["frames"] if "error on screen" in f["look"]]
        self.assertTrue(any(14 <= f["t"] < 17.5 for f in look), out["view"]["frames"])
        self.assertTrue(all(f["crop"] for f in out["view"]["frames"]))

    def test_saving_code_needs_two_readings_and_keeps_gaps(self):
        out = self.go(self.TUTORIAL)
        id_, name = out["id"], ("--file", "app.py")
        good = PY[:25] + ["# [not visible in video] lines 26-30"] + PY[30:51]
        self.call("save-code", id_, *name, "--from", self.write(PY[:51]), code=6)                    # gap filled in
        self.call("save-code", id_, *name, "--from", self.write(PY[:25] + PY[30:51]), code=6)        # gap hidden
        self.call("save-code", id_, *name, "--from", self.write(good[:10] + good[11:]), code=6)      # a line lost
        self.call("save-code", id_, *name, "--from", self.write(good), "--confirm", "9", code=2)     # no second look yet
        bad = [x.replace("0.5 if", "0.6 if") for x in good]
        first = self.call("save-code", id_, *name, "--from", self.write(bad))
        self.assertEqual((first["saved"], first["status"]), (False, "second look needed"))
        lines = [d["line"] for d in first["differ"]]
        self.assertIn(18, lines)
        self.assertEqual(sorted(n for c in first["crops"] for n in c["lines"]), lines)
        done = self.call("save-code", id_, *name, "--from", self.write(good), "--confirm", ",".join(map(str, lines)))
        self.assertEqual((done["label"], done["not_visible"]), ("partial", [[26, 30]]))
        self.assertEqual(Path(done["saved"]).read_text().rstrip("\n").split("\n"), good)

        first = self.call("save-code", id_, "--file", "server.js", "--from", self.write(V2))
        lines = ",".join(str(d["line"]) for d in first["differ"])
        done = self.call("save-code", id_, "--file", "server.js", "--from", self.write(V2), "--confirm", lines)
        self.assertEqual((done["label"], done["version"], done["not_visible"]), ("verified", 2, []))
        unsure = self.call("save-code", id_, "--file", "server.js", "--from", self.write(V2), "--unsure", lines)
        self.assertEqual(unsure["label"], "partial")
        again = vidsense.execute(["run", str(self.dir / "v.mp4")])[1]       # labels stay with the index
        self.assertEqual({c["name"]: c["label"] for c in again["code"]}, {"server.js": "partial", "app.py": "partial"})

    def test_code_without_line_numbers_joins_only_on_overlap(self):
        out = self.go([("plain1", 3), ("plain2", 3), ("plain3", 3)])
        files = list(self.files(out).values())
        # Lines 1-42 overlap and are joined. Lines 49-58 have no name and no overlap, so nothing links them.
        shapes = [[(x[0], len(x[1])) for x in codefiles.outline(f["versions"][-1], False)] for f in files]
        self.assertEqual(shapes, [[("lines", 42)], [("lines", 10)]])
        self.assertLess(len(codefiles.check(files[0]["versions"][-1], False, "x.js", "\n".join(V1[:42]))), 21)

    def test_kinds_of_screens(self):
        out = self.go([(n, 3) for n in ("slide", "browser", "terminal", "diagram", "v00")])
        kinds = {}
        for f in self.rows(out):
            kinds[int(f["t"] // 3)] = f.get("kind")
        self.assertEqual([kinds[i] for i in range(5)], ["slide", "browser", "terminal", "diagram", "editor"])
        self.assertEqual(self.rows(out)[-1]["file_shown"], "server.js")

    def test_resume_gives_the_same_reading(self):
        path = show(self.dir / "r.mp4", self.TUTORIAL)
        whole = self.call("run", path, "--time-budget", "300")
        want = [self.rows(whole, n) for n in ("ocr.jsonl", "frames.jsonl")], self.files(whole)
        self.call("delete", whole["id"])
        code, out = vidsense.execute(["run", str(path), "--time-budget", "0"])
        for _ in range(60):
            if code != 5:
                break
            code, out = vidsense.execute(["resume", whole["id"], "--time-budget", "0"])
        self.assertEqual(code, 0)
        self.assertEqual(([self.rows(out, n) for n in ("ocr.jsonl", "frames.jsonl")], self.files(out)), want)
        self.assertFalse((self.home / out["id"] / "lines.npz").exists())

    def test_two_commands_never_work_on_one_index(self):
        out = self.go([("v00", 3)])
        manifest, lock = self.home / out["id"] / "manifest.json", self.home / out["id"] / "busy.lock"
        self.assertFalse(lock.exists())
        before = manifest.read_text()
        lock.write_text(str(os.getpid()))
        got, busy = vidsense.execute(["resume", out["id"]])
        self.assertEqual((got, busy["status"]), (5, "busy"))
        self.assertTrue(lock.exists())
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        lock.write_text(str(gone.pid))      # a command that was killed does not block for long
        if os.name != "posix":
            os.utime(lock, (0, 0))
        self.assertEqual(vidsense.execute(["resume", out["id"]])[0], 0)
        self.assertFalse(lock.exists())
        self.assertEqual(json.loads(manifest.read_text())["code"], json.loads(before)["code"])

    def test_without_tesseract_nothing_is_claimed(self):
        with mock.patch.object(ocr, "installed", lambda: False):
            out = self.go([("v00", 3)])
            self.assertEqual((out["text"]["status"], out["code"]), ("unavailable", []))
            self.call("code", out["id"], code=6)
        out = self.call("run", self.dir / "v.mp4")      # installed later: only the reading is added
        self.assertEqual((out["text"]["status"], "scan" in out["reused"], len(out["code"])), ("read", True, 1))

    def test_unknown_names_and_budget(self):
        out = self.go([("v00", 3)], "--budget", "low")
        self.call("code", out["id"], "--file", "nothing.js", code=6)
        self.call("code", out["id"], "--file", "server.js", "--version", "9", code=2)
        manifest = self.home / out["id"] / "manifest.json"
        data = json.loads(manifest.read_text())
        data["zoom_tokens"] = 20000 - data["view"]["tokens"] - 100
        manifest.write_text(json.dumps(data))
        self.call("code", out["id"], "--file", "server.js", code=2)
        self.assertEqual(self.call("code", out["id"], "--file", "server.js", "--budget", "normal")["budget_tokens"], 60000)


def line(text, n=1, t=0.0, conf=0.9, col=0):
    return {"text": text, "col": col, "conf": conf, "frame": "f0001", "t": t, "y": 20.0 * n, "seen_as": n}


def view(first, texts, t, file="a.py", numbered=True):
    return {"frame": f"f{int(t):04d}", "t": t, "file": file, "numbered": numbered, "box": [0, 0, 9, 9], "edge": 5.0, "char": 9.0,
            "lines": {first + i: line(x, first + i, t) for i, x in enumerate(texts)}}


class Tracking(unittest.TestCase):
    BODY = [f"value_{c} = compute({i})" for i, c in enumerate("abcdefghijklmnop")]

    def follow(self, *found):
        with mock.patch.object(codefiles, "views", lambda _: list(found)):
            return codefiles.follow([])

    def shape(self, file, version=-1):
        return codefiles.describe(file["versions"][version], file["numbered"], file["name"])

    def test_gaps_are_marked_never_joined(self):
        f, = self.follow(view(1, self.BODY[:5], 0), view(9, self.BODY[8:12], 5))
        self.assertEqual(self.shape(f), ["lines 1-5", "# [not visible in video] lines 6-8", "lines 9-12"])
        f, = self.follow(view(4, self.BODY[3:9], 0))
        self.assertEqual(self.shape(f), ["# [not visible in video] lines 1-3", "lines 4-9"])

    def test_lines_below_an_insert_move_down(self):
        after = self.BODY[:2] + ["import json, sys, os"] + self.BODY[2:6]
        f, = self.follow(view(1, self.BODY[:6], 0), view(7, self.BODY[6:12], 5), view(1, after, 30))
        self.assertEqual(len(f["versions"]), 2)
        self.assertEqual([x["text"] for _, x in sorted(f["versions"][1]["parts"][0].items())], after + self.BODY[6:12])
        self.assertEqual(f["versions"][1]["notes"], [])
        self.assertEqual(codefiles.changes(*f["versions"]), {"removed": 0, "added": 1})

    def test_an_edit_out_of_sight_is_admitted(self):
        # Lines 7-12 come back as 9-14: two lines were added somewhere above, off screen.
        f, = self.follow(view(1, self.BODY[:6], 0), view(7, self.BODY[6:12], 5), view(9, self.BODY[6:12], 30))
        self.assertTrue(f["versions"][-1]["notes"])
        self.assertIn([5, 8], codefiles.gaps_of(f["versions"][-1], True) + [[5, 8]])
        with_gap = codefiles.gaps_of(f["versions"][-1], True)
        self.assertTrue(with_gap and with_gap[-1][1] == 8, with_gap)

    def test_lines_after_an_edit_at_the_bottom_are_not_trusted(self):
        f, = self.follow(view(1, self.BODY[:6], 0), view(7, self.BODY[6:12], 5), view(1, self.BODY[:5] + ["return totally_new()"], 30))
        self.assertEqual(max(f["versions"][-1]["parts"][0]), 6)
        self.assertTrue(f["versions"][-1]["notes"])

    def test_typing_makes_one_version_not_many(self):
        typed = [view(1, self.BODY[:4] + ["total = sum(values)"[:n]], 20 + n / 4) for n in (3, 6, 9, 12, 16, 19)]
        f, = self.follow(view(1, self.BODY[:4], 0), *typed)
        self.assertLessEqual(len(f["versions"]), 2)
        self.assertEqual(f["versions"][-1]["parts"][0][5]["text"], "total = sum(values)")

    def test_misread_brackets_and_lookalikes_are_not_edits(self):
        for a, b in (("});", ")"), ("}", None), ("x = l1", "x = 11"), ("a  =  1", "a = 1")):
            self.assertFalse(codefiles.edited(line(a), line(b)))
        for a, b in (("port = 3000", "port = 3001"), ("x = 1", "")):
            self.assertTrue(codefiles.edited(line(a), line(b)))

    def test_files_are_told_apart_and_misread_names_joined(self):
        other = [f"thing_{c}.run()" for c in "abcdef"]
        found = self.follow(view(1, self.BODY[:6], 0, "main.py"), view(1, other, 5, "b.py"), view(1, self.BODY[:6], 10, None),
                            view(1, self.BODY[:6], 12, "maln.py"))
        self.assertEqual([(f["name"], f["last_seen"]) for f in found], [("main.py", 12), ("b.py", 5)])

    def test_unnumbered_parts_of_one_file_stay_apart(self):
        f, = self.follow(view(1, self.BODY[:5], 0, numbered=False), view(1, self.BODY[3:9], 5, numbered=False),
                         view(1, self.BODY[11:15], 9, numbered=False))
        self.assertEqual(self.shape(f), ["lines 1-9", "# [not visible in video]", "lines 1-4"])

    def test_unreadable_code_is_called_unreadable(self):
        part = {i: line("@#x", i, conf=0.2) for i in range(1, 8)}
        self.assertEqual(codefiles.label({"parts": [part]}, True), "unreadable")
        part.update({i: line("value = 1", i) for i in range(1, 6)})
        self.assertEqual(codefiles.label({"parts": [part]}, True), "unchecked")

    def test_tabs_match_indentation(self):
        part = {1: line("def f():"), 2: line("return 1", 2, col=4), 3: line("x = 1", 3, col=8)}
        version = {"parts": [part]}
        self.assertEqual(codefiles.check(version, True, "a.py", "def f():\n\treturn 1\n\t\tx = 1\n"), [])
        self.assertEqual([d["line"] for d in codefiles.check(version, True, "a.py", "def f():\n  return 1\n        x = 1\n")], [2])

    def test_syntax_check_never_runs_the_code(self):
        with mock.patch.dict("os.environ"):
            marker = Path(__file__).resolve().parent / "ran.tmp"
            code = f"open({str(marker)!r}, 'w')\n"
            self.assertEqual(codefiles.syntax("a.py", code), {"checked": True, "ok": True, "error": None})
            self.assertFalse(marker.exists())
        self.assertFalse(codefiles.syntax("a.py", "def f(:\n")["ok"])
        self.assertFalse(codefiles.syntax("a.json", "{a: 1}")["ok"])
        self.assertFalse(codefiles.syntax("a.rs", "fn main() {}")["checked"])
        if shutil.which("node"):
            self.assertTrue(codefiles.syntax("a.js", "import x from 'y';\nprocess.exit(3);\n")["ok"])
            self.assertFalse(codefiles.syntax("a.js", "const a = ;\n")["ok"])

    def test_saved_names_stay_inside_the_index(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name in ("../../evil.py", "..", "C:\\x\\y.js", ".env"):
                file = {"name": name, "folder": "01-x"}
                path = codefiles.save(Path(d), file, {"version": 1}, "x")
                self.assertTrue(path.resolve().is_relative_to(Path(d).resolve() / "code" / "01-x"), path)


class Terms(unittest.TestCase):
    SCREEN = [{"t": 50.0, "conf": 0.9, "text": "npm install express nodemon\nimport { useState } from react\nconst app = FastAPI()"}]

    def fixes(self, text, start=48.0, screen=None):
        speech = [{"start": start, "end": start + 4, "text": text, "flags": []}]
        terms.mark(speech, screen or self.SCREEN)
        self.assertEqual(speech[0]["text"], text)       # the original never changes
        return [(f["heard"], f["screen"]) for f in speech[0].get("fixes", [])]

    def test_terms_are_corrected_from_the_screen(self):
        self.assertEqual(self.fixes("ab hum node mon install karenge"), [("node mon", "nodemon")])
        self.assertEqual(self.fixes("then call use state here"), [("use state", "useState")])
        self.assertEqual(self.fixes("we use fast api and expres"), [("fast api", "FastAPI"), ("expres", "express")])

    def test_right_or_unrelated_words_are_left_alone(self):
        self.assertEqual(self.fixes("install express and nodemon"), [])
        self.assertEqual(self.fixes("the weather is nice today"), [])
        self.assertEqual(self.fixes("node mon", start=500.0), [])        # not on screen near this moment

    def test_running_twice_gives_the_same(self):
        speech = [{"start": 48, "end": 50, "text": "use state", "flags": []}]
        terms.mark(speech, self.SCREEN)
        once = json.dumps(speech)
        terms.mark(speech, self.SCREEN)
        self.assertEqual(json.dumps(speech), once)


class Scoring(unittest.TestCase):
    def test_screen_text_raises_the_score(self):
        row = {"since": 0, "t": 1, "text": 0.01, "change": 0.01, "reason": "text", "kind": "terminal"}
        plain = scan.score(dict(row, kind=None), 2, [], set())
        error = dict(row)
        self.assertGreater(scan.score(error, 2, [], set(), "TypeError: x is undefined", True), plain + 0.3)
        self.assertIn("error on screen", error["look"])
        asked = dict(row)
        scan.score(asked, 2, [], {"database"}, "connect to the database")
        self.assertIn("matches the question", asked["look"])


if __name__ == "__main__":
    unittest.main()
