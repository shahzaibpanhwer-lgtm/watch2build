"""Follow code files through the video, and check Claude's reading of them.

Tesseract's text is only a draft. Claude reads the crops on its own, and `check` compares the two. A line that was
never on screen cannot be saved, and the label comes from the comparison, not from anyone's opinion."""
import copy
import re
import shutil
import statistics
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

import index_store as store
import redact

LABELS = ("verified", "partial", "unreadable")
QUIET = 10          # seconds without an edit before the next edit starts a new version
GAP = "[not visible in video]"
AFTER_LINE = re.compile(r"\n[^\n]*" + re.escape(GAP) + r"\s*after\b[^\n]*\s*$", re.I)      # added by save-code at the end of a file
GAP_LINE = re.compile(re.escape(GAP) + r"(?:\s*lines?\s*(\d+)(?:\s*-\s*(\d+))?)?", re.I)
SLASH = "js jsx ts tsx mjs cjs java kt go rs c h cpp hpp cs swift php scss dart gradle json".split()
ALIKE = str.maketrans({"l": "1", "I": "1", "|": "1", "i": "1", "O": "0", "o": "0", "Q": "0", "`": "'", "\"": "'", "°": "'",
                       "’": "'", "‘": "'", ";": ":", ",": ".", "{": "(", "[": "(", "}": ")", "]": ")", "S": "5", "s": "5"})


def key(text):
    return re.sub(r"\s+", "", text or "")


def alike(a, b):
    """Equal, apart from characters that are easily confused."""
    a, b = key(a), key(b)
    return a == b or a.rstrip("|").translate(ALIKE) == b.rstrip("|").translate(ALIKE)


def edited(old, new):
    """True for a real change. Unreadable lines and brackets alone are too often misread to prove one."""
    a, b = old["text"], new["text"]
    if a is None or b is None or alike(a, b):
        return False
    if old.get("wide") and new.get("wide") and abs(old["wide"] - new["wide"]) < 0.5 and len(key(a)) != len(key(b)) and \
            min(old["conf"] or 0, new["conf"] or 0) < 0.7 and SequenceMatcher(None, key(a), key(b), autojunk=False).ratio() > 0.9:
        return False        # one more letter without a longer line: misread, not typed
    return not (a and b and not re.search(r"\w", a + b))


# --- positions ---

def left_edge(rows):
    """Where column 0 is, for rows whose code starts at the same place on screen."""
    char = statistics.median(r["char"] for r in rows)
    xs = sorted(x for r in rows for _, x, text, *_ in r["lines"] if text and x is not None)
    for x in xs:
        if sum(abs(x - other) < 0.35 * char for other in xs) >= min(2, len(xs)):
            tries = [x + d * 0.05 * char for d in range(-10, 11)]
            return min(tries, key=lambda o: sum(min(abs((v - o) / char - round((v - o) / char)), 0.4) for v in xs))
    return xs[0] if xs else 0


def views(ocr):
    """Every sight of code, in time order: {"frame", "t", "file", "numbered", "box", "lines": {number: line}}."""
    rows = [r for r in ocr if r["kind"] == "code" and sum(bool(x[2]) for x in r["lines"]) >= 3]
    groups, best = {}, {}
    for r in rows:      # the best reading of each line picture counts for every sight of it
        for _, _, text, conf, _, same, _ in r["lines"]:
            if same and conf > best.get(same, ("", -1))[1]:
                best[same] = text, conf
    for r in rows:
        groups.setdefault((r["numbered"], round(r["edge"] / 6), round(r["char"], 1)), []).append(r)
    out, main = [], {}
    for r in rows:      # the file name belongs to the largest code area on screen
        if len(r["lines"]) > len(main.get(r["frame"], {"lines": []})["lines"]):
            main[r["frame"]] = r
    for r in rows:
        zero = left_edge(groups[r["numbered"], round(r["edge"] / 6), round(r["char"], 1)])
        lines = {}
        for i, (n, x, text, conf, y, same, end) in enumerate(r["lines"], 1):
            text, conf = best.get(same, (text, conf))
            column = max(0, round((x - zero) / r["char"])) if x is not None and text else 0
            lines[n if r["numbered"] else i] = {"text": text, "col": column, "conf": conf, "frame": r["frame"], "t": r["t"], "y": y,
                                                     "seen_as": n if r["numbered"] else i, "x": x, "end": end,
                                                     "wide": round((end - x) / r["char"], 2) if end and x is not None else None}
        out.append({"frame": r["frame"], "t": r["t"], "file": r["file"] if main[r["frame"]] is r else None,
                    "numbered": r["numbered"], "box": r["box"], "edge": r["edge"], "char": r["char"], "lines": lines})
    return out


