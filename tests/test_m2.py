"""M2 tests: captions, voice detection, transcription, flags.

Tests with real speech run only when VIDSENSE_TEST_SPEECH points to a folder with
models/small/ and clips ur.wav, hi.wav, en.wav. They need no network.
"""
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_m0 import FFMPEG, make_clip  # noqa: E402
from test_m1 import ALL, Home, Site  # noqa: E402

import captions  # noqa: E402
import fetch  # noqa: E402
import index_store as store  # noqa: E402
import speech  # noqa: E402
import vidsense  # noqa: E402

REAL = os.environ.get("VIDSENSE_TEST_SPEECH")
SRT = "1\n00:00:00,100 --> 00:00:00,600\nنمستے <i>npm install</i>\n\n2\n00:00:00,600 --> 00:00:00,900\nA &amp; B\n"


def segment(text, **kw):
    return {"start": 0.0, "end": 1.0, "text": text, "avg_logprob": -0.2, "no_speech_prob": 0.0,
            "compression_ratio": 1.2, **kw}


class FakeEngine:
    """Stands in for Whisper: each window gives the next scripted language and segments."""

    def __init__(self, script):
        self.script, self.used = list(script), []

    def detect(self, audio):
        return self.script[0][0]

    def transcribe(self, audio, language):
        self.used.append(language)
        return self.script.pop(0)[1]


class Captions(unittest.TestCase):
    def test_srt_and_vtt(self):
        rows = captions.parse(SRT)
        self.assertEqual([r["text"] for r in rows], ["نمستے npm install", "A & B"])
        self.assertEqual((rows[0]["start"], rows[0]["end"]), (0.1, 0.6))
        vtt = "WEBVTT\n\nNOTE hidden\n\n01:02.500 --> 01:04.000 align:start\nhi\n\n1:00:00.000 --> 1:00:01.000\nlater\n"
        self.assertEqual([(r["start"], r["text"]) for r in captions.parse(vtt)], [(62.5, "hi"), (3600.0, "later")])

    def test_rolling_auto_captions_are_not_repeated(self):
        vtt = ("WEBVTT\n\n00:00.000 --> 00:02.000\nhello world\n\n00:02.000 --> 00:02.010\nhello world\n\n"
               "00:02.010 --> 00:04.000\nhello world\nnext<00:03.000><c> line</c>\n")
        self.assertEqual([r["text"] for r in captions.parse(vtt, rolling=True)], ["hello world", "next line"])

    def test_human_repetition_is_kept(self):
        vtt = "WEBVTT\n\n00:00.000 --> 00:01.000\nno\n\n00:01.000 --> 00:02.000\nno\n"
        self.assertEqual(len(captions.parse(vtt)), 2)

    def test_track_choice_never_takes_a_translation(self):
        auto = {"ur-orig": [{"url": "a"}], "ur": [{"url": "a"}], "en": [{"url": "a?tlang=en"}]}
        pick = captions.choose_tracks
        got = pick({"language": "ur", "subtitles": {"en": [{}], "ur": [{}], "live_chat": [{}]}, "automatic_captions": auto})
        self.assertEqual([(t["key"], t["kind"]) for t in got["tracks"]], [("ur", "human"), ("ur-orig", "auto")])
        got = pick({"language": "ur", "subtitles": {"en": [{}]}, "automatic_captions": auto})
        self.assertEqual([t["kind"] for t in got["tracks"]], ["auto"])
        self.assertIn("en", got["note"])
        got = pick({"language": None, "subtitles": {"en": [{}]}, "automatic_captions": {"en": [{"url": "x?tlang=en"}]}})
        self.assertEqual(got["tracks"], [])
        self.assertIn("unknown", got["note"])

    def test_a_dubbed_video_uses_the_captions_of_the_downloaded_audio(self):
        # Real case: a YouTube Short with 20 automatic dubs. Each dub has an "-orig" track, and Arabic came first.
        dubs = {k: [{"url": "x?lang=" + k}] for k in ("ar-orig", "ar", "en", "bn-orig", "en-orig", "hi-orig")}
        pick = captions.choose_tracks
        got = pick({"language": "en-US", "automatic_captions": dubs})
        self.assertEqual([(t["key"], t["lang"]) for t in got["tracks"]], [("en-orig", "en")])
        got = pick({"language": "en-US", "subtitles": {"ar": [{}], "en": [{}]}, "automatic_captions": dubs})
        self.assertEqual([t["key"] for t in got["tracks"]], ["en", "en-orig"])
        got = pick({"language": None, "subtitles": {"ar": [{}]}, "automatic_captions": dubs})
        self.assertEqual(got["tracks"], [])
        self.assertIn("dubs", got["note"])
        translated = {**dubs, "fr": [{"url": "x?lang=uk&tlang=fr"}]}
        self.assertEqual(pick({"language": "fr", "automatic_captions": translated})["tracks"], [])

    def test_regional_variant_matches(self):
        got = captions.choose_tracks({"language": "en", "subtitles": {"en-GB": [{}]}})
        self.assertEqual(got["tracks"][0]["key"], "en-GB")


