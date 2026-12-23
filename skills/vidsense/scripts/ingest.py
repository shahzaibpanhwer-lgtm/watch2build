"""Find and validate videos."""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from doctor import run_tool

EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
CONTAINERS = {"mov", "mp4", "matroska", "webm", "avi"}
UPLOAD_DIRS = ("/mnt/user-data/uploads", "/mnt/data", "~/.claude/uploads", ".")
MAX_ENTRIES = 20000


def as_input(path):
    """ffmpeg name that can never be read as an option or a network protocol."""
    return "file:" + os.path.abspath(path)


def find(dirs=None):
    """Video files in the upload folders, newest first."""
    found, seen = {}, 0
    for d in dirs or UPLOAD_DIRS:
        for base, subdirs, files in os.walk(os.path.expanduser(d)):
            subdirs[:] = [s for s in subdirs if s not in ("node_modules", ".git", ".vidsense")]
            for name in files:
                p = Path(base, name)
                if p.suffix.lower() in EXTENSIONS and p.is_file():
                    found[p.resolve()] = p.stat().st_mtime
            seen += len(files) + len(subdirs)
            if seen > MAX_ENTRIES:
                break
    return sorted(found, key=found.get, reverse=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def probe(path):
    """Validate by content, not by extension."""
    path = Path(path)
    result = {"path": str(path), "ok": False}
    if not path.is_file():
        return {**result, "error": "File not found."}
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {**result, "error": "ffprobe is missing, so the file could not be checked."}
    code, out, _ = run_tool([ffprobe, "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
                             "-show_format", "-show_streams", as_input(path)], timeout=60)
    try:
        info = json.loads(out) if code == 0 else {}
    except ValueError:
        info = {}
    names = set(info.get("format", {}).get("format_name", "").split(","))
    if not names & CONTAINERS:
        return {**result, "error": "This is not a supported video, or the file is corrupt."}
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        return {**result, "error": "The file has no video track."}
    width, height = video.get("width", 0), video.get("height", 0)
    rotation = next((int(d["rotation"]) for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if rotation % 180:
        width, height = height, width
    return {**result, "ok": True, "size_mb": round(path.stat().st_size / 1e6, 2),
            "duration_s": round(float(info["format"].get("duration") or 0), 2),
            "width": width, "height": height, "codec": video.get("codec_name"),
            "variable_frame_rate": is_variable(ffprobe, path),
            "has_audio": any(s.get("codec_type") == "audio" for s in streams), "sha256": sha256(path)}


def probe_image(path):
    """(width, height) of an image we made."""
    out = run_tool([shutil.which("ffprobe"), "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                    as_input(path)])[1]
    return tuple(int(x) for x in out.strip().strip(",").split(","))


def media_of(info):
    return {k: v for k, v in info.items() if k not in ("path", "ok", "sha256")}


def is_variable(ffprobe, path):
    """Compare the gaps between the first 300 frames. The rates in the file header are often wrong."""
    out = run_tool([ffprobe, "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
                    "-read_intervals", "%+#300", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                    as_input(path)], timeout=60)[1]
    times = sorted(float(t) for t in out.replace(",", " ").split() if t != "N/A")
    # Skip the last few: with reordered frames, the cut at 300 can leave a hole there.
    gaps = sorted(b - a for a, b in zip(times, times[1:] if len(times) < 300 else times[1:-16]))
    return bool(gaps) and gaps[-1] > 1.5 * gaps[len(gaps) // 2] or bool(gaps) and gaps[0] < 0.5 * gaps[len(gaps) // 2]


def metadata(ctx, progress):
    """Stage: store validated media facts and check that the end of the video is readable."""
    info = probe(ctx["video"])
    if not info["ok"]:
        raise ValueError(info["error"])
    manifest, scratch = ctx["manifest"], ctx["dir"] / "check.jpg"
    manifest["media"] = media_of(info)
    warnings = []
    if not info["has_audio"]:
        warnings.append("The video has no audio track.")
    if not info["duration_s"]:
        warnings.append("The video length is unknown.")
    elif info["duration_s"] > 3 and first_frame(ctx["video"], scratch, info["duration_s"] - 2):
        end = last_picture(ctx["video"])
        warnings.append("The end of the video could not be read, so the file may be incomplete." if end is None else
                        f"The pictures stop at {int(end) // 60:02d}:{int(end) % 60:02d}, but the file is {info['duration_s']:.0f} seconds "
                        "long. After that there is no picture, or the file is incomplete.")
    scratch.unlink(missing_ok=True)
    manifest["warnings"] = warnings
    yield "done"


def last_picture(path):
    """Time of the last picture in the file, or None."""
    out = run_tool([shutil.which("ffprobe"), "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
                    "-show_entries", "packet=pts_time", "-of", "csv=p=0", as_input(path)], timeout=60)[1]
    return max((float(t) for t in out.replace(",", " ").split() if re.fullmatch(r"\d+(\.\d+)?", t)), default=None)


def first_frame(path, out, at=0):
    """Save one native-size frame. Returns an error sentence, or None when it worked."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return "ffmpeg is missing, so no frame was made."
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    code, _, _ = run_tool([ffmpeg, "-v", "error", "-y", "-ss", str(at), "-protocol_whitelist", "file",
                           "-i", as_input(path), "-frames:v", "1", "-q:v", "2", as_input(out)], timeout=60)
    return None if code == 0 and out.is_file() else "The video could not be decoded."