# --- joining views ---

def anchors(old, new):
    """Runs of equal lines between two {number: line} maps, as (old number, new number, length). Short or blank runs
    prove nothing, so a run needs two real lines, or one long line that occurs once."""
    a, b = sorted(old), sorted(new)
    ka, kb = [key(old[n]["text"]) for n in a], [key(new[n]["text"]) for n in b]
    found = []
    for i, j, size in SequenceMatcher(None, ka, kb, autojunk=False).get_matching_blocks():
        real = [k for k in ka[i:i + size] if len(k) >= 4]
        if len(real) >= 2 or len(real) == 1 and len(real[0]) >= 12 and ka.count(real[0]) == kb.count(real[0]) == 1:
            found.append((a[i], b[j], size))
    return found


def fresh(name, view):
    return {"name": name, "numbered": view["numbered"], "first_seen": view["t"], "last_seen": view["t"], "parts": [dict(view["lines"])],
            "versions": [], "edited": None, "edits": [], "since": view["t"], "notes": [], "views": []}


def update(file, part, view):
    """Bring one view into the current state of a file. Returns True when lines were edited."""
    old, new = file["parts"][part], view["lines"]
    first, last = min(new), max(new)
    both = [n for n in new if n in old]
    edits = [n for n in both if edited(old[n], new[n])]
    if not edits:
        for n in new:
            if n not in old or old[n]["text"] is None or new[n]["text"] is not None and (new[n]["conf"] or 0) > (old[n]["conf"] or 0):
                old[n] = new[n]
        return False
    if file["edited"] is None or view["t"] - file["edited"] > QUIET:
        snapshot(file, view["t"])
    file["edited"] = view["t"]
    file["edits"].append(view["t"])
    runs = anchors(old, new)
    top = runs[0][1] - runs[0][0] if runs else None
    end = runs[-1][1] - runs[-1][0] if runs else None
    kept = {n: x for n, x in old.items() if n < first} if runs else {}
    if kept and top:
        file["notes"].append(f"Something above line {first} was changed out of sight before {round(view['t'], 1)} s.")
        if top > 0:
            kept = {n: x for n, x in kept.items() if n < first - top}
    below = {n: x for n, x in old.items() if n + (end or 0) > last}
    if below and end is None:
        file["notes"].append(f"Lines after {last} were not seen again after the edit at {round(view['t'], 1)} s.")
    elif below:
        # Only trust the shift when the last visible lines are still the old ones.
        tail = runs[-1][1] + runs[-1][2] - 1
        if any(new[n]["text"] for n in new if n > tail):
            file["notes"].append(f"Lines after {last} were not seen again after the edit at {round(view['t'], 1)} s.")
        else:
            kept.update({n + end: x for n, x in below.items()})
    file["parts"][part] = {**kept, **new}
    return True


def snapshot(file, until):
    file["versions"].append({"from": file["since"], "to": until, "parts": copy.deepcopy(file["parts"]), "notes": list(file["notes"])})
    file["since"] = until


