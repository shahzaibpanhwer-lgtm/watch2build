"""Stage: read text on screen with Tesseract: find the editor, terminal and other areas, keep line numbers and indentation.

The result is a draft. Claude checks code against the picture before calling it verified."""
import hashlib
import os
import re
import shutil
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

import index_store as store
import redact
from ingest import as_input

EXTENSIONS = ("py js ts jsx tsx mjs cjs json html css scss md yml yaml toml ini env sh bash ps1 java kt go rs c h cpp hpp cs rb "
              "php swift sql xml vue svelte dart lua r ipynb txt cfg conf gradle tf").split()
FILE_NAME = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:" + "|".join(EXTENSIONS) + r")|Dockerfile|Makefile)(?![\w-])")
CODE = re.compile(r"[{};]\s*$|^\s*[})\]]|=>|[=!]==?|\w\(.*\)|\w\($|:\s*$|^\s*(?://|#|/\*|\*|<[/!\w])|"
                  r"\b(?:def|class|import|from|return|const|let|var|function|async|await|if|else|for|while|try|except|public|"
                  r"private|static|void|int|fn|func|package|export|SELECT|INSERT|FROM)\b|^\s*[\w\"'.-]+\s*[:=]\s*\S")
PROMPT = re.compile(r"^\s*(?:\(\S+\)\s*)?(?:[\w.@~:/\\-]*[$%❯➜]|[\w.-]+@[\w.-]+\S*\s?[#>]|PS\s?[A-Z]:.*>|[A-Z]:\\.*>|>>>|>)\s+\S")
COMMAND = re.compile(r"^\W{0,3}(?:sudo |npm |npx |yarn |pnpm |pip3? |python3? |node |git |docker |cd |ls\b|mkdir |curl |cargo |go run|"
                     r"uvicorn |pytest|apt |brew )")
PANEL = re.compile(r"\bTERMINAL\b|\bDEBUG CONSOLE\b|\bPROBLEMS\b.*\bOUTPUT\b")
ADDRESS = re.compile(r"https?://\S+|\blocalhost:\d+|\b(?:[\w-]+\.)+(?:com|org|io|dev|net|ai|app)(?:/\S*)?\b")
TROUBLE = re.compile(r"\w*(?:Error|Exception)\b|\berror\b|\bfailed\b|\bfatal\b|Traceback|\bERR!|\bundefined is not\b|\bnot found\b|"
                     r"\bENOENT\b|\bEADDRINUSE\b|\bpanic:|Segmentation fault", re.I)
TIDY = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-", "…": "...", "\u00a0": " "})


def installed():
    return shutil.which("tesseract") is not None


def native_gray(video, t, media):
    """The picture at time t in full size, brightness only."""
    import numpy
    p = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-protocol_whitelist", "file,pipe", "-noaccurate_seek", "-ss",
                        str(t), "-i", as_input(video), "-map", "0:V:0", "-vf", "fps=4:start_time=0,format=gray", "-frames:v", "1",
                        "-f", "rawvideo", "pipe:1"], stdin=subprocess.DEVNULL, capture_output=True)
    w, h = media["width"], media["height"]
    if len(p.stdout) < w * h:
        return None
    return numpy.frombuffer(p.stdout[:w * h], numpy.uint8).reshape(h, w)


