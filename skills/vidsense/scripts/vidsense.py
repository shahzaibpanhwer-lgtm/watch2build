"""vidsense entry point. Short JSON goes to stdout, logs to stderr."""
import argparse
import re
import hashlib
import json
import importlib.util
import os
import shutil
import signal
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder may be read-only
sys.path.insert(0, str(Path(__file__).resolve().parent))

import captions  # noqa: E402
import codefiles  # noqa: E402
import doctor  # noqa: E402
import fetch  # noqa: E402
import index_store as store  # noqa: E402
import ingest  # noqa: E402
import ocr  # noqa: E402
import scan  # noqa: E402
import speech  # noqa: E402
import zoom  # noqa: E402

DONE, BAD_INPUT, MISSING_TOOL, NETWORK, PARTIAL, MISSING_EVIDENCE = 0, 2, 3, 4, 5, 6
STAGES = [
    store.Stage("metadata", ingest.metadata),
    store.Stage("voice", speech.voice, uses=("speech_model", "subtitles", "range"), needs=("metadata",)),
    store.Stage("speech", speech.speech, uses=("languages",), needs=("voice",), version=2),
    store.Stage("scan", scan.scan, uses=("range",), needs=("metadata",)),
    store.Stage("text", ocr.read, uses=("ocr",), needs=("scan",)),
    store.Stage("code", codefiles.build, needs=("text",)),
    store.Stage("map", scan.overview, uses=("budget", "question"), needs=("text", "speech"), version=2),
    store.Stage("look", zoom.look, needs=("map",), version=2),
]
KEEP_HOURS = 24  # how long a downloaded video stays for closer looks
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
    if not importlib.util.find_spec("numpy"):
        raise Stop(MISSING_TOOL, f'The Python package numpy is missing. Install it with: "{sys.executable}" -m pip install numpy')


def clock(text):
    """Seconds from 75, 1:15 or 1:02:03."""
    if not re.fullmatch(r"(\d+:){0,2}\d+(\.\d+)?", text or ""):
        raise Stop(BAD_INPUT, f"This is not a time: {text}. Use MM:SS or H:MM:SS.")
    total = 0
    for part in text.split(":"):
        total = total * 60 + (float(part) if "." in part else int(part))
    return total


def purge(home):
    """Delete downloaded videos after KEEP_HOURS. Only files this skill downloaded can match."""
    oldest = time.time() - KEEP_HOURS * 3600
    for folder in store.folders(home):
        try:
            if store.JOB.fullmatch(folder.name):
                if max(f.stat().st_mtime for f in folder.iterdir()) < oldest:
                    shutil.rmtree(folder)
                continue
            manifest = store.load(home, folder.name)
            if manifest and manifest["source"].get("type") == "url" and not manifest["settings"].get("keep_video"):
                for f in folder.glob("video.*"):
                    if f.stat().st_mtime < oldest:
                        f.unlink()
        except (store.StoreError, OSError, ValueError):
            continue


def partial(id_, message):
    script = Path(__file__).resolve()
    return PARTIAL, {"ok": True, "status": "partial", "id": id_, "message": message,
                     "next": f'"{sys.executable}" "{script}" resume {id_}'}