def place(files, view):
    """Find the file and part a view belongs to. Unnumbered lines get the numbers of the part they overlap with."""
    def fits(f):
        best = (0, None, None)
        for i, part in enumerate(f["parts"]):
            runs = anchors(part, view["lines"])
            size = sum(r[2] for r in runs)
            if size > best[0]:
                best = (size, i, runs)
        return best
    same = [f for f in files if f["numbered"] == view["numbered"]]
    named = next((f for f in same if view["file"] and f["name"] == view["file"]), None)
    size, part, runs = fits(named) if named else (0, None, None)
    if not size:        # unknown or misread name: go by the content
        scored = sorted(((*fits(f)[:1], i) for i, f in enumerate(same) if f is not named), reverse=True)
        if scored and scored[0][0] >= 3 and (not view["file"] or not named and
                                             SequenceMatcher(None, same[scored[0][1]]["name"], view["file"]).ratio() > 0.75
                                             or same[scored[0][1]]["unnamed"]):
            named = same[scored[0][1]]
            size, part, runs = fits(named)
            if named["unnamed"] and view["file"]:
                named["name"], named["unnamed"] = view["file"], False
    if not named:
        if not view["file"] and view["numbered"] and same and view["t"] - same[-1]["last_seen"] <= 5:
            recent = max(same, key=lambda f: f["last_seen"])    # scrolled on, with the name hidden or misread
            if recent["parts"] and not set(view["lines"]) & set(recent["parts"][0]):
                return recent, 0
        count = sum(f["unnamed"] for f in files) + 1
        f = fresh(view["file"] or f"unnamed-{count}", view)
        f["unnamed"] = not view["file"]
        files.append(f)
        return f, 0
    if view["numbered"]:
        return named, 0
    if not size:
        named["parts"].append(dict(view["lines"]))      # no overlap, so the distance to the other parts is unknown
        return named, len(named["parts"]) - 1
    shift = runs[0][0] - runs[0][1]
    view["lines"] = {n + shift: x for n, x in view["lines"].items()}
    return named, part


def follow(ocr):
    """All files with their versions, from the ocr rows."""
    files = []
    for view in views(ocr):
        file, part = place(files, view)
        update(file, part, view)
        file["last_seen"] = view["t"]
        file["views"].append({"frame": view["frame"], "t": view["t"], "box": view["box"], "edge": view["edge"],
                              "char": view["char"], "part": part, "first": min(view["lines"]), "last": max(view["lines"])})
    for f in files:
        snapshot(f, f["last_seen"])
    return [f for f in files if sum(bool(x["text"]) for p in f["parts"] for x in p.values()) >= 3]


# --- layout of one version: runs of lines and gaps ---

def outline(version, numbered):
    """[("lines", {number: line}) or ("gap", first, last)], in order. The size of a gap is None when unknown."""
    out = []
    for i, part in enumerate(version["parts"]):
        if i and not numbered:
            out.append(("gap", None, None))
        ns = sorted(part)
        while ns and part[ns[-1]]["text"] == "":
            ns.pop()
        if numbered and ns and ns[0] > 1:
            out.append(("gap", 1, ns[0] - 1))
        run = {}
        for n in ns:
            if run and n > max(run) + 1:
                out += [("lines", run), ("gap", max(run) + 1, n - 1)]
                run = {}
            run[n] = part[n]
        if run:
            out.append(("lines", run))
    return out


def label(version, numbered):
    """What can be said before Claude has read the crops."""
    lines = [x for kind, *rest in outline(version, numbered) if kind == "lines" for x in rest[0].values()]
    real = [x for x in lines if x["text"] != ""]
    bad = sum(x["text"] is None or (x["conf"] or 0) < 0.4 for x in real)
    return "unreadable" if not real or bad > 0.5 * len(real) else "unchecked"


def gaps_of(version, numbered):
    return [[g[1], g[2]] for g in outline(version, numbered) if g[0] == "gap"]


def changes(before, after):
    """How many lines were added and removed between two versions, as far as both show them."""
    found = compare(before, after, True)
    return {side: sum(len(c[side]) for c in found) for side in ("removed", "added")}


def compare(before, after, numbered):
    """The places that differ between two versions, as they were read. Lines that only one version has because the other
    never showed that part of the file are no edit: they are given as not_shown_before or not_shown_after."""
    a, b = ([(i, n, x) for i, p in enumerate(v["parts"]) for n, x in sorted(p.items()) if x["text"]] for v in (before, after))
    ka, kb = ([(x["col"], key(x["text"]).translate(ALIKE)) for *_, x in rows] for rows in (a, b))
    out = []

    def hole(version, rows, i):
        """Is there an unseen stretch just before row i?"""
        (p, low), (q, high) = rows[i - 1][:2] if i else (0, 0), rows[i][:2] if i < len(rows) else (None, None)
        if q is None:
            return True
        return p != q or any(n not in version["parts"][p] or version["parts"][p][n]["text"] is None for n in range(low + 1, high))

    def rows(items):
        return [{"line": n if numbered else None, "text": " " * x["col"] + x["text"]} for _, n, x in items]
    for op, i1, i2, j1, j2 in SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        entry = {"removed": rows(a[i1:i2]), "added": rows(b[j1:j2])}
        if op == "insert" and hole(before, a, i1):
            entry = {"removed": [], "added": [], "not_shown_before": [b[j1][1], b[j2 - 1][1]] if numbered else True}
        elif op == "delete" and hole(after, b, j1):
            entry = {"removed": [], "added": [], "not_shown_after": [a[i1][1], a[i2 - 1][1]] if numbered else True}
        out.append(entry)
    return out


