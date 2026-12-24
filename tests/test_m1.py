"""M1 tests: ingest, index, resume, delete, URL safety. Only loopback connections are made."""
import functools
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_m0 import FFMPEG, SCRIPTS, Temp, cli, make_clip  # noqa: E402

import fetch  # noqa: E402
import index_store as store  # noqa: E402
import ingest  # noqa: E402
import netguard  # noqa: E402
import vidsense  # noqa: E402

YTDLP = fetch.ytdlp_command()
ALL = [s.name for s in vidsense.STAGES]


class Home(Temp):
    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        patch = mock.patch.dict(os.environ, {"VIDSENSE_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *args):
        code, out, err = cli(*args, home=self.home)
        return code, json.loads(out), err


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class Ingest(Home):
    def test_t12_vertical_phone_video_unicode_name(self):
        make_clip(self.dir / "flat.mp4")
        phone = self.dir / "میری ویڈیو 📱 'x'.mov"
        subprocess.run([FFMPEG, "-v", "error", "-display_rotation:v:0", "90", "-i", str(self.dir / "flat.mp4"),
                        "-c", "copy", str(phone)], check=True)
        code, out, err = self.run_cli("run", phone)
        self.assertEqual(code, 0, err)
        media = store.load(self.home, out["id"])["media"]
        self.assertEqual((media["width"], media["height"]), (240, 320))

    def test_variable_frame_rate_is_flagged(self):
        make_clip(self.dir / "v.mkv", args=["-vf", "select='not(mod(n,3))+lt(n,4)'", "-fps_mode", "vfr"])
        make_clip(self.dir / "c.mkv")
        self.assertTrue(ingest.probe(self.dir / "v.mkv")["variable_frame_rate"])
        self.assertFalse(ingest.probe(self.dir / "c.mkv")["variable_frame_rate"])

    def test_t13_corrupt_files(self):
        make_clip(self.dir / "ok.mp4")
        data = (self.dir / "ok.mp4").read_bytes()
        (self.dir / "cut.mp4").write_bytes(data[:len(data) // 2])
        (self.dir / "empty.mp4").write_bytes(b"")
        for name in ("cut.mp4", "empty.mp4"):
            code, out, _ = self.run_cli("run", self.dir / name)
            self.assertEqual(code, 2)
            self.assertIn("corrupt", out["error"])
        self.assertEqual(self.run_cli("list")[1]["indexes"], [])

    def test_cut_off_video_gets_a_warning(self):
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=20",
                        "-g", "10", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(self.dir / "f.mp4")], check=True)
        data = (self.dir / "f.mp4").read_bytes()
        (self.dir / "cut.mp4").write_bytes(data[:len(data) * 6 // 10])
        code, out, _ = self.run_cli("run", self.dir / "cut.mp4")
        self.assertEqual(code, 0)
        self.assertTrue(any("incomplete" in w for w in out["warnings"]), out)
        self.assertFalse(any("incomplete" in w for w in self.run_cli("run", self.dir / "f.mp4")[1]["warnings"]))

    def test_no_audio_is_reported(self):
        make_clip(self.dir / "a.mp4")
        self.assertTrue(any("no audio" in w for w in self.run_cli("run", self.dir / "a.mp4")[1]["warnings"]))


@unittest.skipUnless(FFMPEG, "ffmpeg needed")
class Index(Home):
    def setUp(self):
        super().setUp()
        self.clip = self.dir / "a.mp4"
        make_clip(self.clip)

    def test_same_content_is_reused_under_any_name(self):
        _, first, _ = self.run_cli("run", self.clip)
        shutil.copy(self.clip, self.dir / "b.mp4")
        _, second, _ = self.run_cli("run", self.dir / "b.mp4")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual((first["reused"], second["reused"]), ([], ALL))
        self.assertTrue(ingest.sha256(self.clip).startswith(first["id"]))

    def test_list_and_delete_never_touch_the_users_file(self):
        i = self.run_cli("run", self.clip)[1]["id"]
        listed = self.run_cli("list")[1]
        self.assertEqual(listed["indexes"][0]["id"], i)
        self.assertGreater(listed["total_mb"], 0)
        self.assertEqual(self.run_cli("delete", i)[0], 0)
        self.assertEqual(self.run_cli("list")[1]["indexes"], [])
        self.run_cli("run", self.clip)
        (self.home / "notes").mkdir()
        self.assertEqual(self.run_cli("delete", "--all")[1]["deleted"], [i])
        self.assertTrue((self.home / "notes").exists())
        self.assertTrue(self.clip.exists())

    def test_bad_ids_are_refused(self):
        victim = self.dir / "victim"
        victim.mkdir()
        for bad in ("../victim", str(victim), "..", "", "0" * 16):
            for command in ("delete", "resume"):
                self.assertEqual(self.run_cli(command, bad)[0], 2, (command, bad))
        self.assertTrue(victim.exists())

    def test_unknown_schema_is_refused(self):
        i = self.run_cli("run", self.clip)[1]["id"]
        path = self.home / i / "manifest.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "schema_version": 99}))
        for args in (("run", self.clip), ("resume", i)):
            code, out, _ = self.run_cli(*args)
            self.assertEqual(code, 2)
            self.assertIn("version", out["error"])
        self.assertEqual(self.run_cli("list")[0], 0)
        self.assertEqual(self.run_cli("delete", i)[0], 0)


class Stages(Home):
    """The resume engine, driven by fake stages so every interruption point is exact."""

    def setUp(self):
        super().setUp()
        self.log = []
        self.manifest = store.new("ab" * 32, {"type": "file"}, {})

        def slow(ctx, progress):
            while progress.get("n", 0) < 3:
                progress["n"] = progress.get("n", 0) + 1
                self.log.append(progress["n"])
                yield

        def last(ctx, progress):
            self.log.append("last")
            yield "done"
        self.stages = [store.Stage("slow", slow, uses=("x",)), store.Stage("last", last, needs=("slow",))]

    def go(self, budget, **settings):
        self.manifest = store.load(self.home, "ab" * 8) if (self.home / ("ab" * 8)).exists() else self.manifest
        self.manifest["settings"].update(settings)
        return store.run_stages(self.home, self.manifest, self.stages, time.monotonic() + budget)

    def test_stops_on_budget_and_continues_without_repeating(self):
        results = [self.go(0)[0] for _ in range(4)]
        self.assertEqual(self.log, [1, 2, 3, "last"])
        self.assertEqual(results, [False, False, False, True])
        self.assertTrue(self.go(0)[0])
        self.assertEqual(self.log, [1, 2, 3, "last"])

    def test_crash_keeps_finished_chunks(self):
        def crash(ctx, progress):
            for _ in good(ctx, progress):
                yield
                raise RuntimeError
        good = self.stages[0].fn
        self.stages[0].fn = crash
        with self.assertRaises(RuntimeError):
            self.go(99)
        self.stages[0].fn = good
        self.assertTrue(self.go(99)[0])
        self.assertEqual(self.log, [1, 2, 3, "last"])

    def test_changed_setting_redoes_only_affected_stages(self):
        self.go(99, x=1)
        self.assertEqual(self.go(99, unrelated=5)[1], ["slow", "last"])
        self.log.clear()
        self.assertEqual(self.go(99, x=2)[1], [])   # "last" needs "slow", so both run again
        self.assertEqual(self.log, [1, 2, 3, "last"])


class UrlSafety(Home):
    def test_blocked_addresses(self):
        for url in ("http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest", "http://10.0.0.1/",
                    "http://192.168.1.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://[64:ff9b::7f00:1]/",
                    "http://2130706433/", "http://0.0.0.0/", "http://metadata.google.internal/", "http://100.64.0.1/"):
            code, out, _ = self.run_cli("run", url)
            self.assertEqual(code, 2, url)
            self.assertIn("private", out["error"], url)

    def test_other_schemes_are_refused(self):
        for url in ("file:///etc/passwd", "ftp://example.com/a", "ytsearch:cats"):
            self.assertEqual(self.run_cli("run", url)[0], 2, url)

    def test_dns_name_pointing_inside_is_blocked(self):
        answer = [(2, 1, 6, "", ("10.1.2.3", 80))]
        with mock.patch.object(netguard.socket, "getaddrinfo", return_value=answer):
            with self.assertRaises(netguard.Blocked):
                netguard.resolve("innocent.example", 80)

    def test_mixed_dns_answers_are_blocked(self):
        answer = [(2, 1, 6, "", (ip, 80)) for ip in ("8.8.8.8", "127.0.0.1")]
        with mock.patch.object(netguard.socket, "getaddrinfo", return_value=answer):
            with self.assertRaises(netguard.Blocked):
                netguard.resolve("rebind.example", 80)

    def test_proxy_refuses_private_targets(self):
        with netguard.Guard() as g, mock.patch.dict(os.environ, {"NO_PROXY": "", "no_proxy": ""}):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": g.url, "https": g.url}))
            with self.assertRaises(urllib.error.HTTPError) as e:
                opener.open("http://127.0.0.1:9/")
            self.assertEqual(e.exception.code, 403)
            with self.assertRaises(OSError):
                opener.open("https://127.0.0.1:9/")

    def test_site_refused_by_the_environment_is_named(self):
        """A stand-in for the environment's own proxy, which refuses every site."""
        import socketserver

        class Refuse(socketserver.BaseRequestHandler):
            def handle(self):
                netguard.read_head(self.request)
                self.request.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Refuse) as outer:
            threading.Thread(target=outer.serve_forever, daemon=True).start()
            via = netguard.urlsplit(f"http://127.0.0.1:{outer.server_address[1]}")
            with mock.patch.object(netguard, "upstream", lambda scheme: via), netguard.Guard() as g, \
                    mock.patch.object(netguard, "resolve", side_effect=OSError):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": g.url}))
                with self.assertRaises(OSError):
                    opener.open("https://video.example/")
                self.assertEqual(g.refused, ["video.example"])
            outer.shutdown()

    def test_same_youtube_video_has_one_address(self):
        want = "https://www.youtube.com/watch?v=abcdefghijk"
        for u in ("https://youtu.be/abcdefghijk?t=5", "https://m.youtube.com/watch?list=1&v=abcdefghijk",
                  "https://www.youtube.com/shorts/abcdefghijk"):
            self.assertEqual(fetch.canonical(u), want)

    def test_a_bot_check_is_not_blamed_on_the_network_settings(self):
        guard = mock.Mock(blocked=[], refused=["www.google.com"])
        for log, word in (("ERROR: Sign in to confirm you’re not a bot", "bot check"),
                          ("ERROR: Tunnel connection failed: 403 Forbidden", "network settings")):
            with mock.patch.object(fetch, "run_ytdlp", return_value=(1, log, guard)):
                status, why = fetch.download("https://example.com/v", self.dir, 0)
            self.assertEqual(status, "failed")
            self.assertIn(word, why if isinstance(why, str) else why[0])

    def test_errors_are_one_sentence_and_ask_for_the_file(self):
        for log, word in (("ERROR: Sign in to confirm you’re not a bot", "bot"), ("ERROR: This video is DRM protected", "DRM"),
                          ("ERROR: Private video. Sign in", "login"), ("ERROR: Unsupported URL: x", "supported"),
                          ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "The site refused"),
                          ("ERROR: Tunnel connection failed: 403 Forbidden", "This environment or the site"),
                          ("ERROR: weird", "could not be downloaded")):
            text = fetch.explain(log)
            self.assertIn(word, text)
            self.assertIn("attach the video file", text)

    def test_browser_cookies_and_user_config_are_never_used(self):
        args = fetch.ytdlp_args("https://example.com/v", self.dir, "http://127.0.0.1:1", None)
        self.assertIn("--ignore-config", args)
        self.assertIn("--no-cookies-from-browser", args)
        self.assertNotIn("--cookies-from-browser", args)
        self.assertEqual(args[-2:], ["--", "https://example.com/v"])


class Server(http.server.SimpleHTTPRequestHandler):
    """Serves files with Range support, optional slowness and a redirect to a private address."""
    delay, sent, hits = 0, 0, 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).hits += 1
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/v.mp4")
            return self.end_headers()
        data = Path(self.translate_path(self.path.split('?')[0])).read_bytes()
        rng = self.headers.get("Range")
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Type", self.guess_type(self.path.split('?')[0]))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        if self.command == "HEAD":
            return
        for i in range(start, len(data), 16384):
            try:
                self.wfile.write(data[i:i + 16384])
            except OSError:
                return
            type(self).sent += len(data[i:i + 16384])
            time.sleep(self.delay)

    do_HEAD = do_GET


@unittest.skipUnless(FFMPEG and YTDLP, "ffmpeg and yt-dlp needed")
class Site(Home):
    """A loopback web server. Only the name video.test is allowed through."""

    def setUp(self):
        super().setUp()
        site = self.dir / "site"
        site.mkdir()
        make_clip(site / "v.mp4", size="1280x720", args=["-vf", "noise=alls=90:allf=t", "-b:v", "20M"])
        self.size = (site / "v.mp4").stat().st_size
        Server.delay = Server.sent = Server.hits = 0
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Server, directory=str(site)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.port = srv.server_port
        real = netguard.resolve

        def resolve(host, port):
            return [("127.0.0.1", port)] if host == "video.test" else real(host, port)
        for p in (mock.patch.object(netguard, "resolve", resolve),
                  mock.patch.object(netguard, "upstream", lambda scheme: None)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, *args):
        return vidsense.execute([str(a) for a in args])

    def url(self, path="v.mp4"):
        return f"http://video.test:{self.port}/{path}"


@unittest.skipUnless(FFMPEG and YTDLP, "ffmpeg and yt-dlp needed")
class Download(Site):
    """Real yt-dlp against the loopback server."""

    def test_download_reuse_and_cleanup(self):
        code, out = self.call("run", self.url())
        self.assertEqual(code, 0, out)
        source = store.load(self.home, out["id"])["source"]
        self.assertEqual(source["url"], self.url())
        self.assertEqual((source["title"], source["platform_id"]), ("v.mp4", None))
        hits = Server.hits
        again = self.call("run", self.url())
        self.assertEqual((again[0], again[1]["id"], Server.hits), (0, out["id"], hits))

    def test_interrupted_download_resumes(self):
        Server.delay = 0.04
        code, out = self.call("run", self.url(), "--time-budget", "4")
        self.assertEqual(code, 5, out)
        self.assertIn("resume", out["next"])
        self.assertLess(Server.sent, self.size)
        Server.delay = 0
        code, done = self.call("resume", out["id"])
        self.assertEqual(code, 0, done)
        self.assertLess(Server.sent, self.size * 1.5)             # continued, not restarted
        self.assertEqual(self.call("resume", out["id"])[1]["id"], done["id"])

    def test_redirect_to_private_address_is_blocked(self):
        with mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
            code, out = self.call("run", self.url("redirect"))
        self.assertEqual(code, 4)
        self.assertIn("private", out["error"])

    def test_signed_link_parts_are_not_stored_as_title(self):
        out = self.call("run", self.url("v.mp4?token=SECRET"))[1]
        self.assertEqual(out["source"]["title"], "v.mp4")

    def test_no_endless_retry_without_progress(self):
        Server.delay = 0
        with mock.patch.object(fetch, "download", return_value=("partial", None)):
            codes = [self.call("run", self.url())[0] for _ in range(3)]
        self.assertEqual(codes, [5, 5, 4])

    def test_cookie_file_is_not_modified(self):
        jar = self.dir / "c.txt"
        jar.write_text("# Netscape HTTP Cookie File\n")
        before = jar.read_bytes()
        self.assertEqual(self.call("run", self.url(), "--cookies", jar)[0], 0)
        self.assertEqual(jar.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
