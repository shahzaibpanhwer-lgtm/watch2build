"""Detect what this environment can do. Reports only; never installs anything."""
import ctypes
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fetch

HOSTS = ("pypi.org", "huggingface.co", "www.youtube.com", "redirector.googlevideo.com")
INSTALL = {
    "Darwin": "brew install ffmpeg",
    "Linux": "sudo apt install ffmpeg (or your distribution's equivalent)",
    "Windows": "winget install --id Gyan.FFmpeg --exact",
}


def run_tool(args, timeout=15):
    """Run a tool from an argument list. Returns (exit code or None, stdout, stderr)."""
    try:
        p = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "", str(e)


def check_tools():
    tools = {}
    for name, flag in (("ffmpeg", "-version"), ("ffprobe", "-version"),
                       ("tesseract", "--version"), ("yt-dlp", "--version")):
        command = fetch.ytdlp_command() if name == "yt-dlp" else [shutil.which(name)]
        tools[name] = {"ok": False}
        if command and command[0]:
            code, out, err = run_tool([*command, flag])
            lines = (out or err).strip().splitlines()
            tools[name] = {"ok": code == 0, "version": lines[0][:80] if lines else ""}
            if name == "tesseract" and code == 0:
                tools[name]["languages"] = run_tool([*command, "--list-langs"])[1].split("\n")[1:]
                tools[name]["languages"] = [x.strip() for x in tools[name]["languages"] if x.strip()]
    tools["js-runtime"] = {"ok": bool(shutil.which("deno") or shutil.which("node"))}
    tools["numpy"] = {"ok": importlib.util.find_spec("numpy") is not None}
    tools["faster-whisper"] = {"ok": importlib.util.find_spec("faster_whisper") is not None}
    return tools


def check_host(host):
    try:
        req = urllib.request.Request(f"https://{host}/", method="HEAD")
        with urllib.request.urlopen(req, timeout=6):
            return "answers"
    except urllib.error.HTTPError as e:
        return f"answers (HTTP {e.code})"
    except Exception as e:  # any failure is a result to report, not a crash
        text = str(getattr(e, "reason", e))
        return f"{'blocked' if '403' in text else 'unreachable'}: {text[:100]}"