def build(ctx, progress):
    """Stage: write code/files.json."""
    manifest, folder = ctx["manifest"], ctx["dir"] / "code"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    files = follow(store.read_rows(ctx["dir"] / "ocr.jsonl"))
    summary = []
    for i, f in enumerate(files, 1):
        for key_ in ("parts", "edited", "since", "notes"):
            f.pop(key_)
        f["folder"] = f"{i:02d}-" + re.sub(r"[^\w.-]", "_", f["name"])[:60]
        for j, v in enumerate(f["versions"], 1):
            v.update(version=j, label=label(v, f["numbered"]), changes=changes(f["versions"][j - 2], v) if j > 1 else None)
        last = f["versions"][-1]
        summary.append({"name": f["name"], "first_seen": f["first_seen"], "last_seen": f["last_seen"], "versions": len(f["versions"]),
                        "lines": sum(len(g[1]) for g in outline(last, f["numbered"]) if g[0] == "lines"),
                        "not_visible": gaps_of(last, f["numbered"]), "label": last["label"]})
    store.write_json(folder / "files.json", files)
    manifest["code"] = summary
    yield "done"


def load(folder):
    files = store.read_json(folder / "code" / "files.json")
    for f in files:         # JSON keeps the line numbers as text
        for v in f["versions"]:
            v["parts"] = [{int(n): x for n, x in p.items()} for p in v["parts"]]
    return files


# --- crops for Claude ---

def cover(file, version):
    """The fewest views that show every line of a version, as (view, first line, last line)."""
    def calm(t):        # moments with the same number of edits before them show the same code
        return sum(e <= t for e in file["edits"])
    last = version["to"] if version is file["versions"][-1] else version["to"] - 0.01
    now = calm(last)
    todo = {(p, n): x for p, part in enumerate(version["parts"]) for n, x in part.items()}
    for p, part in enumerate(version["parts"]):     # blank lines count too, except after the end
        for n in sorted(part, reverse=True):
            if part[n]["text"] != "":
                break
            del todo[p, n]

    def shown(v):
        out = set()
        for (p, n), x in todo.items():
            if p == v["part"] and (calm(v["t"]) == now and v["first"] <= n <= v["last"]
                                   or calm(v["t"]) == calm(x["t"]) and v["first"] <= x["seen_as"] <= v["last"]):
                out.add((p, n))
        return out
    out, options = [], [v for v in file["views"] if v["t"] <= last]
    while todo and options:
        v = max(options, key=lambda v: (len(shown(v)), v["t"]))
        hit = shown(v)
        if not hit:
            break
        out.append((v, min(n for _, n in hit), max(n for _, n in hit)))
        for k in hit:
            del todo[k]
    return sorted(out, key=lambda o: (o[0]["part"], o[1]))


def crop_box(view, media, rows=None):
    """The code area with its line numbers, or only a few rows of it."""
    x, y, w, h = view["box"]
    left = max(0, int(min(x, view["edge"] - 5 * view["char"])) - 4)
    top, bottom = (y, y + h) if rows is None else rows
    top, bottom = max(0, int(top) - 2), min(media["height"], int(bottom) + 3)
    return [left, top, min(media["width"], x + w) - left, bottom - top]


# --- comparing two readings ---

def parse(text):
    """Claude's text as runs of lines and gaps, like `outline`."""
    out = []
    for line in text.replace("\r\n", "\n").rstrip("\n").split("\n"):
        gap = GAP_LINE.search(line)
        if gap:
            a = int(gap[1]) if gap[1] else None
            out.append(("gap", a, int(gap[2]) if gap[2] else a))
        elif out and out[-1][0] == "lines":
            out[-1][1].append(line.rstrip())
        else:
            out.append(("lines", [line.rstrip()]))
    return out


