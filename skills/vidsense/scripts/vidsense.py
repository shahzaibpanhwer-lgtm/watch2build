"""vidsense entry point. Short JSON goes to stdout, logs to stderr."""
import argparse
import re
import hashlib
import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder may be read-only
sys.path.insert(0, str(Path(__file__).resolve().parent))

import captions  # noqa: E402
import doctor  # noqa: E402
import fetch  # noqa: E402
import index_store as store  # noqa: E402
import ingest  # noqa: E402
import speech  # noqa: E402

DONE, BAD_INPUT, MISSING_TOOL, NETWORK, PARTIAL = 0, 2, 3, 4, 5
STAGES = [
    store.Stage("metadata", ingest.metadata),
    store.Stage("voice", speech.voice, uses=("speech_model", "subtitles"), needs=("metadata",)),
    store.Stage("speech", speech.speech, uses=("languages",), needs=("voice",)),
]
MAX_STALLED = 2  # download attempts in a row that may end with no new data


class Stop(Exception):
    """End the command with an exit code and one sentence."""

    def __init__(self, code, error, **extra):
        super().__init__(error)
        self.code, self.data = code, {"ok": False, "error": error, **extra}


def need_home():
    home = doctor.index_home()
    if not home:
        raise Stop(BAD_INPUT, "No writable folder was found for the saved index.")
    return home


def need_media_tools():
    missing = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:
        raise Stop(MISSING_TOOL, f"{' and '.join(missing)} missing. Install ffmpeg: "
                   + doctor.INSTALL.get(doctor.platform.system(), "see https://ffmpeg.org/download.html"))


def partial(id_, message):
    script = Path(__file__).resolve()
    return PARTIAL, {"ok": True, "status": "partial", "id": id_, "message": message,
                     "next": f'"{sys.executable}" "{script}" resume {id_}'}


def configure(home, manifest, args):
    """Apply the speech options to an index. Without new options, a good result is never redone."""
    settings, folder = manifest["settings"], home / manifest["id"]
    if args.languages:
        settings["languages"] = args.languages
    if args.subtitles:
        data = Path(args.subtitles).read_bytes()
        (folder / "captions").mkdir(parents=True, exist_ok=True)
        (folder / "captions" / "user.txt").write_bytes(data)
        settings["subtitles"] = hashlib.sha256(data).hexdigest()[:12]
    done = manifest.get("speech", {})
    if "speech_model" not in settings or done.get("status") == "unavailable" or done.get("source") == "auto":
        want = doctor.pick_profile(doctor.cpu_count(), doctor.ram_gb()["free_gb"])["speech_model"]
        settings["speech_model"] = speech.available(home, want)


def process(home, manifest, video, deadline):
    """Run the missing stages for one index."""
    if store.pending(manifest, STAGES):
        need_media_tools()
        if not video or not video.is_file():
            raise Stop(BAD_INPUT, "The original video is no longer there. Run the command again with its new location.",
                       id=manifest["id"])
    try:
        finished, reused = store.run_stages(home, manifest, STAGES, deadline, video)
    except ValueError as e:
        raise Stop(BAD_INPUT, str(e), id=manifest["id"]) from None
    if not finished:
        return partial(manifest["id"], "Time budget reached. Finished work is saved.")
    if manifest["source"]["type"] == "url" and not manifest["settings"].get("keep_video"):
        for f in (home / manifest["id"]).glob("video.*"):  # only ever our own download
            f.unlink()
    return DONE, {"ok": True, "status": "done", "id": manifest["id"], "source": manifest["source"],
                  "media": manifest["media"], "warnings": manifest["warnings"],
                  "speech": manifest["speech"], "reused": reused,
                  "index": str(home / manifest["id"])}


def run_file(home, path, args, deadline):
    if path.suffix.lower() == ".zip":
        raise Stop(BAD_INPUT, "Importing a .vidsense.zip index is not built yet.")
    if not path.is_file():
        raise Stop(BAD_INPUT, f"File not found: {path}")
    need_media_tools()
    sha = ingest.sha256(path)
    manifest = store.load(home, sha[:16])
    if not manifest:
        info = ingest.probe(path)
        if not info["ok"]:
            raise Stop(BAD_INPUT, info["error"])
        manifest = store.new(sha, {}, {})
    if manifest["source"].get("type") != "url":
        manifest["source"] = {"type": "file", "path": str(path.resolve()), "name": path.name}
    configure(home, manifest, args)
    store.save(home, manifest)
    return process(home, manifest, path, deadline)


