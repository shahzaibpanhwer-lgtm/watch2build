"""vidsense entry point. Short JSON goes to stdout, logs to stderr."""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder may be read-only
sys.path.insert(0, str(Path(__file__).resolve().parent))

import doctor  # noqa: E402
import ingest  # noqa: E402

DONE, BAD_INPUT, MISSING_TOOL = 0, 2, 3


def cmd_doctor(args):
    data = doctor.run(args.offline)
    return (DONE if data["ok"] else MISSING_TOOL), data


def cmd_check_video(args):
    if args.path:
        paths = [Path(args.path)]
    else:
        paths = ingest.find(args.search)[:5]
    if not paths:
        return BAD_INPUT, {"ok": False, "videos": [], "searched": args.search or list(ingest.UPLOAD_DIRS),
                           "message": "No video file was found. If one was attached, this app did not pass it on."}
    home = doctor.index_home()
    videos = []
    for p in paths:
        v = ingest.probe(p)
        if v["ok"] and home:
            frame = home / "check" / f"{v['sha256'][:12]}.jpg"
            error = ingest.first_frame(p, frame)
            v.update({"frame_error": error} if error else {"frame": str(frame)})
        elif v["ok"]:
            v["frame_error"] = "No writable folder, so no frame was made."
        videos.append(v)
    ok = any("frame" in v for v in videos)
    if ok:
        code = DONE
    else:
        code = BAD_INPUT if doctor.shutil.which("ffprobe") and doctor.shutil.which("ffmpeg") else MISSING_TOOL
    return code, {"ok": ok, "videos": videos}


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="vidsense")
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("doctor", help="report what this environment can do")
    p.add_argument("--offline", action="store_true", help="skip the network check")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("check-video", help="find an uploaded video and extract one frame")
    p.add_argument("path", nargs="?")
    p.add_argument("--search", action="append", metavar="FOLDER", help="search here instead of the upload folders")
    p.set_defaults(fn=cmd_check_video)
    args = parser.parse_args()
    code, data = args.fn(args)
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