class Flags(unittest.TestCase):
    def test_each_warning_sign(self):
        f = speech.flags
        self.assertEqual(f(segment("fine words here"), []), [])
        self.assertIn("low_confidence", f(segment("x", avg_logprob=-1.3), []))
        self.assertIn("maybe_no_speech", f(segment("x", no_speech_prob=0.8), []))
        self.assertIn("high_compression", f(segment("x", compression_ratio=3.0), []))
        self.assertIn("repeated", f(segment("thank you thank you thank you thank you"), []))
        self.assertIn("repeated", f(segment("Thanks."), ["thanks", "Thanks!"]))
        self.assertEqual(f(segment("npm npm install"), ["other", "npm npm install"]), [])

    def test_hindi_and_urdu_do_not_alternate(self):
        pick = speech.pick_language
        self.assertEqual(pick({"ur": .6, "hi": .3, "en": .1}, None, {"hi": 9.0, "en": 50.0}), ("hi", 0.9, "ur"))
        self.assertEqual(pick({"hi": .9, "ur": .05, "en": .05}, ["ur", "en"], {})[0], "ur")
        self.assertEqual(pick({"en": .9, "hi": .1}, None, {"hi": 9.0}), ("en", 0.9, None))

    def test_long_pieces_are_split_for_exact_times(self):
        words = [(i * 0.5, i * 0.5 + 0.4, f" w{i}" + ("،" if i in (3, 9) else "۔" if i == 15 else "")) for i in range(60)]
        got = speech.split_long(words)
        self.assertEqual("".join(p[2] for p in got), "".join(w[2] for w in words))      # nothing is lost
        self.assertEqual([p[1] for p in got[:2]], [4.9, 7.9])       # the comma at 2 s comes too early
        self.assertTrue(all(b - a <= 12.5 for a, b, _ in got))
        self.assertEqual(speech.split_long([]), [])

    def test_repeating_the_example_is_invented_speech(self):
        self.assertTrue(speech.echoes("GitHub repository खोलेंगे और config.py में", "hi"))
        self.assertTrue(speech.echoes(speech.EXAMPLE["ur"], "ur"))
        for text in ("اس ویڈیو میں ہم ایک ایپ بنائیں گے", "npm install express لکھیں", "GitHub repository کھولیں"):
            self.assertFalse(speech.echoes(text, "ur"), text)
        self.assertFalse(speech.echoes("Create a React component", "en"))

    def test_turbo_may_name_hindi_or_urdu_when_it_is_clear(self):
        pick = speech.pick_language
        self.assertEqual(pick({"ur": .95, "hi": .04}, None, {}, sharp=True)[::2], ("ur", None))
        self.assertEqual(pick({"ur": .95, "hi": .04}, None, {"hi": 9.0}, sharp=True)[::2], ("hi", "ur"))
        self.assertEqual(pick({"hi": .49, "ur": .49}, None, {}, sharp=True)[2] is None, False)

    def test_windows(self):
        w = speech.windows([[0, 6], [6.5, 12], [14, 15], [40, 60], [60.2, 80]])
        self.assertEqual(w, [[0, 12], [14, 15], [40, 60], [60.2, 80]])
        self.assertTrue(all(b - a <= speech.MAX_WINDOW for a, b in w))


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class SpeechStage(Home):
    """Everything except the model itself."""

    def setUp(self):
        super().setUp()
        self.clip = self.dir / "a.mp4"
        make_clip(self.clip, args=["-f", "lavfi", "-i", "sine=duration=1", "-shortest"])

    def go(self, *args, script=None, regions=((0, 0.3), (5, 5.4)), command="run", target=None):
        self.engine = FakeEngine(script or [])
        with mock.patch.object(speech, "available", lambda home, want=None: "small" if script is not None else "none"), \
                mock.patch.object(speech, "load_engine", lambda home, name: self.engine), \
                mock.patch.object(speech, "read_audio", lambda *a: numpy.ones(1, "float32")), \
                mock.patch.object(speech, "find_voice", lambda audio: [list(r) for r in regions]):
            return vidsense.execute([command, str(target or self.clip), *map(str, args)])

    def rows(self, out):
        text = (self.home / out["id"] / "speech.jsonl").read_text(encoding="utf-8")
        return [json.loads(x) for x in text.splitlines()]

    TWO = [({"hi": .6, "ur": .3}, [segment("ab hum npm install karenge")]), ({"en": .99}, [segment("done", avg_logprob=-2)])]

    def test_language_per_segment(self):
        code, out = self.go(script=self.TWO)
        self.assertEqual(code, 0, out)
        rows = self.rows(out)
        self.assertEqual([r["lang"] for r in rows], ["hi", "en"])
        self.assertEqual((rows[0]["lang_alt"], rows[1]["start"], rows[0]["source"]), ("ur", 5.0, "local-asr"))
        self.assertEqual((rows[1]["flags"], out["speech"]["flagged"]), (["low_confidence"], 1))
        self.assertTrue(any("Hindi or Urdu" in n for n in out["speech"]["notes"]))

    def test_language_hint_limits_the_choice_and_redoes_only_speech(self):
        first = self.go(script=self.TWO)[1]
        out = self.go("--languages", "ur,en", script=self.TWO)[1]
        self.assertEqual([r["lang"] for r in self.rows(out)], ["ur", "en"])
        self.assertEqual((first["id"], out["reused"]), (out["id"], ["metadata", "voice", "scan", "text", "code"]))
        self.assertFalse(any("Hindi or Urdu" in n for n in out["speech"]["notes"]))
        self.assertEqual(self.go(script=[])[1]["reused"], ALL)   # hint is remembered

    def test_bad_language_hint(self):
        self.assertEqual(self.go("--languages", "urdu!", script=[])[0], 2)

    def test_no_voice_means_speech_none(self):
        out = self.go(script=[], regions=())[1]
        self.assertEqual((out["speech"]["status"], self.rows(out)), ("none", []))

    def test_resume_does_not_repeat_windows(self):
        script = [({"en": 1.0}, [segment(f"line {i}")]) for i in range(3)]
        regions = ((0, .3), (5, 5.3), (10, 10.3))
        out, done = self.go("--time-budget", "0", script=script, regions=regions)[1], 0
        for _ in range(30):
            left = script[done:]
            code, out = self.go("--time-budget", "0", script=left, regions=regions, command="resume", target=out["id"])
            done += len(self.engine.used)
            if code == 0:
                break
        self.assertEqual((code, done), (0, 3))
        self.assertEqual([r["text"] for r in self.rows(out)], ["line 0", "line 1", "line 2"])
        self.assertEqual([r["id"] for r in self.rows(out)], ["s001", "s002", "s003"])

    def test_without_a_model_it_says_so_then_upgrades(self):
        out = self.go()[1]
        self.assertEqual(out["speech"]["status"], "unavailable")
        self.assertIn("not transcribed", out["speech"]["reason"])
        out = self.go(script=self.TWO)[1]
        self.assertEqual(out["speech"]["status"], "transcribed")
        self.assertEqual(self.go()[1]["reused"], ALL)   # losing the model keeps the result

    def test_speech_model_can_be_changed(self):
        first = self.go(script=self.TWO)[1]
        self.assertEqual(self.go("--speech-model", "turbo", script=self.TWO)[0], 3)     # not downloaded
        self.engine = FakeEngine(self.TWO)
        with mock.patch.object(speech, "available", lambda home, want=None: want), \
                mock.patch.object(speech, "load_engine", lambda home, name: self.engine), \
                mock.patch.object(speech, "read_audio", lambda *a: numpy.ones(1, "float32")), \
                mock.patch.object(speech, "find_voice", lambda audio: [[0, .3], [5, 5.4]]):
            out = vidsense.execute(["run", str(self.clip), "--speech-model", "turbo"])[1]
        self.assertEqual((out["id"], out["speech"]["model"], out["reused"]), (first["id"], "turbo", ["metadata", "scan", "text", "code"]))

    def test_silent_audio_without_a_model(self):
        make_clip(self.dir / "s.mp4", args=["-f", "lavfi", "-i", "anullsrc", "-shortest"])
        self.assertEqual(self.go(target=self.dir / "s.mp4")[1]["speech"]["status"], "none")

    def test_user_subtitles_win(self):
        sub = self.dir / "x.srt"
        sub.write_text(SRT, encoding="utf-8")
        out = self.go("--subtitles", sub, script=self.TWO)[1]
        self.assertEqual((out["speech"]["status"], out["speech"]["source"], self.engine.used), ("captions", "user", []))
        self.assertEqual(self.rows(out)[0]["text"], "نمستے npm install")
        sub.write_text("nothing here")
        self.assertEqual(self.go("--subtitles", sub)[0], 2)


