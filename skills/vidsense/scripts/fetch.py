"""Download a video from a URL with yt-dlp, in steps that can be interrupted."""
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import captions
import netguard
import redact

ASK = " Please attach the video file instead."
BOT_CHECK = r"not a bot|captcha|429|too many requests"
REASONS = (  # first match wins
    (BOT_CHECK, "The site asked for a bot check or is limiting requests."),
    (r"drm", "The video is DRM protected."),
    (r"private video|sign in|log ?in|members.only|cookies|account|password", "The video needs a login."),
    (r"country|region|geo", "The site does not offer this video in this location."),
    (r"live event|is_live|premieres? in", "Live streams are not supported."),
    (r"unsupported url|no video", "No supported video was found at this address."),
    (r"404|not found|unavailable|removed", "The video is unavailable or was removed."),
    (r"http error 403", "The site refused to send the video (error 403). Sites such as YouTube often refuse cloud computers; the same "
                        "link may work in Claude Code on the user's own computer."),
    (r"tunnel connection failed|403|forbidden", "This environment or the site refused the connection."),
    (r"resolve|timed out|unreachable|refused|502", "The site could not be reached."),
)


class UrlError(Exception):
    """The address itself is not allowed."""


def ytdlp_command():
    if shutil.which("yt-dlp"):
        return [shutil.which("yt-dlp")]
    if importlib.util.find_spec("yt_dlp"):
        return [sys.executable, "-m", "yt_dlp"]
    return None


def canonical(url):
    """One form per YouTube video, so any link to it finds the same index. Other URLs stay as they are."""
    u = urlsplit(url)
    host = (u.hostname or "").removeprefix("www.").removeprefix("m.")
    video = None
    if host == "youtu.be":
        video = u.path.strip("/")
    elif host == "youtube.com":
        parts = u.path.strip("/").split("/")
        video = parts[1] if len(parts) == 2 and parts[0] in ("shorts", "embed") else parse_qs(u.query).get("v", [""])[0]
    if video and re.fullmatch(r"[\w-]{11}", video):
        return f"https://www.youtube.com/watch?v={video}"
    return url


def check_url(url):
    try:
        u = urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        raise UrlError("This is not a valid URL.") from None
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UrlError("Only http and https addresses are supported.")
    try:
        netguard.check(u.hostname, port, u.scheme)
    except netguard.Blocked:
        raise UrlError("This address is on a private or local network, so it was not opened.") from None
    except OSError:
        pass  # the download reports an unreachable site


def last_error(log):
    return ([line for line in log.splitlines() if "ERROR" in line] or [log])[-1]


def explain(log):
    for pattern, sentence in REASONS:
        if re.search(pattern, last_error(log), re.I):
            return sentence + ASK
    return "The video could not be downloaded." + ASK


def allow_name(host):
    """What to allow in the network settings. YouTube uses a new server name every time."""
    return "*.googlevideo.com" if host.endswith(".googlevideo.com") else host


def js_runtime():
    """YouTube needs a JavaScript runtime. yt-dlp only looks for Deno by itself, so offer Node when that is what exists."""
    return ["--js-runtimes", "node"] if not shutil.which("deno") and shutil.which("node") else []


def safe_args(proxy, cookies):
    """Options every call must have."""
    return ["--ignore-config", "--no-plugin-dirs", "--no-cookies-from-browser", "--proxy", proxy, "--no-progress",
            "--downloader", "native", *js_runtime(), "--retries", "3", "--socket-timeout", "20",
            *(["--cookies", str(cookies)] if cookies else [])]


def ytdlp_args(url, folder, proxy, cookies):
    return [*safe_args(proxy, cookies), "--no-playlist", "--continue", "--match-filters", "!is_live",
            "-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b", "--merge-output-format", "mkv",
            "--postprocessor-args", "Merger+ffmpeg:-fflags +bitexact",  # same download, same hash
            "--write-info-json", "--paths", str(folder), "-o", "video.%(ext)s",
            "--", url]