def comment(name):
    return "//" if name.rsplit(".", 1)[-1].lower() in SLASH else "#"


def gap_text(name, a, b):
    where = "" if a is None else f" line {a}" if a == b else f" lines {a}-{b}"
    return f"{comment(name)} {GAP}{where}"


def describe(version, numbered, name):
    """The shape Claude's text must have, as short sentences."""
    return [f"lines {min(x[1])}-{max(x[1])}" if x[0] == "lines" else gap_text(name, x[1], x[2]) for x in outline(version, numbered)]


class Refused(Exception):
    """The text claims something the video does not show."""


def check(version, numbered, name, text, confirmed=()):
    """Compare Claude's reading with the draft. Returns the lines where they differ and were not confirmed."""
    want, got = outline(version, numbered), parse(text)
    if [x[0] for x in want] != [x[0] for x in got]:
        raise Refused("The parts do not match what the video shows. Expected in this order: "
                      + "; ".join(describe(version, numbered, name))
                      + ". Lines that were never on screen must stay marked, not filled in.")
    units, rows = {}, []
    for w, g in zip(want, got):
        if w[0] == "gap":
            if g[1] is not None and list(w[1:]) != list(g[1:]):
                raise Refused(f"Lines {w[1]}-{w[2]} were never on screen, but the text marks {g[1]}-{g[2]}.")
            continue
        ns, lines = sorted(w[1]), g[1]
        if len(ns) != len(lines):
            a, b = [key(w[1][n]["text"]) for n in ns], [key(x) for x in lines]
            ops = [o for o in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] in ("insert", "delete")]
            near = ns[min(ops[0][1], len(ns) - 1)] if ops else ns[-1]
            raise Refused(f"Lines {ns[0]}-{ns[-1]} are {len(ns)} lines on screen, blank ones included, but the text has {len(lines)}. "
                          f"The first difference is near line {near}.")
        rows += [(n, w[1][n], line) for n, line in zip(ns, lines)]
    tabs = [(len(line) - len(line.lstrip("\t")), d["col"]) for _, d, line in rows if line.startswith("\t") and d["text"]]
    width = min((2, 4, 8, 3), key=lambda k: sum(t * k != c for t, c in tabs)) if tabs else 4
    differ, measure = [], ruler(rows)
    for n, draft, line in rows:
        lead = line[:len(line) - len(line.lstrip())].replace("\t", " " * width)
        if n in confirmed:
            continue
        wrong_length = measure and measure(draft, line)
        if redact.MASK in line and draft["text"] and redact.MASK in draft["text"]:
            continue        # hidden in both readings; its length would only tell about the secret
        if draft["text"] is None or key(draft["text"]) != key(line) or line.strip() and len(lead) != draft["col"] or wrong_length:
            shown = None if draft["text"] is None else " " * draft["col"] + draft["text"] if draft["text"] else ""
            differ.append({"line": n, "yours": line, "tesseract": shown, "draft": draft, "indent": len(lead) == draft["col"]})
            if wrong_length:
                differ[-1]["length"] = f"The picture is about {wrong_length} characters wide without indentation; " \
                                       f"your line has {len(line.strip())}."
    return differ


def ruler(rows):
    """A test for line length, set by the lines on which both readings agree. It tells `!==` from `!=` in fonts that
    join them. Returns None when there are too few lines to go by."""
    sure = [(d["wide"], len(line.strip())) for _, d, line in rows
            if d.get("wide") and line.isascii() and len(line.strip()) >= 12 and key(d["text"]) == key(line)]
    if len(sure) < 5:
        return None
    scale = statistics.median(n / w for w, n in sure)
    shift = statistics.median(n - w * scale for w, n in sure)

    def length(draft, line):
        """The measured length when it does not match the line, else None."""
        line = line.strip()
        if not line or not draft.get("wide") or not line.isascii():
            return None
        real = draft["wide"] * scale + shift
        return round(real) if abs(real - len(line)) > 0.7 else None
    return length