class Model(Home):
    """Model download: resumes, verifies, and never runs by itself."""

    def setUp(self):
        super().setUp()
        self.data = os.urandom(300_000)
        data, requests = self.data, []
        self.requests = requests

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                start = int((self.headers.get("Range") or "bytes=0-").split("=")[1].split("-")[0])
                requests.append(start)
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                self.wfile.write(data[start:])
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        spec = {"base": {"url": f"http://127.0.0.1:{srv.server_port}/",
                         "files": {"model.bin": (len(data), hashlib.sha256(data).hexdigest())}}}
        for p in (mock.patch.object(speech, "MODELS", spec),
                  mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})):
            p.start()
            self.addCleanup(p.stop)

    def test_resumes_and_verifies(self):
        folder = self.home / "models" / "base"
        folder.mkdir(parents=True)
        (folder / "model.bin.part").write_bytes(self.data[:100_000])
        self.assertFalse(speech.model_ready(self.home, "base"))
        self.assertTrue(speech.get_model(self.home, "base", float("inf")))
        self.assertEqual(self.requests, [100_000])
        self.assertTrue(speech.model_ready(self.home, "base"))

    def test_damaged_download_is_refused(self):
        folder = self.home / "models" / "base"
        folder.mkdir(parents=True)
        (folder / "model.bin.part").write_bytes(b"x" * 100_000)
        with self.assertRaises(speech.ModelError):
            speech.get_model(self.home, "base", float("inf"))
        self.assertFalse(speech.model_ready(self.home, "base"))
        self.assertEqual(list(folder.iterdir()), [])

    def test_time_budget(self):
        """Even with no time left, each call must get further, and finish in the end."""
        results = [speech.get_model(self.home, "base", 0) for _ in range(3)]
        self.assertEqual((results[0], results[-1]), (False, True))
        self.assertTrue(speech.model_ready(self.home, "base"))


