"""Pass 1: look at the whole video cheaply, keep every distinct picture, and make the overview."""
import collections
import math
import re
import shutil
import subprocess

import index_store as store
import ocr
import redact
import terms
from ingest import as_input
from zoom import BUDGETS, tokens

FPS = 4             # looks per second
CHUNK = 60          # seconds per step. Each step keeps its first frame, so no gap can exceed this
MAX_GAP = 60        # FR-18, as changed by the owner
LONG_SIDE = 960     # size used for comparing
CELL = 8            # frames are compared in 8 x 8 pixel cells, so one changed letter is noticed
SHEET_TOKENS = 1568  # the most that older models accept without shrinking the image
SHEET_SHARE = 0.6   # part of the budget that contact sheets may use
RUN_SHARE = 0.75    # part a run may use; the rest is for follow-up zooms

CUES = re.compile(r"you can see|you see here|look at|right here|over here|on (?:the|my|your) screen|notice|this line|"
                  r"as shown|dekh|yaha[an]|देख|दिख|यहाँ|यहां|دیکھ|یہاں", re.I)
TROUBLE = re.compile(r"\berrors?\b|exception|traceback|\bfail(?:s|ed|ure)?\b|\bcrash|\bbugs?\b|एरर|गलती|ایرر|غلطی|خرابی", re.I)
FILLER = set("the and are was you your for not but its this that these those them they our out now get got all any can see too how why who "
             "has had did does one two use used using way yes let lets okay first next last end then than when what where which while "
             "will would should also only every each own way off per via may say says said want need make makes made "
             "ہے ہیں اور کے کا کی کو میں سے نے پر یہ وہ تو بھی ایک اب کر کریں گے گا گی ہو ہم آپ اس ان جو نہیں کیا "
             "है हैं और के का की को में से ने पर यह वह तो भी एक अब कर करें हम आप इस उस जो नहीं क्या".split())
STOP = set("about after again also because been before being between could does doing from have having here into just like "
           "make more most only other over really same should some such than that their them then there these they thing this "
           "those through very want well were what when where which while will with would your going know".split())


# --- comparing frames ---

def small_size(width, height):
    scale = min(1, LONG_SIDE / max(width, height))
    return tuple(max(16, round(x * scale / 16) * 16) for x in (width, height))