def own_video(home, manifest):
    """The kept download inside an index, if there is one."""
    return next(iter((home / manifest["id"]).glob("video.*")), None)


def run_url(home, url, args, deadline):
    try:
        fetch.check_url(url)
    except fetch.UrlError as e:
        raise Stop(BAD_INPUT, str(e)) from None
    url = fetch.canonical(url)
    known = store.find_url(home, url=url)
    if known:
        configure(home, known, args)
    if known and (not store.pending(known, STAGES) or own_video(home, known)):
        return process(home, known, own_video(home, known), deadline)
    if not fetch.ytdlp_command():
        raise Stop(MISSING_TOOL, "yt-dlp is not installed, so URLs cannot be downloaded." + fetch.ASK)
    need_media_tools()

    job = "url-" + hashlib.sha256(url.encode()).hexdigest()[:16]
    folder = home / job
    folder.mkdir(parents=True, exist_ok=True)
    state_file = folder / "job.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"bytes": 0, "stalled": 0}
    state.update(url=url, keep_video=args.keep_video or state.get("keep_video", False))
    store.write_json(state_file, state)
    if "info" not in state:
        status, result = fetch.download(url, folder, deadline, args.cookies)
        if status == "partial":
            size = sum(f.stat().st_size for f in folder.iterdir() if f.name != "job.json")
            state["stalled"] = 0 if size > state["bytes"] else state["stalled"] + 1
            state["bytes"] = size
            if state["stalled"] > MAX_STALLED:
                shutil.rmtree(folder)
                raise Stop(NETWORK, "The download is not making progress." + fetch.ASK)
            store.write_json(state_file, state)
            return partial(job, f"Still downloading: {size / 1e6:.1f} MB so far.")
        if status == "failed":
            shutil.rmtree(folder)
            raise Stop(NETWORK, result)
        fetch.get_captions(folder, result, deadline, args.cookies)
        state["info"] = result
        store.write_json(state_file, state)

    video = fetch.finished_file(folder)
    if not video:
        shutil.rmtree(folder)
        raise Stop(NETWORK, "The download was lost. Run the command again.")
    info = ingest.probe(video)
    if not info["ok"]:
        shutil.rmtree(folder)
        raise Stop(NETWORK, "The site did not return a usable video." + fetch.ASK)
    manifest = store.load(home, info["sha256"][:16]) or store.new(info["sha256"], {}, {})
    manifest["source"] = {"type": "url", "url": url, "job": job, **state["info"]}
    manifest["settings"]["keep_video"] = state["keep_video"]
    if (folder / "captions").is_dir():
        shutil.copytree(folder / "captions", home / manifest["id"] / "captions", dirs_exist_ok=True)
    configure(home, manifest, args)
    store.save(home, manifest)
    kept = home / manifest["id"] / video.name
    os.replace(video, kept)
    shutil.rmtree(folder)
    return process(home, manifest, kept, deadline)


def check_speech_options(args):
    if args.languages:
        args.languages = [x.strip().lower() for x in args.languages.split(",")]
        if not all(re.fullmatch(r"[a-z]{2,3}", x) for x in args.languages):
            raise Stop(BAD_INPUT, "--languages needs short codes, for example ur,en.")
    if args.subtitles:
        if not Path(args.subtitles).is_file():
            raise Stop(BAD_INPUT, "The subtitle file was not found.")
        if not captions.parse(captions.decode(Path(args.subtitles).read_bytes())):
            raise Stop(BAD_INPUT, "No subtitles were found in this file. Use SRT or WebVTT.")


def cmd_get_model(args):
    home = need_home()
    if not speech.installed():
        raise Stop(MISSING_TOOL, f'faster-whisper is not installed. Install it with: "{sys.executable}" -m pip install -r '
                   f'"{Path(__file__).resolve().parent.parent / "requirements.txt"}"')
    name = args.name or doctor.pick_profile(doctor.cpu_count(), doctor.ram_gb()["free_gb"])["speech_model"]
    try:
        finished = speech.get_model(home, name, time.monotonic() + args.time_budget)
    except speech.ModelError as e:
        raise Stop(NETWORK, str(e)) from None
    if not finished:
        return PARTIAL, {"ok": True, "status": "partial", "message": "Time budget reached. Run get-model again to continue."}
    return DONE, {"ok": True, "status": "done", "model": name}


