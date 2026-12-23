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


def layout(width, height):
    """(columns, rows, cell width, cell height) of a sheet with 12 to 20 pictures, as large as every model can read."""
    best = None
    for cols in range(1, 11):
        for rows in range(math.ceil(12 / cols), 20 // cols + 1):
            w = min(width, 1568 // cols, int(1568 / rows * width / height)) // 2 * 2
            while w > 16 and tokens(w * cols, max(2, round(w * height / width / 2) * 2) * rows) > 1568:
                w -= 2
            h = max(2, round(w * height / width / 2) * 2)
            if w >= 16 and h * rows <= 1568 and (best is None or (w * h, cols * rows) > (best[2] * best[3], best[0] * best[1])):
                best = (cols, rows, w, h)
    return best


def evenly(video, times, every, crop, size):
    """Small raw pictures, one for each time."""
    import numpy
    w, h = size
    cut = "crop={2}:{3}:{0}:{1}:exact=1,".format(*crop) if crop else ""
    fine = max(1, math.ceil(8 * every))     # look finely, then keep each n-th, so a picture is never from a later moment
    far = every >= 4                        # seeking is faster than decoding all in between
    out = []
    for start, count in [(t, 1) for t in times] if far else [(times[0], len(times))]:
        rate, step = (8, 1) if far else (fine / every, fine)
        p = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-protocol_whitelist", "file,pipe", "-noaccurate_seek", "-ss",
                            str(start), "-i", as_input(video), "-map", "0:V:0", "-vf",
                            f"fps={rate}:start_time=0,select=not(mod(n\\,{step})),{cut}scale={w}:{h}:flags=area,format=yuv420p",
                            "-fps_mode", "passthrough", "-frames:v", str(count), "-f", "rawvideo", "pipe:1"],
                           stdin=subprocess.DEVNULL, capture_output=True)
        each = w * h * 3 // 2
        n = len(p.stdout) // each
        if n == 0:
            break           # after the last picture
        out += list(numpy.frombuffer(p.stdout[:n * each], numpy.uint8).reshape(n, h * 3 // 2, w))
    return out


def strip(video, folder, times, every, crop, shape):
    """Contact sheets with evenly spaced pictures and the time on each: [{"file", "from", "to", "pictures", "tokens"}]"""
    import numpy
    from scan import draw_time, fine_stamp
    cols, rows, w, h = shape
    pictures, sheets = evenly(video, times, every, crop, (w, h)), []
    (folder / "zoom").mkdir(exist_ok=True)
    for i in range(0, len(pictures), cols * rows):
        part = [draw_time(p, fine_stamp(t)) for p, t in zip(pictures[i:i + cols * rows], times[i:])]
        lines = math.ceil(len(part) / cols)
        size = (w * cols, h * lines)
        big = numpy.full((size[1], size[0]), 16, numpy.uint8)
        colour = numpy.full((2, size[1] // 2, size[0] // 2), 128, numpy.uint8)
        for n, p in enumerate(part):
            y, x = n // cols * h, n % cols * w
            big[y:y + h, x:x + w] = p[:h]
            colour[:, y // 2:(y + h) // 2, x // 2:(x + w) // 2] = p[h:].reshape(2, h // 2, w // 2)
        name = f"zoom/s{int(times[i] * 100):07d}-{int(every * 100)}" + ("-" + "-".join(map(str, crop)) if crop else "") + f"-{len(part)}.jpg"
        subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "%dx%d" % size, "-i",
                        "pipe:0", "-frames:v", "1", "-q:v", "3", as_input(folder / name)], input=big.tobytes() + colour.tobytes(),
                       check=True, capture_output=True)
        sheets.append({"file": name, "from": fine_stamp(times[i]), "to": fine_stamp(times[i + len(part) - 1]), "pictures": len(part),
                       "tokens": tokens(*size)})
    return sheets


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