def tesseract(image, mode, scale, languages="eng", only=None):
    """Words with boxes, in the pixels of the image given. Dark screens are inverted. Enlarging helps
    Tesseract only; pictures given to Claude are never enlarged."""
    import numpy
    if min(image.shape) < 8:
        return []
    if numpy.median(image) < 110:
        image = 255 - image
    h, w = image.shape
    if scale != 1:
        size = (round(w * scale), round(h * scale))
        data = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                               "-i", "pipe:0", "-vf", "scale=%d:%d:flags=lanczos" % size, "-f", "image2pipe", "-c:v", "pgm",
                               "pipe:1"], input=image.tobytes(), capture_output=True).stdout
    else:
        data = b"P5 %d %d 255\n" % (w, h) + image.tobytes()
    p = subprocess.run([shutil.which("tesseract"), "stdin", "stdout", "-l", languages, "--psm", str(mode), "-c",
                        "tessedit_create_tsv=1", *(["-c", "tessedit_char_whitelist=" + only] if only else [])], input=data, capture_output=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    words = []
    for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = line.split("\t")
        if len(c) == 12 and c[0] == "5" and c[11].strip():
            x, y, ww, hh = (int(v) / scale for v in c[6:10])
            words.append({"x": x, "y": y, "w": ww, "h": hh, "conf": float(c[10]), "text": c[11].strip().translate(TIDY)})
    return words


# --- layout ---

def rows_of(words):
    """Group words into rows by their vertical middle."""
    rows = []
    for w in sorted(words, key=lambda w: w["y"] + w["h"] / 2):
        mid = w["y"] + w["h"] / 2
        if rows and abs(mid - rows[-1]["mid"]) < 0.5 * max(rows[-1]["h"], min(w["h"], 40)):
            r = rows[-1]
            r["words"].append(w)
            r["mid"] = statistics.mean(x["y"] + x["h"] / 2 for x in r["words"])
            r["h"] = statistics.median(x["h"] for x in r["words"])
        else:
            rows.append({"mid": mid, "h": min(w["h"], 40), "words": [w]})
    for r in rows:
        r["words"].sort(key=lambda w: w["x"])
    return rows


def gutter(words):
    """A column of line numbers: whole numbers, right-aligned, rising by the same step as they go down."""
    numbers = [w for w in words if re.fullmatch(r"\d{1,5}", w["text"])]
    best = []
    for anchor in numbers:
        right = anchor["x"] + anchor["w"]
        column = sorted((w for w in numbers if abs(w["x"] + w["w"] - right) <= 5), key=lambda w: w["y"])
        if len(column) < 4 or len(column) <= len(best):
            continue
        slopes = [(b["y"] - a["y"]) / (int(b["text"]) - int(a["text"])) for a, b in zip(column, column[1:])
                  if int(b["text"]) > int(a["text"])]
        if len(slopes) < 3:
            continue
        pitch = statistics.median(slopes)
        if pitch < 6:
            continue
        zero = statistics.median(w["y"] + w["h"] / 2 - pitch * int(w["text"]) for w in column)
        good = [w for w in column if abs(w["y"] + w["h"] / 2 - zero - pitch * int(w["text"])) < 0.35 * pitch]
        if len(good) >= 4:      # neighbours only give a rough step, so fit the whole column
            x, y = [int(w["text"]) for w in good], [w["y"] + w["h"] / 2 for w in good]
            mx, my = statistics.mean(x), statistics.mean(y)
            pitch = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sum((a - mx) ** 2 for a in x)
            zero = my - pitch * mx
        if len(good) >= 4 and len(good) >= 0.6 * len(column) and len(good) > len(best):
            best, found = good, {"pitch": pitch, "zero": zero, "right": right, "left": min(w["x"] for w in good),
                                 "first": int(good[0]["text"]), "last": int(good[-1]["text"]), "words": good}
    return found if best else None


def stretch(side, gray):
    """Follow the number column up and down by its ink, because single digits are often not recognised."""
    import numpy
    height, pitch = gray.shape[0], side["pitch"]
    digit = statistics.median(w["w"] / len(w["text"]) for w in side["words"])
    x1, x2 = max(0, int(side["right"] - digit * 1.1)), int(side["right"] + 2)
    seen = [int(side["zero"] + pitch * int(w["text"])) for w in side["words"]]
    column = gray[:, x1:x2].astype(numpy.int16)
    back = float(numpy.median(column[min(seen):max(seen) + 1]))
    # How strong the ink of recognised numbers is, so faint numbers on any theme count.
    ink = lambda y: abs(column[max(0, int(y - 0.4 * pitch)):int(y + 0.4 * pitch) + 1] - back)
    strong = statistics.median(float(ink(y).max()) for y in seen)
    plain = statistics.median(float((ink(y) > 0.5 * strong).mean()) for y in seen)

    def there(n):
        y = side["zero"] + pitch * n
        if n < 1 or y - 0.4 * pitch < 0 or y + 0.4 * pitch > height:
            return False
        cut = ink(y)
        marked = cut > 0.5 * strong
        rows = marked.any(axis=1)
        # A digit: about as much ink as the others, with clear space above and below it.
        # Nothing may stand directly beside the number, or it is part of a word such as a tab title.
        size = len(str(n))
        for a, b in ((side["right"] + 2, side["right"] + 0.9 * digit), (side["right"] - (size + 1) * digit, side["right"] - (size + 0.2) * digit)):
            beside = gray[max(0, int(y - 0.3 * pitch)):int(y + 0.3 * pitch) + 1, max(0, int(a)):max(1, int(b))].astype(numpy.int16)
            if beside.size and (abs(beside - back) > 0.6 * strong).any():
                return False
        return 0.2 * plain < marked.mean() < 3 * plain + 0.05 and not (rows[0] or rows[-1])
    while there(side["first"] - 1):
        side["first"] -= 1
    while there(side["last"] + 1):
        side["last"] += 1
    return side


def blocks_of(words):
    """Split words into areas: side by side at wide gaps, above each other at big vertical gaps."""
    pieces = []
    for r in rows_of(words):
        size = max(r["h"], 8)
        for w in r["words"]:
            last = pieces[-1] if pieces and pieces[-1]["row"] is r else None
            if last and w["x"] - last["x2"] < 3 * size:
                last["words"].append(w)
                last["x2"] = max(last["x2"], w["x"] + w["w"])
            else:
                pieces.append({"row": r, "words": [w], "x1": w["x"], "x2": w["x"] + w["w"], "mid": r["mid"], "h": size})
    blocks = []
    for p in pieces:
        text = " ".join(w["text"] for w in p["words"])
        home = None
        if not PANEL.search(text):
            for b in blocks:
                gap = p["mid"] - b["mid"]
                if (0 < gap < 3.2 * max(b["h"], p["h"]) and p["x1"] < b["x2"] + 2 * p["h"] and p["x2"] > b["x1"] - 2 * p["h"]
                        and 0.55 < p["h"] / b["h"] < 1.8):
                    home = b if home is None or b["mid"] > home["mid"] else home
        if home:
            home["pieces"].append(p)
            home.update(x1=min(home["x1"], p["x1"]), x2=max(home["x2"], p["x2"]), mid=p["mid"], h=(home["h"] + p["h"]) / 2)
        else:
            blocks.append({"pieces": [p], "x1": p["x1"], "x2": p["x2"], "mid": p["mid"], "h": p["h"], "panel": bool(PANEL.search(text))})
    return blocks


def join_code(blocks):
    """Put code back together that was split at blank lines."""
    def mids(b):
        return [p["mid"] for p in b["pieces"]]
    kinds = [kind_of([" ".join(w["text"] for w in p["words"]) for p in b["pieces"]], b["panel"]) for b in blocks]
    order = sorted(range(len(blocks)), key=lambda i: mids(blocks[i])[0])
    out = []
    for i in order:
        b, home = blocks[i], None
        for o in out:
            steps = [y - x for m in (mids(o), mids(b)) for x, y in zip(m, m[1:]) if y - x > 6]
            pitch = min(steps, default=2 * b["h"])
            if ("code" in (o["kind"], kinds[i]) and "terminal" not in (o["kind"], kinds[i]) and 0.7 < b["h"] / o["h"] < 1.45
                    and b["x1"] < o["x2"] and b["x2"] > o["x1"] and b["x1"] < o["x1"] + 0.5 * (o["x2"] - o["x1"])
                    and -0.5 * pitch < mids(b)[0] - mids(o)[-1] < 3.4 * pitch):
                home = o
        if home:
            home["pieces"] += b["pieces"]
            home["pieces"].sort(key=lambda p: p["mid"])
            home.update(x1=min(home["x1"], b["x1"]), x2=max(home["x2"], b["x2"]), kind="code")
        else:
            out.append({**b, "kind": kinds[i]})
    return out


def kind_of(lines, panel=False):
    """What a block of text lines looks like."""
    lines = [x for x in lines if x.strip()]
    if not lines:
        return "text"
    prompts = sum(bool(PROMPT.search(x) or COMMAND.search(x)) for x in lines)
    if not panel and prompts < 0.3 * len(lines) and not any(PROMPT.search(x) for x in lines):
        prompts = 0         # a slide may name one command
    code = sum(bool(CODE.search(x)) for x in lines) / len(lines)
    if panel or prompts and prompts >= 0.08 * len(lines) and not (code > 0.6 and len(lines) > 8 and prompts < 2):
        return "terminal"
    return "code" if len(lines) >= 3 and code >= 0.5 else "text"


def char_width(rows):
    """Width of one character in a monospace font: the distance that best divides the gaps between word starts."""
    long = [w["w"] / len(w["text"]) for r in rows for w in r["words"] if len(w["text"]) >= 4 and w["conf"] > 60]
    if not long:
        return 0
    guess = statistics.median(long)
    steps = [b["x"] - a["x"] for r in rows for a, b in zip(r["words"], r["words"][1:])
             if a["conf"] > 60 and b["conf"] > 60 and b["x"] - a["x"] < 40 * guess]
    if len(steps) < 8:
        return guess
    tries = [guess * (0.92 + 0.004 * i) for i in range(56)]
    return min(tries, key=lambda c: statistics.mean(min(abs(s / c - round(s / c)), 0.3) for s in steps))


def brackets(gray, line, char, pitch):
    """Read a very short line again as brackets only: Tesseract turns `});` into random letters."""
    import numpy
    y, x, half = round(line["y"]), round(line["x"]), round(pitch / 2)
    cut = gray[max(0, y - half):y + half, max(0, x - 4):x + round((len(line["text"]) + 1) * char) + 4]
    pad = numpy.full((cut.shape[0] + 16, cut.shape[1] + 40), int(numpy.median(cut)), numpy.uint8)
    pad[8:8 + cut.shape[0], 20:20 + cut.shape[1]] = cut
    return "".join(w["text"] for w in tesseract(pad, 7, 2, only="(){}[];,</>"))


def grow_right(gray, box):
    """Move the right side of a box outwards while text goes on, in case the first pass missed the last words."""
    import numpy
    x1, y1, x2, y2 = (int(v) for v in box)
    area = gray[max(0, y1):y2, x1:].astype(numpy.int16)
    ink = (abs(area - numpy.median(area[:, :max(1, x2 - x1)])) > 60).any(axis=0)
    at, step = x2 - x1, 36
    while at < ink.size and 0 < ink[at:at + step].sum() < 0.98 * step:
        at += step
    return [box[0], box[1], min(gray.shape[1], x1 + at), box[3]]


def fine_lines(gray, box, languages="eng", numbers=None):
    """Second, careful reading of one area. Returns (lines, character width).

    Every row of the area is listed: with its text, as blank, or as unreadable when there is ink but no text."""
    import numpy
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    area = gray[y1:y2, x1:x2]
    words = tesseract(area, 6, 2, languages)
    rows = rows_of(words)
    wide = char_width(rows)
    if not wide:
        return [], 0
    mids = [r["mid"] + y1 for r in rows]
    if numbers:
        pitch, zero = numbers["pitch"], numbers["zero"]
    else:
        steps = [b - a for a, b in zip(mids, mids[1:]) if b - a > 6]
        if not steps:
            pitch, zero = 20.0, mids[0]
        else:
            small = [s for s in steps if s < 1.4 * min(steps)]
            pitch = statistics.median(small)
            zero = mids[0]
    slots = {}
    for r, mid in zip(rows, mids):
        slots.setdefault(round((mid - zero) / pitch), []).extend(r["words"])
    if numbers:
        first, last = round((y1 - zero) / pitch + 0.5), round((y2 - zero) / pitch - 0.5)
        first, last = max(first, 1), max(last, 1)
    else:
        first, last = min(slots), max(slots)
    out = []
    back = float(numpy.median(area))

    def ink_at(n):
        """(first, last) column with ink in row n, or None."""
        middle = zero + pitch * n
        a, b = int(middle - 0.35 * pitch), int(middle + 0.35 * pitch)
        if a < 0 or b > gray.shape[0]:
            return None
        cut = abs(gray[a:b, x1:x2].astype(numpy.int16) - back) > 60
        columns = numpy.flatnonzero(cut.any(axis=0))
        return (int(columns[0]) + x1, int(columns[-1]) + x1) if cut.sum() > 12 else None

    def loose(n):
        """Ink in row n that is a line of text: not a bar, border or panel, which have no clear space around them."""
        middle = zero + pitch * n
        edge = [int(middle - 0.5 * pitch), int(middle + 0.5 * pitch)]
        return ink_at(n) and all(0 <= e < gray.shape[0] and (abs(gray[e, x1:x2].astype(numpy.int16) - back) < 60).all() for e in edge)
    if not numbers:     # without line numbers, only the ink shows that a line was missed at the end
        while loose(first - 1):
            first -= 1
        while loose(last + 1):
            last += 1
    for n in range(first, last + 1):
        found, middle = sorted(slots.get(n, []), key=lambda w: w["x"]), zero + pitch * n
        line = {"n": n if numbers else None, "y": round(middle, 1), "x": None, "text": "", "conf": None}
        if found:
            text, start = "", found[0]["x"]
            for w in found:
                column = round((w["x"] - start) / wide)
                text += " " * (max(1, column - len(text)) if text else 0) + w["text"]
            line.update(x=round(start + x1, 1), text=text, conf=round(statistics.mean(w["conf"] for w in found) / 100, 2))
            if ink := ink_at(n):
                line["end"] = ink[1]        # the width of the line is a second witness for its length
            if len(text) <= 4 and (line["conf"] < 0.85 or not re.search(r"\w", text)):
                again = brackets(gray, line, wide, pitch)
                if again:
                    line.update(text=again, conf=max(line["conf"], 0.8))
                elif line["conf"] < 0.85:
                    line.update(text=None, conf=None)
        elif ink := ink_at(n):
            line["text"], columns = None, round((ink[1] - ink[0]) / wide)
            if columns <= 4:
                short = brackets(gray, {**line, "x": ink[0], "text": " " * max(1, columns)}, wide, pitch)
                if short:
                    line.update(x=float(ink[0]), text=short, conf=0.8)
        out.append(line)
    while out and out[-1]["text"] == "":
        out.pop()
    return out, wide


def read_screen(gray, languages="eng"):
    """Everything readable in one picture: {"kind", "file", "blocks"}. Blocks have kind, box, conf, text and, for
    code, lines with their number and position."""
    height, width = gray.shape
    words = [w for w in tesseract(gray, 11, 1.5 if max(gray.shape) <= 2000 else 1, languages) if w["conf"] > 30]
    if len(words) < 12:     # large text, as in slides and diagrams, reads better when made smaller
        smaller = [w for w in tesseract(gray, 11, 0.5, languages) if w["conf"] > 30]
        words = smaller if len(smaller) > len(words) else words
    side = gutter(words)
    blocks, code_box = [], None
    if side:
        stretch(side, gray)
        taken = {id(w) for w in side["words"]}
        top, bottom = side["zero"] + side["pitch"] * (side["first"] - 0.5), side["zero"] + side["pitch"] * (side["last"] + 0.5)
        inside = [w for w in words if id(w) not in taken and w["x"] > side["right"] and top < w["y"] + w["h"] / 2 < bottom]
        left = max((w["x"] + w["w"] for w in side["words"]), default=side["right"])
        code_words = {id(x) for x in inside}
        words = [w for w in words if id(w) not in taken and id(w) not in code_words
                 and not (side["left"] - 5 <= w["x"] <= side["right"] + 5 and top < w["y"] + w["h"] / 2 < bottom)]
        if inside:
            # Code reaches as far right as its longest unbroken row; a minimap or a second pane starts after a wide gap.
            right = max(p["x2"] for b in blocks_of(inside) for p in b["pieces"] if p["x1"] < left + 0.35 * width)
            code_box = [left + 3, top, min(width, right + 2 * side["pitch"]), bottom]
    if code_box:
        code_box = grow_right(gray, code_box)
        lines, wide = fine_lines(gray, code_box, numbers=side)
        if lines:
            blocks.append({"kind": "code", "box": code_box, "lines": lines, "char": wide, "numbered": True, "edge": side["right"]})
    for b in join_code(blocks_of(words)):
        text, kind = [" ".join(w["text"] for w in p["words"]) for p in b["pieces"]], b["kind"]
        top, bottom = b["pieces"][0]["mid"] - b["h"], b["pieces"][-1]["mid"] + b["h"]
        box = [max(0, b["x1"] - 6), max(0, top), min(width, b["x2"] + 2 * b["h"]), min(height, bottom)]
        if kind != "text":
            box = grow_right(gray, box)
            lines, wide = fine_lines(gray, box)
            if lines:
                blocks.append({"kind": kind, "box": box, "lines": lines, "char": wide, "numbered": False, "edge": box[0]})
                continue
        conf = statistics.mean(w["conf"] for p in b["pieces"] for w in p["words"]) / 100
        blocks.append({"kind": "text", "box": box, "text": "\n".join(text), "conf": round(conf, 2), "size": b["h"]})
    code = [b["box"] for b in blocks if b["kind"] == "code"]        # a stray word inside code was read twice
    blocks = [b for b in blocks if b["kind"] != "text" or not any(
        c[0] <= b["box"][0] and c[1] <= b["box"][1] and b["box"][2] <= c[2] + 40 and b["box"][3] <= c[3] for c in code)]
    for b in blocks:
        b["box"] = [round(v) for v in (b["box"][0], b["box"][1], b["box"][2] - b["box"][0], b["box"][3] - b["box"][1])]
        if "lines" in b:
            b["text"] = "\n".join(x["text"] if x["text"] is not None else "[unreadable]" for x in b["lines"])
            sure = [x["conf"] for x in b["lines"] if x["conf"] is not None]
            b["conf"] = round(statistics.mean(sure), 2) if sure else 0.0
    return {"kind": screen_kind(blocks, width, height), "file": file_name(blocks, height), "blocks": blocks}


def file_name(blocks, height):
    """The file being edited: the name seen most often above the code, in the title, tab or path."""
    code = [b for b in blocks if b["kind"] == "code"]
    limit = min([b["box"][1] + 12 for b in code], default=0.15 * height)
    seen = {}
    for b in blocks:
        if b["kind"] == "text" and b["box"][1] < limit:
            rows = b["text"].split("\n")
            step = b["box"][3] / max(1, len(rows))
            for i, row in enumerate(rows):
                if b["box"][1] + i * step < limit:
                    for name in FILE_NAME.findall(row):
                        name = name.split("/")[-1]
                        seen[name] = seen.get(name, 0) + 1
    return max(seen, key=seen.get) if code and seen else None


def screen_kind(blocks, width, height):
    share = {"code": 0, "terminal": 0}
    for b in blocks:
        if b["kind"] in share:
            share[b["kind"]] += sum(bool(x["text"]) for x in b["lines"])
    if max(share.values()) >= 3:
        return "editor" if share["code"] >= share["terminal"] else "terminal"
    # In camera footage the reader finds a few "letters" in leaves and curtains.
    texts = [b for b in blocks if b["kind"] == "text" and b.get("conf", 1) >= 0.5 and re.search(r"[^\W\d_]{3}|\d", b["text"])]
    if sum(len(re.sub(r"\W", "", b["text"])) for b in texts) < 12 and not max(share.values()):
        return "picture"
    if any(ADDRESS.search(b["text"]) and b["text"].count("\n") <= 1 and b["box"][1] < 0.15 * height for b in texts):
        return "browser"
    if not texts:
        return "terminal" if share["terminal"] else "picture"
    short = [b for b in texts if len(b["text"].split()) <= 5 and b["text"].count("\n") <= 1]
    if len(short) >= 5 and len(short) >= 0.7 * len(texts):
        xs, ys = [b["box"][0] for b in short], [b["box"][1] for b in short]
        if max(xs) - min(xs) > 0.3 * width and max(ys) - min(ys) > 0.3 * height:
            return "diagram"
    return "slide" if sum(len(b["text"].split()) for b in texts) >= 2 else "picture"


# --- telling edits from reading mistakes ---

def strip_of(gray, line, char, pitch):
    """The picture of one line: brightness distance from its background."""
    import numpy
    y, x = round(line["y"]), round(line["x"])
    half, wide = max(4, round(pitch * 0.45)), round((len(line["text"]) + 1) * char)
    cut = gray[max(0, y - half):y + half + 1, max(0, x - 3):x + wide].astype(numpy.int16)
    return abs(cut - numpy.median(cut)).astype(numpy.uint8) if cut.size else cut.astype(numpy.uint8)


def same_picture(a, b, char):
    """True when two line pictures show the same characters. Text may sit a few pixels higher or lower."""
    import numpy
    h, w, cell = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1]), max(4, round(char))
    if h < 9 or w < cell or abs(a.shape[1] - b.shape[1]) > 1.5 * char:
        return False
    a, b, w = a[:h, :w].astype(numpy.int16), b[:h, :w].astype(numpy.int16), w - 4
    strong = max(40, numpy.percentile(b, 98))
    best = 1.0
    for dy in range(-3, 4):
        for dx in (-1, 0, 1):
            p = a[3 + dy:h - 3 + dy, 2 + dx:w + dx]
            q = b[3:h - 3, 2:w]
            columns = abs(p - q).sum(0)
            n = columns.size // cell
            if n:
                worst = columns[:n * cell].reshape(n, cell).sum(1).max() / (strong * cell * (h - 6))
                best = min(best, float(worst))
    return best < SAME