def read_frames(path, start, count, size, fps=FPS):
    """`count` frames as raw YUV, one every 1/fps seconds. Each is the picture on screen at that moment,
    also when the video has long pauses between frames."""
    import numpy
    w, h = size
    p = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-protocol_whitelist", "file,pipe", "-noaccurate_seek",
                        "-ss", str(start), "-i", as_input(path), "-map", "0:V:0", "-vf",
                        f"fps={fps}:start_time=0,scale={w}:{h}:flags=area,format=yuv420p", "-frames:v", str(count),
                        "-f", "rawvideo", "pipe:1"], stdin=subprocess.DEVNULL, capture_output=True)
    each = w * h * 3 // 2
    n = len(p.stdout) // each
    return numpy.frombuffer(p.stdout[:n * each], numpy.uint8).reshape(n, h * 3 // 2, w)


def _cells(mask, cell):
    h, w = mask.shape
    return mask.reshape(h // cell, cell, w // cell, cell).sum((1, 3))


def changed(a, b):
    """Which cells differ, in brightness or colour. Small differences are compression noise."""
    import numpy
    h, w = a.shape[0] * 2 // 3, a.shape[1]
    far = numpy.maximum(a, b) - numpy.minimum(a, b)
    colour = far[h:].reshape(2, h // 2, w // 2) > 20
    return (_cells(far[:h] > 30, CELL) >= 4) | (_cells(colour[0], CELL // 2) >= 4) | (_cells(colour[1], CELL // 2) >= 4)


def texty(a):
    """Cells with many sharp edges, as in text and code."""
    import numpy
    h = a.shape[0] * 2 // 3
    y = a[:h].astype(numpy.int16)
    edge = numpy.zeros(y.shape, bool)
    edge[:, 1:] = abs(y[:, 1:] - y[:, :-1]) > 40
    return _cells(edge, CELL) >= 8


def scrolled(a, b):
    """True when b shows the content of a moved up or down, as when someone scrolls through code."""
    import numpy
    h = a.shape[0] * 2 // 3
    rows = [f[:h].reshape(h, -1, CELL).mean(2, dtype=numpy.float32) for f in (a, b)]
    columns = abs(rows[0] - rows[1]).max(0) > 8     # only where something moved
    if not columns.any():
        return False
    a, b = (r[:, columns] for r in rows)
    still = abs(a - b).mean()
    return any(min(abs(a[s:] - b[:-s]).mean(), abs(b[s:] - a[:-s]).mean()) < 0.5 * still for s in range(2, h // 3))


def distinct(frames, fps=FPS):
    """Pick every distinct picture. Yields (index, index where it first appeared, reason, changed share, text share).

    A picture is skipped only when no cell differs from the last kept one, so changed text always counts.
    Cells that never rest, such as a webcam or a blinking cursor, are left out of the comparison."""
    import numpy
    if not len(frames):
        return
    n, step = len(frames), [None]
    step += [changed(frames[i - 1], frames[i]) for i in range(1, n)]
    step[0] = numpy.zeros_like(step[1]) if n > 1 else None
    yield 0, 0, "interval", 0.0, round(float(texty(frames[0]).mean()), 4)
    if n == 1:
        return
    # A cell is restless when it changed in over a third of the looks around this moment.
    half = int(2.5 * fps)
    total = numpy.cumsum(numpy.stack([numpy.zeros_like(step[0]), *step]).astype(numpy.int16), axis=0)

    def restless(i):
        a, b = max(0, i - half), min(n, i + half + 1)
        return (total[b] - total[a]) > max(4, 0.35 * (b - a))

    ref, kept_at, since, last_move, before = 0, 0, None, 0, None
    changed_at = numpy.zeros(step[0].shape, numpy.int32)    # per cell, so movement elsewhere does not matter

    def row(i, why, diff):
        return i, since if since is not None else i, why, round(float(diff.mean()), 4), \
            round(float((texty(frames[i]) & diff).mean()), 4)

    for i in range(1, n):
        rest = ~restless(i)
        changed_at[step[i]] = i
        moved = step[i] & rest
        whole = changed(frames[ref], frames[i])
        now = whole & rest
        if i - kept_at >= 2 * fps and step[i].any() and (texty(frames[i]) & whole).any() and scrolled(frames[i - 1], frames[i]):
            yield row(i, "scroll", whole)
            ref, kept_at, since, before, last_move = i, i, None, None, i
            continue
        if step[i].mean() > 0.5 and step[i - 1].mean() < 0.25 and i > 1 and since is None:
            since, last_move = i, i     # a cut to a new scene
            before = whole
            continue
        if since is not None and before is not None and moved.any():
            hit = (moved & before).sum()
            if i - last_move >= 2 and hit >= max(2, 0.3 * before.sum()):
                yield row(i - 1, "text", before)    # it is about to be replaced, so save it first
                ref, kept_at, since = i - 1, i - 1, None
                whole = changed(frames[ref], frames[i])
                now = whole & rest
        if moved.any():
            last_move = i
        if not now.any():
            if since is not None and before is not None and before.sum() >= 3 and kept_at < i - 1:
                yield row(i - 1, "flash", before)   # it appeared and vanished again
                kept_at = i - 1
            since = None
        else:
            if since is None:
                since, last_move = i, i
            limit = 2 if texty(frames[i]).mean() > 0.04 else 5
            # New text that stands still. Replaced text changes once or twice; moving things keep changing.
            few = total[i + 1] - total[max(0, i - 2 * half)] <= 2
            settled = now & few & (i - changed_at >= fps) & texty(frames[i])
            if i - last_move >= fps or settled.any() or i - since >= limit * fps:
                yield row(i, "scene" if now.mean() > 0.4 else "text" if (texty(frames[i]) & now).any() else "image", now)
                ref, kept_at, since = i, i, None
        if since is None and whole.mean() > 0.25 and i - kept_at >= 5 * fps:
            yield row(i, "motion", whole)           # everything moves: sample it at a steady pace
            ref, kept_at = i, i
        before = now if since is not None else None
    if since is not None and kept_at < n - 1:
        yield row(n - 1, "text", before)


# --- pictures ---

FONT = {  # 3 x 5 dots, one digit per row
    "0": "75557", "1": "26227", "2": "71747", "3": "71717", "4": "55711", "5": "74717", "6": "74757", "7": "71122",
    "8": "75757", "9": "75717", ":": "02020", ".": "00002"}


def stamp(t):
    m, s = divmod(int(t), 60)
    return f"{m // 60}:{m % 60:02d}:{s:02d}" if m >= 60 else f"{m:02d}:{s:02d}"


def fine_stamp(t):
    return stamp(t) if abs(t - round(t)) < 0.005 else f"{stamp(t)}.{int(round(t % 1, 2) * 100):02d}"


def draw_time(frame, text):
    """A copy with the time in the corner. Done here because many ffmpeg builds cannot draw text."""
    import numpy
    out, (rows, w) = frame.copy(), frame.shape
    h = rows * 2 // 3
    dot = max(1, w // 200)
    box = numpy.zeros((7, 4 * len(text) + 1), bool)
    for i, ch in enumerate(text):
        for r, bits in enumerate(FONT[ch]):
            for c in range(3):
                box[r + 1, 4 * i + 1 + c] = int(bits) >> (2 - c) & 1
    big = box.repeat(dot, 0).repeat(dot, 1)[:h, :w]
    out[:big.shape[0], :big.shape[1]] = numpy.where(big, 235, 16)
    ch, cw = big.shape[0] // 2, big.shape[1] // 2
    out[h:].reshape(2, h // 2, w // 2)[:, :ch, :cw] = 128
    return out


def cell_size(width, height, grid=3):
    """Largest thumbnail for a grid x grid sheet that every model can read without shrinking."""
    for w in range(1568 // grid // 2 * 2, 15, -2):
        h = max(2, round(w * height / width / 2) * 2)
        if h * grid <= 1568 and tokens(w * grid, h * grid) <= SHEET_TOKENS:
            return w, h
    return 16, 16


def save_thumbs(frames, times, folder, names, size, cell):
    if not names:
        return
    raw = b"".join(draw_time(f, stamp(t)).tobytes() for f, t in zip(frames, times))
    scratch = folder / "new-%03d.jpg"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "%dx%d" % size,
                    "-r", "1", "-i", "pipe:0", "-vf", "scale=%d:%d" % cell, "-q:v", "3", as_input(scratch)],
                   input=raw, check=True, capture_output=True)
    for i, name in enumerate(names, 1):
        (folder / f"new-{i:03d}.jpg").replace(folder / name)


# --- stage 1: scan ---

def span(manifest):
    """The requested part of the video, in seconds."""
    chosen = manifest["settings"].get("range")
    return tuple(chosen) if chosen else (0, manifest["media"]["duration_s"])


def scan(ctx, progress):
    """Stage: write frames.jsonl, one row per distinct picture, with a thumbnail each."""
    import numpy
    manifest, media = ctx["manifest"], ctx["manifest"]["media"]
    start, end = span(manifest)
    size = small_size(media["width"], media["height"])
    cell = cell_size(media["width"], media["height"])
    thumbs, file, last = ctx["dir"] / "thumbs", ctx["dir"] / "frames.jsonl", ctx["dir"] / "last.npy"
    if not progress:
        shutil.rmtree(thumbs, ignore_errors=True)
    thumbs.mkdir(exist_ok=True)
    rows = store.read_rows(file, progress.get("rows", 0))
    while (at := progress.get("at", start)) < end or not progress:
        length = min(CHUNK, end - at)
        frames = read_frames(ctx["video"], at, max(1, math.ceil(length * FPS)), size)
        new, picks = [], list(distinct(frames))
        for i, first, why, diff, words in picks:
            new.append({"id": f"f{len(rows) + len(new) + 1:04d}", "t": round(at + i / FPS, 2),
                        "since": round(at + first / FPS, 2), "reason": why, "change": diff, "text": words})
        if rows and new and last.exists():      # is the first picture of this step only a repeat?
            diff = changed(numpy.load(last), frames[0])
            early = frames[:3 * FPS]
            moves = sum(changed(a, b).astype(int) for a, b in zip(early, early[1:]))
            diff &= moves < max(2, len(early) / 3)      # a webcam is not new content
            new[0]["change"], new[0]["repeat"] = round(float(diff.mean()), 4), bool(diff.sum() <= 1)
            new[0]["text"] = round(float((texty(frames[0]) & diff).mean()), 4)      # only what is new
        if len(frames):
            numpy.save(last, frames[-1])
        for r in new:
            r["thumb"] = f"thumbs/{r['id']}.jpg"
        save_thumbs([frames[p[0]] for p in picks], [r["t"] for r in new], thumbs, [r["id"] + ".jpg" for r in new], size, cell)
        rows += new
        store.write_rows(file, rows)
        progress.update(at=round(at + CHUNK, 2), rows=len(rows))
        if progress["at"] >= end:
            last.unlink(missing_ok=True)
        yield "done" if progress["at"] >= end else None


# --- stage 2: map ---

def words_of(text):
    return [w for w in (x.rstrip(".-") for x in re.findall(r"[^\W\d_][\w.+#-]{2,}", text.lower().replace(redact.MASK, " ")))
            if len(w) > 2 and w not in STOP and w not in FILLER]


def nearby(speech, a, b):
    return " ".join(s["text"] for s in speech if s["end"] >= a and s["start"] <= b)


def score(row, dwell, speech, wanted, news="", trouble=False):
    """How much a picture deserves a closer look, 0 to 1. Also records why."""
    said = nearby(speech, row["since"] - 3, row["t"] + 3)
    why = []
    value = min(row["text"] / 0.05, 1) * 0.3 + min(row["change"] / 0.3, 1) * 0.1 + min(dwell, 10) / 10 * 0.1
    if row["text"] > 0:
        why.append("text changed" if row["reason"] != "interval" else "text on screen")
    if row["reason"] == "flash":
        value, why = value + 0.3, why + ["shown only briefly"]
    if CUES.search(said):
        value, why = value + 0.15, why + ["speaker points at the screen"]
    if TROUBLE.search(said):
        value, why = value + 0.15, why + ["speaker mentions a problem"]
    if wanted & (set(words_of(said)) | set(words_of(news))):
        value, why = value + 0.25, why + ["matches the question"]
    if row.get("kind") in ("editor", "terminal") and row["text"] > 0:
        value, why = value + 0.1, why + [row["kind"]]
    if trouble:
        value, why = value + 0.3, why + ["error on screen"]
    row["look"] = why
    return round(min(value, 1), 3)


def coverage(times, start, end):
    """Longest stretch without a sampled frame, and every stretch over the limit."""
    points = [start, *sorted(times), end]
    gaps = [[a, b] for a, b in zip(points, points[1:])]
    if not times:
        return {"max_gap_s": round(end - start, 1), "gaps": [[start, end]]}
    longest = max((b - a for a, b in gaps), default=0)
    return {"max_gap_s": round(longest, 1), "gaps": [[round(a, 1), round(b, 1)] for a, b in gaps if b - a > MAX_GAP + 0.5]}


def choose(rows, count, start, end):
    """Up to `count` rows: first enough to leave no gap, then the most important."""
    if len(rows) <= count:
        return list(rows)
    picked, at = [], start
    for i, r in enumerate(rows):
        following = rows[i + 1]["t"] if i + 1 < len(rows) else None
        if not picked or following is None or following - at > MAX_GAP:
            if following is not None or end - at > MAX_GAP or not picked:
                picked.append(r)
                at = r["t"]
    if len(picked) > count:     # not enough room for full coverage; the coverage report will say so
        return [picked[i * len(picked) // count] for i in range(count)]
    taken = {id(r) for r in picked}
    rest = sorted((r for r in rows if id(r) not in taken), key=lambda r: -r["score"])
    return sorted(picked + rest[:count - len(picked)], key=lambda r: r["t"])


def split_chapters(rows, speech, start, end):
    """Chapter times, cut at big picture changes and long pauses."""
    length = end - start
    shortest, longest = max(20, length / 25), max(240, length / 8)
    options = [(r["since"], r["change"] + r["text"]) for r in rows if r["reason"] not in ("interval", "motion", "flash")]
    options += [(b["start"], min((b["start"] - a["end"]) / 10, 0.5)) for a, b in zip(speech, speech[1:])
                if b["start"] - a["end"] >= 1.5]
    cuts = [start, end]
    for t, strength in sorted(options, key=lambda o: (-o[1], o[0])):
        if strength >= 0.15 and len(cuts) < 26 and all(abs(t - c) >= shortest for c in cuts):
            cuts.append(t)
    while True:                 # nothing may be so long that it hides detail
        cuts.sort()
        wide = next(((a, b) for a, b in zip(cuts, cuts[1:]) if b - a > longest), None)
        if not wide:
            return cuts
        a, b = wide
        inside = [o for o in options if a + shortest <= o[0] <= b - shortest]
        middle = (a + b) / 2
        cuts.append(max(inside, key=lambda o: (o[1], -abs(o[0] - middle)))[0] if inside else round(middle, 2))


def make_chapters(rows, speech, start, end):
    cuts = split_chapters(rows, speech, start, end)
    parts = []
    for a, b in zip(cuts, cuts[1:]):
        parts.append([s for s in speech if a <= s["start"] < b])
    seen_in = collections.Counter(w for p in parts for w in {w for s in p for w in words_of(s["text"])})
    chapters = []
    for a, b, said in zip(cuts, cuts[1:], parts):
        counts = collections.Counter(w for s in said for w in words_of(s["text"]))
        weight = {w: n * math.log(1 + len(parts) / seen_in[w]) for w, n in counts.items()}
        good = [s for s in said if not s["flags"]]
        best = max(good, key=lambda s: sum(weight[w] for w in set(words_of(s["text"]))), default=None)
        top = sorted((r["score"] for r in rows if a <= r["t"] < b), reverse=True)[:3]
        chapters.append({"start": round(a, 2), "end": round(b, 2),
                         "topic": best["text"][:120] if best else None,      # a quote, not a conclusion
                         "terms": sorted(weight, key=lambda w: (-weight[w], w))[:6],
                         "importance": round(sum(top) / len(top), 3) if top else 0.0})
    return chapters


def make_sheet(folder, rows, out, grid, cell):
    lines = math.ceil(len(rows) / grid)
    listing = folder / "sheets" / "list.txt"
    listing.write_text("".join(f"file '../{r['thumb']}'\nduration 1\n" for r in rows))   # our own safe names
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-vf",
                    f"scale={cell[0]}:{cell[1]},tile={grid}x{lines}", "-frames:v", "1", "-q:v", "3", as_input(out)],
                   check=True, capture_output=True)
    listing.unlink()
    return tokens(cell[0] * grid, cell[1] * lines)


def overview(ctx, progress):
    """Stage: scores, chapters, contact sheets and the coverage check."""
    manifest, folder = ctx["manifest"], ctx["dir"]
    media, settings = manifest["media"], manifest["settings"]
    start, end = span(manifest)
    rows = store.read_rows(folder / "frames.jsonl")
    speech = store.read_rows(folder / "speech.jsonl")
    seen = store.read_rows(folder / "ocr.jsonl")
    terms.mark(speech, seen)
    store.write_rows(folder / "speech.jsonl", speech)
    news, before, trouble = {}, set(), set()        # lines of text that were not on the picture before
    for r in rows:
        lines = {x.strip() for b in seen if b["frame"] == r["id"] for x in b["text"].split("\n")}
        if lines:
            news[r["id"]], before, old = "\n".join(sorted(lines - before)), lines, before
            # error messages in a terminal or window, but not `catch (error)` in code or "Failed jobs" on a slide
            if any(ocr.TROUBLE.search(x) for b in seen if b["frame"] == r["id"] and b["kind"] != "code" and
                   (b["kind"] == "terminal" or r.get("kind") != "slide") for x in b["text"].split("\n") if x.strip() not in old):
                trouble.add(r["id"])
    wanted = set(words_of(settings.get("question") or ""))
    for r, following in zip(rows, [*rows[1:], {"t": end}]):
        r["score"] = score(r, following["t"] - r["t"], speech, wanted, news.get(r["id"], ""), r["id"] in trouble)
    store.write_rows(folder / "frames.jsonl", rows)
    store.write_json(folder / "chapters.json", make_chapters(rows, speech, start, end))

    limit, usual = BUDGETS[settings["budget"]]
    cell = cell_size(media["width"], media["height"])
    most = max(1, int(limit * SHEET_SHARE / tokens(cell[0] * 3, cell[1] * 3)))
    # Half as many again as full coverage needs, so important moments between those also fit.
    grid, need = 3, min(len(rows), max(usual * 9, int(1.5 * (end - start) / MAX_GAP)))
    if need > most * 9:
        grid, cell = 4, cell_size(media["width"], media["height"], 4)
    shown = choose(rows, min(need, most * grid * grid), start, end)
    shutil.rmtree(folder / "sheets", ignore_errors=True)
    (folder / "sheets").mkdir()
    sheets = []
    for i in range(0, len(shown), grid * grid):
        part, file = shown[i:i + grid * grid], f"sheets/s{len(sheets) + 1:02d}.jpg"
        sheets.append({"file": file, "times": [r["t"] for r in part], "ids": [r["id"] for r in part],
                       "tokens": make_sheet(folder, part, folder / file, grid, cell)})
    manifest["view"] = {"range": [start, end], "budget": settings["budget"], "budget_tokens": limit, "distinct": len(rows),
                        "sheets": sheets, "frames": [], "tokens": sum(s["tokens"] for s in sheets),
                        "coverage": coverage([r["t"] for r in shown], start, end)}
    yield "done"