@unittest.skipUnless(FFMPEG and fetch.ytdlp_command(), "ffmpeg and yt-dlp needed")
class SiteCaptions(Site):
    """A page with a human caption track, served on loopback."""
    page = '<html><video src="v.mp4"><track kind="subtitles" srclang="en" src="en.vtt"></video></html>'

    def setUp(self):
        super().setUp()
        site = self.dir / "site"
        (site / "p.html").write_text(self.page)
        (site / "en.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nhello from a human\n")

    def test_human_captions_used_when_language_is_known(self):
        real = captions.choose_tracks
        with mock.patch.object(captions, "choose_tracks", lambda raw: real({**raw, "language": "en"})):
            code, out = self.call("run", self.url("p.html"))
        self.assertEqual(code, 0, out)
        self.assertEqual((out["speech"]["status"], out["speech"]["source"]), ("captions", "human"))
        self.assertIn("hello from a human", (self.home / out["id"] / "speech.jsonl").read_text())

    def test_captions_in_unknown_spoken_language_are_not_used(self):
        out = self.call("run", self.url("p.html"))[1]
        self.assertNotEqual(out["speech"]["source"], "human")
        self.assertTrue(any("unknown" in n for n in out["speech"]["notes"]), out)


@unittest.skipUnless(FFMPEG and speech.installed(), "faster-whisper needed")
class RealVoiceDetection(Home):
    def test_t1_t2_silence_music_and_noise_give_no_voice(self):
        for src in ("anullsrc", "anoisesrc=a=0.3:c=pink",
                    "aevalsrc='0.4*sin(2*PI*(220*pow(2,floor(mod(t*4,12))/12))*t)*exp(-4*mod(t,0.25))+0.2*sin(2*PI*110*t)'",
                    "aevalsrc='0.2*(sin(2*PI*261*t)+sin(2*PI*329*t)+sin(2*PI*392*t))*exp(-3*mod(t,0.5))'"):
            p = self.dir / "m.wav"
            subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", src, "-t", "20", str(p)], check=True)
            self.assertEqual(speech.find_voice(speech.read_audio(p, 0, 20)), [], src)

    def test_silence_is_not_the_same_as_sounds_without_a_voice(self):
        for src, wanted in (("anullsrc", "silent"), ("sine=440", "other sounds")):
            make_clip(self.dir / "s.mp4", args=["-f", "lavfi", "-i", src, "-shortest"])
            manifest = {"media": {"has_audio": True, "duration_s": 1}, "settings": {"speech_model": "small"}, "source": {}, "stages": {}}
            ctx, progress = {"video": self.dir / "s.mp4", "dir": self.dir, "manifest": manifest}, {}
            list(speech.voice(ctx, progress))
            manifest["stages"]["voice"] = {"progress": progress}
            list(speech.speech(ctx, {}))
            self.assertIn(wanted, manifest["speech"]["reason"])


