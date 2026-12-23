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
from urllib.parse import parse_qs, urlsplit

import netguard

ASK = " Please attach the video file instead."
REASONS = (  # first match wins
    (r"not a bot|captcha|429|too many requests", "The site asked for a bot check or is limiting requests."),
    (r"drm", "The video is DRM protected."),
    (r"private video|sign in|log ?in|members.only|cookies|account|password", "The video needs a login."),
    (r"country|region|geo", "The site does not offer this video in this location."),
    (r"live event|is_live|premieres? in", "Live streams are not supported."),
    (r"unsupported url|no video", "No supported video was found at this address."),
    (r"404|not found|unavailable|removed", "The video is unavailable or was removed."),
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


def explain(log):
    errors = [line for line in log.splitlines() if "ERROR" in line] or [log]
    for pattern, sentence in REASONS:
        if re.search(pattern, errors[-1], re.I):
            return sentence + ASK
    return "The video could not be downloaded." + ASK


def ytdlp_args(url, folder, proxy, cookies):
    args = ["--ignore-config", "--no-plugin-dirs", "--no-cookies-from-browser", "--no-playlist", "--no-progress",
            "--newline", "--continue", "--proxy", proxy, "--downloader", "native", "--retries", "3",
            "--socket-timeout", "20", "--match-filters", "!is_live",
            "-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b", "--merge-output-format", "mkv",
            "--postprocessor-args", "Merger+ffmpeg:-fflags +bitexact",  # same download, same hash
            "--write-info-json", "--paths", str(folder), "-o", "video.%(ext)s"]
    return args + (["--cookies", str(cookies)] if cookies else []) + ["--", url]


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


def download(url, folder, deadline, cookies=None):
    """Returns ("done", info), ("partial", None) or ("failed", sentence)."""
    with tempfile.TemporaryDirectory() as tmp, netguard.Guard() as guard:
        if cookies:  # yt-dlp rewrites cookie files, so give it a copy
            cookies = shutil.copyfile(cookies, Path(tmp, "cookies.txt"))
        # Every connection must go through the guard, so no exceptions to the proxy.
        env = {k: v for k, v in os.environ.items() if k.lower() != "no_proxy"}
        with open(Path(tmp, "log"), "w+", encoding="utf-8", errors="replace") as log:
            process = subprocess.Popen(ytdlp_command() + ytdlp_args(url, folder, guard.url, cookies),
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                       start_new_session=os.name == "posix")
            try:
                process.wait(max(1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                return "partial", None
            finally:
                if process.poll() is None:
                    stop(process)
            log.seek(0)
            text = log.read()
    if guard.blocked:
        return "failed", "The address led to a private or local network, so it was blocked." + ASK
    if process.returncode:
        return "failed", explain(text)
    if not finished_file(folder):
        return "failed", "No recorded video was found at this address. Live streams are not supported." + ASK
    info = {}
    info_file = folder / "video.info.json"
    if info_file.exists():
        raw = json.loads(info_file.read_text(encoding="utf-8"))
        info = {"platform": raw.get("extractor_key"), "platform_id": raw.get("id"), "title": raw.get("title")}
        info_file.unlink()  # it holds signed links we do not need
    return "done", info