SAME = 0.065   # measured: unedited lines up to 0.053, one-character edits from 0.079


class Memory:
    """Lines seen so far. Every sight of the same picture gets the same number, so a new number with a new text
    means a real edit, not another reading mistake."""

    def __init__(self, folder):
        self.file, self.items, self.count = folder / "lines.npz", [], 0     # items: [text, picture, number]
        if self.file.exists():
            import numpy
            with numpy.load(self.file) as data:     # plain arrays only; never unpickles
                texts = bytes(data["texts"]).decode("utf-8").split("\n")
                self.items = [[t, data[f"p{i}"], int(n)] for i, (t, n) in enumerate(zip(texts, data["numbers"]))]
                self.count = int(data["count"])

    def settle(self, gray, block):
        pitch = statistics.median([b["y"] - a["y"] for a, b in zip(block["lines"], block["lines"][1:])] or [20])
        for line in block["lines"]:
            if not line["text"] or len(line["text"]) < 3:
                continue
            picture = strip_of(gray, line, block["char"], pitch)
            for item in reversed(self.items):
                if (abs(len(item[0]) - len(line["text"])) <= 3
                        and (item[0] == line["text"] or SequenceMatcher(None, item[0], line["text"]).ratio() > 0.75)
                        and same_picture(item[1], picture, block["char"])):
                    line["same"] = item[2]
                    break
            else:
                self.count += 1
                line["same"] = self.count
                self.items.append([line["text"], picture, self.count])

    def save(self):
        import numpy
        self.items = self.items[-3000:]
        part = self.file.with_name("lines.tmp.npz")
        numpy.savez(part, texts=numpy.frombuffer("\n".join(i[0] for i in self.items).encode(), numpy.uint8),
                    numbers=numpy.array([i[2] for i in self.items]), count=self.count, **{f"p{i}": x[1] for i, x in enumerate(self.items)})
        os.replace(part, self.file)