@unittest.skipUnless(FFMPEG and REAL and speech.installed(), "VIDSENSE_TEST_SPEECH not set")
class RealSpeech(Home):
    def setUp(self):
        super().setUp()
        (self.home / "models").mkdir(parents=True)
        shutil.copytree(Path(REAL, "models/small"), self.home / "models/small", copy_function=os.link)

    def movie(self, *names):
        inputs = [x for n in names for x in ("-i", str(Path(REAL, n + ".wav")))]
        chain = "".join(f"[{i + 1}:a]aresample=16000,apad=pad_dur=2[a{i}];" for i in range(len(names)))
        chain += "".join(f"[a{i}]" for i in range(len(names))) + f"concat=n={len(names)}:v=0:a=1[a]"
        out = self.dir / "movie.mp4"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=s=160x120:r=5", *inputs, "-filter_complex",
                        chain, "-map", "0:v", "-map", "[a]", "-shortest", str(out)], check=True)
        return out

    def check(self, first, hint):
        code, out = vidsense.execute(["run", str(self.movie(first, "en")), "--languages", hint, "--time-budget", "300"])
        self.assertEqual(code, 0, out)
        rows = [json.loads(x) for x in (self.home / out["id"] / "speech.jsonl").read_text(encoding="utf-8").splitlines()]
        langs = [r["lang"] for r in rows]
        self.assertEqual((langs[0], langs[-1]), (first, "en"), rows)

    def test_urdu_then_english(self):
        self.check("ur", "ur,en")

    def test_hindi_then_english(self):
        self.check("hi", "hi,en")


if __name__ == "__main__":
    unittest.main()
