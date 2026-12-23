"""Search one saved index: speech, screen text, code and chapters. Returns small pieces with their time."""
import math
import re
import unicodedata
from difflib import SequenceMatcher

import codefiles
import index_store as store
from report import began, stamp

LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ہ", "ه": "ہ", "أ": "ا", "إ": "ا", "آ": "ا"})


def simple(text):
    text = unicodedata.normalize("NFKD", text).translate(LETTERS).lower()
    return "".join(c for c in text if unicodedata.category(c) != "Mn" or "\u0900" <= c <= "\u097f")


def split(text):
    """Words, and for names such as server.js or dbPassword also their parts."""
    text += " " + " ".join(re.sub(r"(?<=[a-z\d])(?=[A-Z])", " ", w) for w in re.findall(r"\w*[a-z\d][A-Z]\w*", text))
    words = re.findall(r"[^\W_][\w.+#/-]*[^\W_]|[^\W_]", simple(text))
    return [*words, *(p for w in words for p in re.split(r"[_.+#/-]+", w) if p and p != w)]


def pieces(folder):
    """Everything that can be found: {"t", "end", "source", "text", ...}."""
    out = [{"t": s["start"], "end": s["end"], "source": "speech", "text": s["text"], "more": " ".join(f["screen"] for f in s.get("fixes", [])),
            **({"uncertain": s["flags"]} if s["flags"] else {})} for s in store.read_rows(folder / "speech.jsonl")]
    seen, order, last = {}, {}, {}
    start = {f["id"]: began(f) for f in store.read_rows(folder / "frames.jsonl")}
    for b in store.read_rows(folder / "ocr.jsonl"):
        order.setdefault(b["frame"], len(order))
        if b["kind"] == "code" or b["conf"] < 0.4:
            continue
        for line in b["text"].split("\n"):
            plain = re.sub(r"\W+", "", simple(line))
            if len(plain) < 2:
                continue
            gone, last[plain] = order[b["frame"]] - last.get(plain, -9) > 1, order[b["frame"]]
            if not gone:                # still on screen
                seen[plain]["end"] = b["t"]
                continue
            seen[plain] = {"t": start.get(b["frame"], b["t"]), "end": b["t"], "source": "screen", "text": line.strip(), "frame": b["frame"]}
            out.append(seen[plain])
    if (folder / "code" / "files.json").exists():
        done = set()
        for f in codefiles.load(folder):
            for v in f["versions"]:
                for part in v["parts"]:
                    for n, x in sorted(part.items()):
                        if x["text"] and (f["folder"], x["text"]) not in done:
                            done.add((f["folder"], x["text"]))
                            t = start.get(x["frame"], x["t"])
                            out.append({"t": t, "end": t, "source": "code", "text": x["text"], "frame": x["frame"],
                                        "file": f["name"], "version": v["version"], **({"line": n} if f["numbered"] else {})})
    for c in store.read_json(folder / "chapters.json"):
        if c["terms"]:
            out.append({"t": c["start"], "end": c["end"], "source": "chapter", "text": ", ".join(c["terms"])})
    return out


def show(p):
    out = {"time": stamp(p["t"]), **{k: v for k, v in p.items() if k not in ("t", "end", "more")}}
    if p["end"] - p["t"] >= 3 and p["source"] in ("screen", "chapter"):
        out["until"] = stamp(p["end"])
    if len(out["text"]) > 300:
        out["text"] = out["text"][:300] + " ..."
    return out


def near(word, words):
    """How well one asked word fits a piece, 0 to 1."""
    if word in words:
        return 1.0
    best = 0.0
    for w in words:
        if len(word) >= 3 and (w.startswith(word) or w.endswith(word) or len(w) >= 4 and word.startswith(w)):
            best = max(best, 0.7 * min(len(w), len(word)) / max(len(w), len(word)) + 0.2)
        elif len(word) >= 5 and abs(len(w) - len(word)) <= 2 and w[0] == word[0]:
            ratio = SequenceMatcher(None, w, word).ratio()
            best = max(best, 0.7 * ratio if ratio >= 0.8 else 0)
    return best


def find(folder, query, start=None, end=None, most=8):
    """Best matches for a question, or everything in a time range when there is no question."""
    rows = [p for p in pieces(folder) if (start is None or p["end"] >= start) and (end is None or p["t"] <= end)]
    if not query:
        rows.sort(key=lambda p: (max(p["t"], start or 0), p["source"] == "screen", p["t"]))
        rows = [p for p in rows if p["source"] != "chapter"]
        return [show(p) for p in rows[:most]], len(rows)
    asked = list(dict.fromkeys(split(query)))
    words = [set(split(p["text"] + " " + p.get("more", ""))) for p in rows]
    count = {q: sum(q in w for w in words) for q in asked}
    weight = {q: math.log(1 + (len(rows) + 1) / (count[q] + 0.5)) * (0.3 if len(q) <= 2 else 1) for q in asked}
    whole, scored = re.sub(r"\W+", "", simple(query)), []
    for p, have in zip(rows, words):
        value = sum(weight[q] * near(q, have) for q in asked) / math.sqrt(1 + 0.02 * len(have))
        if len(whole) >= 4 and whole in re.sub(r"\W+", "", simple(p["text"])):
            value *= 1.5
        if value > 0.35 * max(weight.values()):
            value *= {"code": 0.75, "chapter": 0.5}.get(p["source"], 1) * (0.8 if p.get("uncertain") else 1)
            scored.append((-value, p["t"], len(scored), p))
    scored.sort()
    first = {}
    for row in scored:          # the same line shown again later is one result
        p = row[3]
        same = first.setdefault((p["source"], p.get("file"), simple(p["text"])) if p["source"] == "screen" else row[2], p)
        if same is not p and len(same.setdefault("again", [])) < 5:
            same["again"].append(stamp(p["t"]))
    scored = [row for row in scored if any(row[3] is p for p in first.values())]
    return [show(p) for *_, p in scored[:most]], len(scored)