def check_network(offline=False):
    if offline:
        return {h: "not checked" for h in HOSTS}
    with ThreadPoolExecutor(len(HOSTS)) as pool:
        return dict(zip(HOSTS, pool.map(check_host, HOSTS)))


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def cpu_count():
    try:
        n = len(os.sched_getaffinity(0))
    except AttributeError:
        n = os.cpu_count() or 1
    quota = _read("/sys/fs/cgroup/cpu.max").split()
    if len(quota) == 2 and quota[0].isdigit():
        n = min(n, max(1, int(quota[0]) // int(quota[1])))
    return n


def ram_gb():
    """Total and free RAM in GB. None means it could not be measured."""
    total = free = None
    system = platform.system()
    if system == "Linux":
        info = {k: int(v.split()[0]) * 1024 for k, _, v in
                (line.partition(":") for line in _read("/proc/meminfo").splitlines()) if v.split()}
        total, free = info.get("MemTotal"), info.get("MemAvailable")
        limit, used = _read("/sys/fs/cgroup/memory.max"), _read("/sys/fs/cgroup/memory.current")
        if limit.isdigit() and total and int(limit) < total:
            total = int(limit)
            if free is not None and used.isdigit():
                free = min(free, total - int(used))
    elif system == "Darwin":
        out = run_tool(["sysctl", "-n", "hw.memsize"])[1].strip()
        total = int(out) if out.isdigit() else None
        lines = run_tool(["vm_stat"])[1].splitlines()
        size = next((int(w) for w in lines[0].split() if w.isdigit()), 4096) if lines else 4096
        pages = [int(line.split(":")[1].strip(" .")) for line in lines[1:]
                 if line.startswith(("Pages free", "Pages inactive", "Pages speculative"))]
        free = sum(pages) * size if pages else None
    elif system == "Windows":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ae")]
        s = Status()
        s.length = ctypes.sizeof(s)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            total, free = s.total, s.avail
    gb = [None if x is None else round(x / 1024 ** 3, 1) for x in (total, free)]
    return {"total_gb": gb[0], "free_gb": gb[1]}


def is_writable(path):
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            return True
    except OSError:
        return False


def index_home():
    """First writable place for saved work, or None."""
    custom = os.environ.get("VIDSENSE_HOME")
    options = [Path(custom)] if custom else []
    options += [Path.home() / ".vidsense", Path(tempfile.gettempdir()) / "vidsense"]
    return next((p for p in options if is_writable(p)), None)


def session_type(env=os.environ, exists=os.path.exists):
    if env.get("CLAUDECODE"):
        return "claude-code-cloud" if env.get("CLAUDE_CODE_REMOTE") == "true" else "claude-code-local"
    # Folders seen in the Claude chat sandbox. Web, desktop and mobile look the same from here.
    if exists("/mnt/user-data") or exists("/mnt/skills"):
        return "claude-chat-sandbox"
    return "unknown"


def pick_profile(cpus, free_gb):
    # 3.8 because a "4 GB" machine never reports a full 4.0 free.
    if free_gb is None or free_gb < 3.8 or cpus < 2:
        return {"name": "low", "speech_model": "base"}
    return {"name": "standard", "speech_model": "small"}


def unavailable(tools, network, models=()):
    """One plain sentence for every feature that will not work here."""
    out = []
    missing = [n for n in ("ffmpeg", "ffprobe") if not tools[n]["ok"]]
    if missing:
        out.append(f"No video processing: {' and '.join(missing)} missing.")
    if not tools.get("numpy", {}).get("ok", True):
        out.append("No video processing: the Python package numpy is missing.")
    if not tools["faster-whisper"]["ok"]:
        out.append("No local transcription: faster-whisper is not installed.")
    elif not models:
        out.append("No local transcription yet: download the speech model with get-model.")
    if not models and not network["huggingface.co"].startswith(("answers", "not checked")):
        out.append("The speech model cannot be downloaded: huggingface.co did not answer.")
    if not tools["tesseract"]["ok"]:
        out.append("No OCR search: Tesseract is missing. Claude can still read images directly.")
    elif "urd" not in tools["tesseract"].get("languages", []):
        out.append("No Urdu OCR: the Tesseract Urdu language file is missing.")
    if not tools["yt-dlp"]["ok"]:
        out.append("No URL download: yt-dlp is not installed.")
    if tools["yt-dlp"]["ok"] and not tools.get("js-runtime", {}).get("ok", True):
        out.append("YouTube links will usually fail: install Deno or Node.js, which yt-dlp needs for them.")
    if not network["www.youtube.com"].startswith(("answers", "not checked")):
        out.append("No YouTube URL download: www.youtube.com did not answer.")
    elif not network.get("redirector.googlevideo.com", "answers").startswith(("answers", "not checked")):
        out.append("No YouTube URL download: the servers with the videos (*.googlevideo.com) are blocked by the network settings here.")
    return out


def run(offline=False):
    import speech  # here, because speech uses this module too
    tools, network, ram, cpus = check_tools(), check_network(offline), ram_gb(), cpu_count()
    home = index_home()
    models = [m for m in speech.MODELS if home and speech.model_ready(home, m)]
    media = tools["ffmpeg"]["ok"] and tools["ffprobe"]["ok"]
    packages = all(tools[t]["ok"] for t in ("numpy", "yt-dlp", "faster-whisper"))
    ok = media and tools["numpy"]["ok"]
    data = {
        "ok": ok,
        "session": session_type(),
        "os": f"{platform.system()} {platform.machine()}",
        "python": platform.python_version(),
        "tools": tools,
        "network": network,
        "cpu_count": cpus,
        "ram": ram,
        "disk_free_gb": round(shutil.disk_usage(home).free / 1024 ** 3, 1) if home else None,
        "paths": {"index_home": str(home) if home else None, "cwd_writable": os.access(".", os.W_OK)},
        "profile": pick_profile(cpus, ram["free_gb"]),
        "speech_models": models,
        "unavailable": unavailable(tools, network, models),
    }
    if sys.version_info < (3, 10):
        data["ok"] = False
        data["unavailable"].insert(0, "Python 3.10 or newer is required.")
    steps = [] if media else ["Install ffmpeg: " + INSTALL.get(platform.system(), "see https://ffmpeg.org/download.html")]
    script = Path(__file__).resolve().parent / "vidsense.py"
    if not packages:
        steps.append(f'Install the Python packages: "{sys.executable}" "{script}" setup')
    if home and not models:
        steps.append(f'Download the speech model, needed for videos without subtitles: "{sys.executable}" "{script}" get-model')
    if steps:
        data["install_steps"] = steps
    return data