def settle(differ, read):
    """Drop differences where another reading of the same line agrees with Claude's. `read(draft)` gives more readings."""
    return [d for d in differ if "length" in d or not d["indent"] or d["draft"]["x"] is None or not d["draft"]["end"]
            or key(d["yours"]) not in read(d["draft"])]


def older(file, version):
    """Lines that were last on screen before the last edit, so a later change to them could be missed."""
    edits = [e for e in file["edits"] if e <= version["to"] and (e < version["to"] or version is file["versions"][-1])]
    if not edits:
        return []
    out, low = [], {v["part"]: [] for v in file["views"]}
    for v in file["views"]:
        if edits[-1] <= v["t"] <= version["to"]:
            low[v["part"]].append((v["first"], v["last"]))
    for kind, *rest in outline(version, file["numbered"]):
        if kind == "lines":
            part = next(i for i, p in enumerate(version["parts"]) if any(x is y for x in rest[0].values() for y in p.values()))
            for n in sorted(rest[0]):
                if not any(a <= n <= b for a, b in low[part]):
                    if out and out[-1][1] == n - 1:
                        out[-1][1] = n
                    else:
                        out.append([n, n])
    return out


def may_continue(file, version):
    """The last line, when nothing shows that the file ends there: no view has free space for a line below it."""
    part = version["parts"][-1]
    last = max((n for n, x in part.items() if x["text"] != ""), default=None)
    if last is None:
        return None
    same = [v for v in file["views"] if v["part"] == len(version["parts"]) - 1 and v["t"] <= version["to"]]
    floor = max(v["box"][1] + v["box"][3] for v in same)
    for v in same:
        shown = part[last]["seen_as"] if v["t"] <= part[last]["t"] or v["frame"] == part[last]["frame"] else last
        if v["last"] == shown and v["box"][1] + v["box"][3] < floor - 1.5 * (v["box"][3] / (v["last"] - v["first"] + 1)):
            return None
    return last


def cut_off(text, complete=True):
    """True when the code clearly goes on after its last line: something was opened there and never filled or closed.
    Brackets can only be counted when no line is missing in between."""
    if text.rstrip().rsplit("\n", 1)[-1].lstrip().startswith(("#", "//", "*", "/*")):
        return False
    bare = re.sub(r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*')|(?://|#).*", lambda m: "''" if m[1] else "", text).rstrip()
    return bare[-1:] in tuple("{([,:=\\") or complete and any(bare.count(a) > bare.count(b) for a, b in ("{}", "()", "[]"))


def after_mark(name, last):
    return f"{comment(name)} {GAP} after " + (f"line {last}" if type(last) is int else "this line")


def syntax(name, text):
    """Parse the code without running it. {"checked", "ok", "error"}"""
    kind = name.rsplit(".", 1)[-1].lower()
    runs = []
    if kind == "py":
        runs = [([sys.executable, "-I", "-c", "import ast,sys; ast.parse(sys.stdin.buffer.read())"], text)]
    elif kind == "json":
        runs = [([sys.executable, "-I", "-c", "import json,sys; json.loads(sys.stdin.buffer.read())"], text)]
    elif kind in ("js", "mjs", "cjs") and shutil.which("node"):
        runs = [([shutil.which("node"), "--check", f"--input-type={t}", "-"], text) for t in ("commonjs", "module")]
    if not runs:
        return {"checked": False, "ok": None, "error": None}
    error = None
    for command, data in runs:
        try:
            p = subprocess.run(command, input=data.encode(), capture_output=True, timeout=20)
        except subprocess.TimeoutExpired:
            return {"checked": False, "ok": None, "error": None}
        if p.returncode == 0:
            return {"checked": True, "ok": True, "error": None}
        lines = [x for x in p.stderr.decode("utf-8", "replace").splitlines() if "Error" in x]
        error = (lines[-1] if lines else "It could not be parsed.")[:300]
    return {"checked": True, "ok": False, "error": error}


def save(folder, file, version, text):
    """Write the accepted code. Returns its path."""
    out = folder / "code" / file["folder"] / f"v{version['version']:02d}"
    out.mkdir(parents=True, exist_ok=True)
    path = out / (re.sub(r"[^\w.-]", "_", Path(file["name"]).name).lstrip(".") or "code")
    path.write_text(text.replace("\r\n", "\n").rstrip("\n") + "\n", encoding="utf-8")
    return path