def cmd_run(args):
    home, deadline = need_home(), time.monotonic() + args.time_budget
    check_speech_options(args)
    if args.cookies and not Path(args.cookies).is_file():
        raise Stop(BAD_INPUT, "The cookie file was not found.")
    if "://" in args.input or args.input.startswith("ytsearch"):
        return run_url(home, args.input, args, deadline)
    return run_file(home, Path(args.input).expanduser(), args, deadline)


def cmd_resume(args):
    home, deadline = need_home(), time.monotonic() + args.time_budget
    check_speech_options(args)
    if store.JOB.fullmatch(args.id):
        state_file = home / args.id / "job.json"
        if state_file.exists():
            return run_url(home, json.loads(state_file.read_text(encoding="utf-8"))["url"], args, deadline)
        manifest = store.find_url(home, job=args.id)
    else:
        manifest = store.load(home, args.id)
    if not manifest:
        raise Stop(BAD_INPUT, "There is no saved index with this id. Use list to see them.")
    source = manifest["source"]
    if source["type"] == "url":
        return run_url(home, source["url"], args, deadline)
    video = Path(source["path"])
    configure(home, manifest, args)
    # The path may hold a different video by now.
    if store.pending(manifest, STAGES) and video.is_file() and ingest.sha256(video) != manifest["sha256"]:
        raise Stop(BAD_INPUT, "The video file has changed since this index was started. Run the command on it again.")
    return process(home, manifest, video, deadline)


def cmd_list(args):
    return DONE, store.listing(need_home())


def cmd_delete(args):
    if bool(args.id) == args.all:
        raise Stop(BAD_INPUT, "Give one id, or --all.")
    deleted = store.delete(need_home(), None if args.all else args.id)
    if not deleted and not args.all:
        raise Stop(BAD_INPUT, "There is no saved index with this id. Use list to see them.")
    return DONE, {"ok": True, "deleted": deleted}


def cmd_doctor(args):
    data = doctor.run(args.offline)
    return (DONE if data["ok"] else MISSING_TOOL), data


def cmd_check_video(args):
    paths = [Path(args.path)] if args.path else ingest.find(args.search)[:5]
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
    code = DONE if ok else BAD_INPUT if shutil.which("ffprobe") and shutil.which("ffmpeg") else MISSING_TOOL
    return code, {"ok": ok, "videos": videos}


def execute(argv=None):
    parser = argparse.ArgumentParser(prog="vidsense")
    sub = parser.add_subparsers(required=True)

    def command(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p
    command("doctor", cmd_doctor, "report what this environment can do").add_argument(
        "--offline", action="store_true", help="skip the network check")
    p = command("check-video", cmd_check_video, "find an uploaded video and extract one frame")
    p.add_argument("path", nargs="?")
    p.add_argument("--search", action="append", metavar="FOLDER", help="search here instead of the upload folders")
    run = command("run", cmd_run, "process a video file or URL, or reuse its saved index")
    run.add_argument("input")
    resume = command("resume", cmd_resume, "continue unfinished work")
    resume.add_argument("id")
    for p in (run, resume):
        p.add_argument("--time-budget", type=float, default=90, metavar="SECONDS")
        p.add_argument("--cookies", metavar="FILE", help="cookie file for a site you have access to")
        p.add_argument("--keep-video", action="store_true", help="keep a downloaded video after processing")
        p.add_argument("--languages", metavar="CODES", help="languages spoken in the video, for example ur,en")
        p.add_argument("--subtitles", metavar="FILE", help="your own SRT or WebVTT file, used instead of transcription")
    p = command("get-model", cmd_get_model, "download the speech model (small: 485 MB, base: 148 MB)")
    p.add_argument("name", nargs="?", choices=list(speech.MODELS))
    p.add_argument("--time-budget", type=float, default=90, metavar="SECONDS")
    command("list", cmd_list, "show saved indexes and disk use")
    p = command("delete", cmd_delete, "delete saved indexes; never deletes your own videos")
    p.add_argument("id", nargs="?")
    p.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except Stop as e:
        return e.code, e.data
    except store.StoreError as e:
        return BAD_INPUT, {"ok": False, "error": str(e)}


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # lets a running download stop cleanly
    code, data = execute()
    print(json.dumps(data, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