def crop_gray(folder, frame, media):
    """The same for an index without its video: the saved crops of this picture, at their own places."""
    import numpy
    whole, found = numpy.zeros((media["height"], media["width"]), numpy.uint8), False
    for file in sorted((folder / "crops").glob(f"{frame}-*.jpg")):
        x, y, w, h = map(int, file.stem.split("-")[1:])
        p = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-protocol_whitelist", "file,pipe", "-i", as_input(file), "-vf",
                            "format=gray", "-f", "rawvideo", "pipe:1"], stdin=subprocess.DEVNULL, capture_output=True)
        if len(p.stdout) == w * h and x + w <= media["width"] and y + h <= media["height"]:
            whole[y:y + h, x:x + w] = numpy.frombuffer(p.stdout, numpy.uint8).reshape(h, w)
            found = True
    return whole if found else None


def second_readings(gray, line, char, pitch):
    """One line read again in other sizes. Different sizes make different mistakes."""
    import numpy
    y, half = round(line["y"]), round(pitch / 2)
    cut = gray[max(0, y - half):y + half, max(0, round(line["x"]) - 6):round(line["end"]) + 8]
    if min(cut.shape) < 8:
        return []
    pad = numpy.full((cut.shape[0] + 20, cut.shape[1] + 40), int(numpy.median(cut)), numpy.uint8)
    pad[10:10 + cut.shape[0], 20:20 + cut.shape[1]] = cut
    return ["".join(w["text"] for w in sorted(tesseract(pad, mode, scale), key=lambda w: w["x"]))
            for mode, scale in ((7, 1.5), (7, 2), (7, 3), (6, 2.5))]