def set_range(manifest, args):
    """Use the requested part of the video. A part that is already covered changes nothing."""
    length, settings = manifest["media"]["duration_s"], manifest["settings"]
    asked = args.start or args.end
    if not asked and args.fn is cmd_resume:
        return
    start, end = clock(args.start or "0"), clock(args.end) if args.end else length
    if length and (start >= length or end > length + 1):
        raise Stop(BAD_INPUT, f"The video is only {scan.stamp(length)} long.")
    end = min(end, length) if length else end
    if asked and start >= end:
        raise Stop(BAD_INPUT, "--start must be before --end.")
    old = settings.get("range") or [0, length]
    if manifest["stages"].get("scan"):
        if old[0] <= start and end <= old[1]:
            return
        start, end = min(start, old[0]), max(end, old[1])
    settings["range"] = None if (start, end) == (0, length) else [start, end]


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
    if args.budget:
        settings["budget"] = args.budget
    settings.setdefault("budget", "normal")
    settings["ocr"] = settings.get("ocr") or ocr.installed()    # reading done on another computer is kept
    if args.question and manifest["stages"].get("look", {}).get("status") != "done":
        settings["question"] = args.question     # later questions are answered from the index
    set_range(manifest, args)
    done = manifest.get("speech", {})
    if args.speech_model:
        if speech.available(home, args.speech_model) != args.speech_model:
            raise Stop(MISSING_TOOL, f"The {args.speech_model} speech model is not ready. Run: get-model {args.speech_model}")
        settings["speech_model"] = args.speech_model
    elif "speech_model" not in settings or done.get("status") == "unavailable" or done.get("source") == "auto":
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
        with store.Lock(home / manifest["id"]):
            finished, reused = store.run_stages(home, manifest, STAGES, deadline, video)
    except store.Busy as e:
        code, data = partial(manifest["id"], str(e))
        return code, {**data, "status": "busy"}
    except ValueError as e:
        raise Stop(BAD_INPUT, str(e), id=manifest["id"]) from None
    if not finished:
        return partial(manifest["id"], "Time budget reached. Finished work is saved.")
    gaps = manifest["view"]["coverage"]["gaps"]
    return MISSING_EVIDENCE if gaps else DONE, {"ok": True, "status": "done", "id": manifest["id"], "source": manifest["source"],
                  "media": manifest["media"], "warnings": manifest["warnings"],
                  "speech": manifest["speech"], "text": manifest["text"], "code": manifest["code"],
                  "view": manifest["view"], "reused": reused,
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
        manifest["media"] = ingest.media_of(info)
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
    if known and (own_video(home, known) or not store.pending(known, STAGES) and not args.keep_video):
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
    manifest["media"] = manifest["media"] or ingest.media_of(info)
    manifest["source"] = {"type": "url", "url": url, "job": job, **state["info"]}
    manifest["settings"]["keep_video"] = state["keep_video"]
    if (folder / "captions").is_dir():
        shutil.copytree(folder / "captions", home / manifest["id"] / "captions", dirs_exist_ok=True)
    configure(home, manifest, args)
    store.save(home, manifest)
    kept = home / manifest["id"] / video.name
    os.replace(video, kept)
    os.utime(kept)  # the 24 hours start now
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


def original(home, manifest):
    """The video behind an index, checked to be the same one."""
    source = manifest["source"]
    if source["type"] == "url":
        video = own_video(home, manifest)
        if not video:
            raise Stop(BAD_INPUT, "The downloaded video was deleted. Run its URL again with --keep-video for a closer look.")
        return video
    video = Path(source["path"])
    if not video.is_file():
        raise Stop(BAD_INPUT, "The original video is no longer there. Run the command again with its new location.")
    if ingest.sha256(video) != manifest["sha256"]:
        raise Stop(BAD_INPUT, "The video file has changed since it was processed. Run the command on it again.")
    return video


def room_for(manifest, cost, budget):
    """The token limit, or a stop when this would go over it."""
    used = manifest["view"]["tokens"] + manifest.get("zoom_tokens", 0)
    limit = zoom.BUDGETS[budget or manifest["view"]["budget"]][0]
    if used + cost > limit:
        raise Stop(BAD_INPUT, f"This needs about {cost} image tokens, and {used} of the {limit} in the budget are "
                   "used. Ask the user, then use a crop, a smaller window or a higher --budget.")
    return limit


def spend(home, manifest, pictures):
    manifest["zoom_tokens"] = manifest.get("zoom_tokens", 0) + sum(p["tokens"] for p in pictures)
    store.save(home, manifest)
    return manifest["view"]["tokens"] + manifest["zoom_tokens"]


def cmd_zoom(args):
    home = need_home()
    need_media_tools()
    manifest = store.load(home, args.id)
    if not manifest or "view" not in manifest:
        raise Stop(BAD_INPUT, "There is no finished index with this id. Use list to see them.")
    media = manifest["media"]
    at = clock(args.at)
    if at > media["duration_s"]:
        raise Stop(BAD_INPUT, f"The video is only {scan.stamp(media['duration_s'])} long.")
    if args.window < 0 or args.window > 60:
        raise Stop(BAD_INPUT, "--window must be 0 to 60 seconds.")
    crop = None
    if args.crop:
        if not re.fullmatch(r"\d+,\d+,\d+,\d+", args.crop):
            raise Stop(BAD_INPUT, "--crop needs x,y,width,height in pixels of the original video.")
        crop = [int(x) for x in args.crop.split(",")]
        if min(crop[2:]) < 8 or crop[0] + crop[2] > media["width"] or crop[1] + crop[3] > media["height"]:
            raise Stop(BAD_INPUT, f"The crop does not fit inside {media['width']}x{media['height']}.")
    video = original(home, manifest)
    at = min(at, max(0, media["duration_s"] - 0.25))
    times = zoom.around(video, media, at, args.window, 0, media["duration_s"])
    each = zoom.tokens(*(crop[2:] if crop else (media["width"], media["height"])))
    limit = room_for(manifest, each * len(times), args.budget)
    frames, folder = [], home / manifest["id"]
    for t in times:
        name = f"zoom/z{int(t * 100):07d}" + ("-" + "-".join(map(str, crop)) if crop else "") + ".jpg"
        if zoom.grab(video, t, folder / name, media, crop):
            frames.append({"t": t, "file": name, "tokens": zoom.tokens(*ingest.probe_image(folder / name))})
    if not frames:
        raise Stop(MISSING_EVIDENCE, "No picture could be read at this moment.")
    return DONE, {"ok": True, "id": args.id, "index": str(folder), "frames": frames,
                  "tokens_used": spend(home, manifest, frames), "budget_tokens": limit}


def pick_code(args):
    """The index, all its code files, and the file and version asked for."""
    home = need_home()
    manifest = store.load(home, args.id)
    if not manifest or "code" not in manifest or "view" not in manifest:
        raise Stop(BAD_INPUT, "There is no finished index with this id. Use list to see them.")
    if manifest["text"]["status"] != "read":
        raise Stop(MISSING_EVIDENCE, manifest["text"]["reason"] + " Use zoom, and do not call any code verified.")
    files = codefiles.load(home / manifest["id"])
    if not args.file:
        return home, manifest, files, None, None
    file = next((f for f in files if args.file in (f["name"], f["folder"])), None)
    if not file:
        raise Stop(MISSING_EVIDENCE, "This file was not seen in the video. Seen: " + (", ".join(f["name"] for f in files) or "no code") + ".")
    number = args.version or len(file["versions"])
    if not 1 <= number <= len(file["versions"]):
        raise Stop(BAD_INPUT, f"{file['name']} has versions 1 to {len(file['versions'])}.")
    return home, manifest, files, file, file["versions"][number - 1]


def cut_out(home, manifest, wanted, budget):
    """Save crops for [(view, rows or None, extra)]. Returns what was saved."""
    need_media_tools()
    media, video = manifest["media"], original(home, manifest)
    boxes = [codefiles.crop_box(view, media, rows) for view, rows, _ in wanted]
    limit = room_for(manifest, sum(zoom.tokens(*b[2:]) for b in boxes), budget)
    out, folder = [], home / manifest["id"]
    for (view, _, extra), box in zip(wanted, boxes):
        name = f"crops/{view['frame']}-" + "-".join(map(str, box)) + ".jpg"
        if zoom.grab(video, view["t"], folder / name, media, box):
            out.append({"file": name, "t": view["t"], "tokens": zoom.tokens(*box[2:]), **extra})
    return out, spend(home, manifest, out), limit


def cmd_code(args):
    home, manifest, files, file, version = pick_code(args)
    if not file:
        return DONE, {"ok": True, "id": args.id, "files": [
            {"name": f["name"], "first_seen": f["first_seen"], "last_seen": f["last_seen"], "versions": [
                {"version": v["version"], "from": v["from"], "to": v["to"], "changes": v["changes"], "label": v["label"],
                 "not_visible": codefiles.gaps_of(v, f["numbered"])} for v in f["versions"]]} for f in files]}
    wanted = []
    for view, a, b in codefiles.cover(file, version):
        lines = version["parts"][view["part"]]
        own = next((lines[n] for n in range(a, b + 1) if n in lines and lines[n]["frame"] == view["frame"]), None)
        extra = {"lines": [a, b]}
        moved = 0 if own is None else next(n for n in range(a, b + 1) if lines.get(n) is own) - own["seen_as"]
        if moved and file["numbered"]:
            extra["numbers_on_screen"] = [a - moved, b - moved]
        wanted.append((view, None, extra))
    crops, used, limit = cut_out(home, manifest, wanted, args.budget)
    return DONE, {"ok": True, "id": args.id, "file": file["name"], "version": version["version"], "label": version["label"],
                  "index": str(home / args.id), "crops": crops, "notes": version["notes"],
                  **limits_of(file, version), "write": codefiles.describe(version, file["numbered"], file["name"]),
                  "next": "Look at every crop and write exactly what it shows, blank lines and indentation included, to a text "
                          "file. Keep the marked gaps. Then run save-code with --from.",
                  "tokens_used": used, "budget_tokens": limit}


def limits_of(file, version):
    """What the video leaves open about a version, for the answer to the user."""
    return {"may_continue_after": codefiles.may_continue(file, version), "last_seen_before_edit": codefiles.older(file, version)}


def numbers(text):
    if text and not re.fullmatch(r"\d+(,\d+)*", text):
        raise Stop(BAD_INPUT, "Give line numbers like 4,17.")
    return {int(x) for x in text.split(",")} if text else set()


def cmd_save_code(args):
    home, manifest, files, file, version = pick_code(args)
    source, sure, unsure = Path(args.from_), numbers(args.confirm), numbers(args.unsure)
    if not source.is_file() or source.stat().st_size > 2_000_000:
        raise Stop(BAD_INPUT, "The file given with --from was not found, or is too large.")
    if version["label"] == "unreadable":
        raise Stop(MISSING_EVIDENCE, "This code is unreadable in the video. Say so instead of guessing.", label="unreadable")
    early = (sure | unsure) - set(version.get("asked", []))
    if early:
        raise Stop(BAD_INPUT, f"Lines {sorted(early)} were not sent for a second look yet. Run save-code without them first.")
    text = source.read_text(encoding="utf-8")
    try:
        differ = codefiles.check(version, file["numbered"], file["name"], text, sure | unsure)
    except codefiles.Refused as e:
        raise Stop(MISSING_EVIDENCE, str(e)) from None
    folder = home / manifest["id"]
    by_frame = {v["frame"]: v for v in file["views"]}
    if differ:
        video, pictures = original(home, manifest), {}

        def read(draft):
            view = by_frame[draft["frame"]]
            if view["frame"] not in pictures:
                pictures[view["frame"]] = ocr.native_gray(video, view["t"], manifest["media"])
            gray = pictures[view["frame"]]
            return [] if gray is None else ocr.second_readings(gray, draft, view["char"], 2.2 * view["char"])
        differ = codefiles.settle(differ, read)
    if differ:
        version["asked"] = sorted({*version.get("asked", []), *(d["line"] for d in differ)})
        store.write_json(folder / "code" / "files.json", files)
        wanted = []
        for d in differ:        # neighbouring lines share a crop
            view, y, seen_as = by_frame[d["draft"]["frame"]], d["draft"]["y"], d["draft"]["seen_as"]
            step, last = 2.2 * view["char"], wanted[-1] if wanted else None
            if last and last[0] is view and 0 <= y - last[1][1] < 3 * step:
                last[1][1] = y + step
                last[2]["lines"].append(d["line"])
                last[2]["numbers_on_screen"].append(seen_as)
            else:
                wanted.append((view, [y - step, y + step], {"lines": [d["line"]], "numbers_on_screen": [seen_as]}))
        crops, used, limit = cut_out(home, manifest, wanted, args.budget)
        return DONE, {"ok": True, "status": "second look needed", "saved": False,
                      "differ": [{k: d[k] for k in ("line", "yours", "tesseract", "length") if k in d} for d in differ], "crops": crops,
                      "index": str(folder), "next": "Look at these crops. Fix your text where it was wrong, then run save-code again. Add "
                      "--confirm for lines you now see clearly, and --unsure for lines you still cannot read for certain.",
                      "tokens_used": used, "budget_tokens": limit}
    gaps = codefiles.gaps_of(version, file["numbered"])
    label = "partial" if gaps or unsure or version["notes"] else "verified"
    path = codefiles.save(folder, file, version, text)
    version.update(label=label, unsure=sorted(unsure), second_look=sorted(sure), saved=path.relative_to(folder).as_posix())
    store.write_json(folder / "code" / "files.json", files)
    if version is file["versions"][-1]:
        next(c for c in manifest["code"] if c["name"] == file["name"] and c["first_seen"] == file["first_seen"])["label"] = label
        store.save(home, manifest)
    return DONE, {"ok": True, "status": "saved", "saved": str(path), "file": file["name"], "version": version["version"],
                  "label": label, "not_visible": gaps, "unsure": sorted(unsure), "second_look": sorted(sure),
                  "notes": version["notes"], **limits_of(file, version), "syntax": {"checked": False, "ok": None, "error": "Not checked, because lines are missing."} if gaps
                  else codefiles.syntax(file["name"], text)}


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
        p.add_argument("--keep-video", action="store_true", help="do not delete a downloaded video after 24 hours")
        p.add_argument("--languages", metavar="CODES", help="languages spoken in the video, for example ur,en")
        p.add_argument("--speech-model", choices=list(speech.MODELS), help="use this downloaded speech model")
        p.add_argument("--start", metavar="TIME", help="only from this moment, for example 2:15")
        p.add_argument("--end", metavar="TIME", help="only up to this moment")
        p.add_argument("--question", help="what the user wants to know; guides which moments are enlarged")
        p.add_argument("--budget", choices=list(zoom.BUDGETS), help="limit for image tokens (default normal)")
        p.add_argument("--subtitles", metavar="FILE", help="your own SRT or WebVTT file, used instead of transcription")
    p = command("zoom", cmd_zoom, "full-size frames around one moment")
    p.add_argument("id")
    p.add_argument("--at", required=True, metavar="TIME")
    p.add_argument("--window", type=float, default=5, metavar="SECONDS")
    p.add_argument("--crop", metavar="X,Y,W,H")
    p.add_argument("--budget", choices=list(zoom.BUDGETS), help="allow more image tokens than the run did")
    code = command("code", cmd_code, "list the code files in a video, or cut out one file for reading")
    keep = command("save-code", cmd_save_code, "check code read from the crops against a second reading, and save it")
    for p in (code, keep):
        p.add_argument("id")
        p.add_argument("--file", required=p is keep, metavar="NAME")
        p.add_argument("--version", type=int, metavar="N", help="default: the last one")
        p.add_argument("--budget", choices=list(zoom.BUDGETS), help="allow more image tokens than the run did")
    keep.add_argument("--from", dest="from_", required=True, metavar="PATH", help="text file with the code as read from the crops")
    keep.add_argument("--confirm", metavar="LINES", help="lines checked in the second look, for example 4,17")
    keep.add_argument("--unsure", metavar="LINES", help="lines that stay uncertain; the label becomes partial")
    p = command("get-model", cmd_get_model, "download the speech model (small: 486 MB, base: 148 MB, turbo: 1.6 GB)")
    p.add_argument("name", nargs="?", choices=list(speech.MODELS))
    p.add_argument("--time-budget", type=float, default=90, metavar="SECONDS")
    command("list", cmd_list, "show saved indexes and disk use")
    p = command("delete", cmd_delete, "delete saved indexes; never deletes your own videos")
    p.add_argument("id", nargs="?")
    p.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    try:
        if home := doctor.index_home():
            purge(home)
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