def stop(process):
    """Stop yt-dlp and any ffmpeg it started, so nothing keeps writing after we return."""
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(10)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL) if os.name == "posix" else process.kill()
        process.wait()


def finished_file(folder):
    return next((p for p in folder.iterdir() if re.fullmatch(r"video\.(?!part$|ytdl$)[a-z0-9]{2,5}", p.name)), None)


def run_ytdlp(make_args, deadline, cookies):
    """Run yt-dlp behind the guard. Returns (exit code or None when out of time, log, guard)."""
    with tempfile.TemporaryDirectory() as tmp, netguard.Guard() as guard:
        if cookies:  # yt-dlp rewrites cookie files, so give it a copy
            cookies = shutil.copyfile(cookies, Path(tmp, "cookies.txt"))
        # Every connection must go through the guard, so no exceptions to the proxy.
        env = {k: v for k, v in os.environ.items() if k.lower() != "no_proxy"}
        with open(Path(tmp, "log"), "w+", encoding="utf-8", errors="replace") as log:
            process = subprocess.Popen(ytdlp_command() + make_args(guard.url, cookies),
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                       start_new_session=os.name == "posix")
            try:
                process.wait(max(1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                return None, "", guard
            finally:
                if process.poll() is None:
                    stop(process)
            log.seek(0)
            return process.returncode, log.read(), guard


def download(url, folder, deadline, cookies=None):
    """Returns ("done", info), ("partial", None) or ("failed", sentence or (sentence, host to allow))."""
    code, text, guard = run_ytdlp(lambda proxy, jar: ytdlp_args(url, folder, proxy, jar), deadline, cookies)
    if code is None:
        return "partial", None
    if guard.blocked:
        return "failed", "The address led to a private or local network, so it was blocked." + ASK
    if code and guard.refused and not re.search(BOT_CHECK, last_error(text), re.I):   # then the site itself said no
        return "failed", ("The network settings here block the server that stores this video." + ASK, allow_name(guard.refused[-1]))
    if code:
        return "failed", explain(text)
    if not finished_file(folder):
        return "failed", "No recorded video was found at this address. Live streams are not supported." + ASK
    info = {}
    info_file = folder / "video.info.json"
    if info_file.exists():
        raw = json.loads(info_file.read_text(encoding="utf-8"))
        info = {"platform": raw.get("extractor_key"), "platform_id": raw.get("id"), "title": redact.mask(raw.get("title"))[0]}
        if info["platform"] == "Generic":   # a plain link: its id and title can hold signed, private parts
            name = unquote(urlsplit(url).path.rstrip("/").split("/")[-1])
            info.update(platform_id=None, title=name or urlsplit(url).hostname)
        chosen = captions.choose_tracks(raw)
        info["captions"], info["caption_note"] = chosen["tracks"], chosen["note"]
    return "done", info


def get_captions(folder, info, deadline, cookies=None):
    """Download the chosen caption tracks. A failure is noted, because the video itself is still usable."""
    info_file, out = folder / "video.info.json", folder / "captions"
    for track in info.get("captions", []) if info_file.exists() else []:
        def args(proxy, jar):
            return [*safe_args(proxy, jar), "--skip-download", "--load-info-json", str(info_file),
                    "--write-subs" if track["kind"] == "human" else "--write-auto-subs",
                    "--sub-langs", re.escape(track["key"]), "--sub-format", "vtt/srt/best",
                    "--paths", str(out), "-o", "subtitle:" + track["kind"]]
        run_ytdlp(args, max(deadline, time.monotonic() + 15), cookies)
        files = list(out.glob(track["kind"] + ".*"))
        for f in files:
            f.write_bytes(redact.file_text(f.read_bytes()))
        if not any(captions.parse(captions.decode(f.read_bytes())) for f in files):
            for f in files:
                f.unlink()
            info["caption_note"] = f"The {track['kind']} captions ({track['key']}) could not be downloaded."
    info_file.unlink(missing_ok=True)  # it holds signed links we do not need