# --- stage ---

READS = 400     # most pictures read per video, to limit the time


def worth_reading(rows, end, most):
    """The pictures to read, in time order. When there are too many, prefer those that stay on screen or bring new text."""
    rows = [(r, max(0, following["t"] - r["t"])) for r, following in zip(rows, [*rows[1:], {"t": end}]) if not r.get("repeat")]
    if len(rows) > most:
        rows = sorted(rows, key=lambda x: -(min(x[1], 10) / 10 + min(x[0]["text"] / 0.02, 1) + (x[0]["reason"] == "flash")))[:most]
    return sorted((r["id"] for r, _ in rows))


def read(ctx, progress):
    """Stage: write ocr.jsonl, one row per area of text, and note in frames.jsonl what each picture shows."""
    from scan import span
    manifest, folder = ctx["manifest"], ctx["dir"]
    frames = store.read_rows(folder / "frames.jsonl")
    if not manifest["settings"].get("ocr"):
        manifest["text"] = {"status": "unavailable", "reason": "Tesseract is not installed, so Claude reads the pictures alone.",
                            "read": 0, "of": len(frames)}
        store.write_rows(folder / "ocr.jsonl", [])
        yield "done"
        return
    if not progress:
        (folder / "lines.npz").unlink(missing_ok=True)
        progress.update(next=0, rows=0, todo=worth_reading(frames, span(manifest)[1], READS))
        for f in frames:
            f.pop("kind", None)
            f.pop("secrets", None)
    by_id, rows, todo = {f["id"]: f for f in frames}, store.read_rows(folder / "ocr.jsonl", progress["rows"]), progress["todo"]
    at_once = min(os.cpu_count() or 2, 8)
    memory = Memory(folder)

    def one(id_):
        gray = native_gray(ctx["video"], by_id[id_]["t"], manifest["media"])
        return id_, gray, read_screen(gray) if gray is not None else None

    with ThreadPoolExecutor(at_once) as pool:
        while progress["next"] < len(todo):
            for id_, gray, screen in pool.map(one, todo[progress["next"]:progress["next"] + at_once]):
                if screen is None:
                    continue
                hidden = 0
                for b in screen["blocks"]:
                    hide = redact.Lines()       # before anything is stored
                    for x in b.get("lines", []):
                        x["text"] = hide(x["text"])
                    b["text"] = "\n".join("[unreadable]" if x["text"] is None else x["text"] for x in b["lines"]) if "lines" in b \
                        else "\n".join(map(hide, b["text"].split("\n")))
                    hidden += hide.count
                    if b["kind"] == "code":
                        memory.settle(gray, b)
                    row = {"id": f"o{len(rows) + 1:05d}", "frame": id_, "t": by_id[id_]["t"], "kind": b["kind"],
                           "text": b["text"], "conf": b["conf"], "box": b["box"]}
                    if b["kind"] == "code":
                        row.update(file=screen["file"], char=round(b["char"], 3), numbered=b["numbered"], edge=round(b["edge"], 1),
                                   lines=[[x["n"], x["x"], x["text"], x["conf"], x["y"], x.get("same"), x.get("end")] for x in b["lines"]])
                    rows.append(row)
                if hidden:
                    by_id[id_]["secrets"] = hidden
                by_id[id_].update(kind=screen["kind"], file_shown=screen["file"], text_hash=text_hash(screen))
            progress["next"] += at_once
            progress["rows"] = len(rows)
            memory.save()
            store.write_rows(folder / "ocr.jsonl", rows)
            store.write_rows(folder / "frames.jsonl", frames)
            if progress["next"] < len(todo):
                yield None
    memory.file.unlink(missing_ok=True)
    kinds = [f["kind"] for f in frames if "kind" in f]
    manifest["text"] = {"status": "read", "reason": None, "read": len(kinds), "of": sum(not f.get("repeat") for f in frames),
                        "secrets_at": [f["t"] for f in frames if f.get("secrets")],
                        "screens": {k: kinds.count(k) for k in sorted(set(kinds))}}
    yield "done"


def text_hash(screen):
    return hashlib.sha256("\n".join(b["text"] for b in screen["blocks"]).encode()).hexdigest()[:8]
