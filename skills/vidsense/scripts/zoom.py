"""Pass 2: full-size frames and crops for the moments that matter."""
import math
import shutil
import subprocess

import index_store as store
from ingest import as_input, probe_image

MAX_SIDE = 2576
BUDGETS = {"low": (20000, 6), "normal": (60000, 10), "high": (150000, 20)}   # image tokens, usual number of sheets


def fit(width, height):
    """Size after the largest reduction any current model makes."""
    scale = min(1, MAX_SIDE / max(width, height))
    w, h = int(width * scale), int(height * scale)
    while math.ceil(w / 28) * math.ceil(h / 28) > 4784:
        scale *= 0.995
        w, h = int(width * scale), int(height * scale)
    return w, h


def tokens(width, height):
    w, h = fit(width, height)
    return math.ceil(w / 28) * math.ceil(h / 28)


def grab(video, t, out, media, crop=None):
    """Save the picture on screen at time t, never enlarged. Returns True when it worked."""
    size = crop[2:] if crop else (media["width"], media["height"])
    steps = ["fps=4:start_time=0"]
    if crop:
        steps.append("crop={2}:{3}:{0}:{1}:exact=1".format(*crop))
    if max(size) > MAX_SIDE:
        steps.append("scale=%d:%d" % tuple(max(2, x // 2 * 2) for x in fit(*size)))
    steps.append("format=yuvj444p")
    out.parent.mkdir(exist_ok=True)
    out.unlink(missing_ok=True)
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-protocol_whitelist", "file", "-noaccurate_seek", "-ss",
                    str(t), "-i", as_input(video), "-map", "0:V:0", "-vf", ",".join(steps), "-frames:v", "1", "-q:v", "2",
                    as_input(out)], stdin=subprocess.DEVNULL, capture_output=True)
    return out.is_file()


def plan(rows, chapters, media, spare):
    """Rows worth full size, most important first. Every chapter gets one before any gets a second."""
    each = tokens(media["width"], media["height"])
    rows = [r for r in rows if not r.get("repeat")]
    best_first = sorted(rows, key=lambda r: (-r["score"], r["t"]))
    firsts = []
    for c in chapters:
        firsts += [r for r in best_first if c["start"] <= r["t"] < c["end"]][:1]
    firsts.sort(key=lambda r: (-r["score"], r["t"]))
    if len(firsts) > spare // each:     # too few for every chapter, so spread them over the video
        firsts.sort(key=lambda r: r["t"])
        n = max(1, spare // each)
        firsts = [max(firsts[i * len(firsts) // n:(i + 1) * len(firsts) // n], key=lambda r: r["score"]) for i in range(n)]
    taken = {r["id"] for r in firsts}
    return (firsts + [r for r in best_first if r["id"] not in taken])[:max(0, spare // each)]


def useful(ocr, media):
    """The part with code and terminal output for each picture, when that is clearly smaller than the picture."""
    width, height, out = media["width"], media["height"], {}
    boxes, coded = {}, {b["frame"] for b in ocr if b["kind"] == "code"}
    for b in ocr:       # without an editor, all text counts
        if b["kind"] in ("code", "terminal") and b["text"].count("\n") >= 2 or b["frame"] not in coded and b["conf"] >= 0.4:
            boxes.setdefault(b["frame"], []).append(b["box"])
    kinds = {b["frame"] for b in ocr if b["kind"] in ("code", "terminal") and b["text"].count("\n") >= 2}
    for frame, found in boxes.items():
        if frame not in kinds:
            continue
        x1, y1 = min(b[0] for b in found) - width // 24, min(b[1] for b in found) - height // 18      # with line numbers and name
        x2, y2 = max(b[0] + b[2] for b in found) + width // 48, max(b[1] + b[3] for b in found) + height // 36
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(width, x2), min(height, y2)
        if (x2 - x1) * (y2 - y1) < 0.75 * width * height:
            out[frame] = [x1, y1, x2 - x1, y2 - y1]
    return out


def look(ctx, progress):
    """Stage: extract full-size frames for the most important moments, within the budget."""
    from scan import RUN_SHARE
    manifest, folder = ctx["manifest"], ctx["dir"]
    view, media = manifest["view"], manifest["media"]
    if not progress:
        shutil.rmtree(folder / "frames", ignore_errors=True)
        view["frames"], view["tokens"] = [], sum(s["tokens"] for s in view["sheets"])
        manifest.pop("zoom_tokens", None)
        manifest.pop("counted", None)
        rows, chapters = store.read_rows(folder / "frames.jsonl"), store.read_json(folder / "chapters.json")
        picks = plan(rows, chapters, media, int(view["budget_tokens"] * RUN_SHARE) - view["tokens"])
        areas = useful(store.read_rows(folder / "ocr.jsonl"), media)
        progress["todo"] = [[r["id"], r["t"], r["look"], r["score"], r.get("kind"), areas.get(r["id"])] for r in sorted(picks, key=lambda r: r["t"])]
        progress["next"] = 0
    todo = progress["todo"]
    while progress["next"] < len(todo):
        id_, t, why, value, kind, area = todo[progress["next"]]
        file = f"frames/{id_}.jpg"
        if grab(ctx["video"], t, folder / file, media, area):
            cost = tokens(*probe_image(folder / file))
            view["frames"].append({"id": id_, "t": t, "file": file, "tokens": cost, "look": why, "score": value,
                                   "kind": kind, "crop": area})
            view["tokens"] += cost
        progress["next"] += 1
        yield "done" if progress["next"] == len(todo) else None
    if not todo:
        yield "done"


def around(video, media, at, window, start, end):
    """Times of the distinct pictures within `window` seconds of a moment, found with a closer look than the scan."""
    from scan import distinct, read_frames, small_size
    if window == 0:
        return [at]
    a, b = max(start, at - window), min(end, at + window)
    fps = 10 if b - a <= 20 else 4
    frames = read_frames(video, a, max(1, math.ceil((b - a) * fps)), small_size(media["width"], media["height"]), fps)
    found = [(round(a + i / fps, 2), change) for i, _, _, change, _ in distinct(frames, fps)]
    if len(found) > 6:      # keep the biggest changes and the one nearest to the moment asked for
        near = min(found, key=lambda f: abs(f[0] - at))
        found = sorted([near] + sorted((f for f in found if f != near), key=lambda f: -f[1])[:5])
    return [t for t, _ in found]
