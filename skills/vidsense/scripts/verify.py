"""Check a drafted answer against the saved evidence: times, sources, quotes, code and secrets."""
import re

import codefiles
import index_store as store
import redact
from search import simple

TIME = re.compile(r"\[(?:(\d+):)?(\d{1,2}):(\d{2})(?:\s*[-–—]\s*(?:(\d+):)?(\d{1,2}):(\d{2}))?\]")
POINT = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S")
NEAR = 3        # seconds


def plain(text):
    return re.sub(r"[\W_]+", "", simple(text))


def seconds(h, m, s):
    return int(h or 0) * 3600 + int(m) * 60 + int(s)


def check(folder, manifest, text):
    """{"problems": must be fixed, "look_at": judge yourself}."""
    problems, look = [], []
    speech, frames, ocr = (store.read_rows(folder / f"{n}.jsonl") for n in ("speech", "frames", "ocr"))
    length = manifest["media"]["duration_s"] or 0
    times = TIME.findall(text)
    if not times:
        problems.append("There is no timestamp. Every key claim needs one, like [02:15].")
    if redact.mask(text)[1]:
        problems.append("The answer shows something that looks like a password or key. Replace it with [hidden secret].")
    for m in TIME.finditer(text):
        t = seconds(*m.groups()[:3])
        if t > length + 1:
            problems.append(f"{m[0]} is after the end of the video.")
            continue
        last = seconds(*m.groups()[3:]) if m[5] else t
        said = [s for s in speech if s["end"] >= t - NEAR and s["start"] <= last + NEAR]
        read = [b for b in ocr if t - NEAR <= b["t"] <= last + NEAR]
        changed = [f for f in frames if t - NEAR <= f["t"] <= last + NEAR]
        if said and all(s["flags"] for s in said) and not read and not changed:
            problems.append(f"{m[0]} rests only on uncertain speech. Find other support, or say that it is not certain.")
        elif not said and not read and not changed:
            look.append(f"Nothing new was said or shown within {NEAR} seconds of {m[0]}. Check the time.")

    doubtful = [s["text"] for s in speech if s["flags"]]
    for q in re.findall(r"[\"“«]([^\"“”»\n]{8,})[\"”»]", text):
        if any(plain(q) and (plain(q) in plain(d) or plain(d) in plain(q)) for d in doubtful if len(plain(d)) >= 6):
            look.append(f"This quote is uncertain speech: \"{q[:60]}\". Say so next to it.")

    prose, fences = [], re.findall(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", text, re.S | re.M)
    prose = re.sub(r"^[ \t]*```.*?^[ \t]*```", "", text, flags=re.S | re.M)
    prose = "\n".join(x for x in prose.split("\n") if not re.search(r"\bmy view\b", x, re.I))      # not from the video
    points = [x.strip() for x in prose.split("\n") if POINT.match(x)]
    bare = [x[:80] for x in points if not TIME.search(x)]
    if bare:
        look.append({"points without a time": bare[:12]})
    everything = plain(" ".join([s["text"] + " " + " ".join(f["screen"] for f in s.get("fixes", [])) for s in speech] + [b["text"] for b in ocr]
                                + [p.read_text(encoding="utf-8") for p in saved(folder)]))
    names = {f["name"] for f in files_of(folder)} | set(codefiles.LABELS)
    quoted = [q for line in prose.split("\n") for q in re.findall(r"`([^`]+)`", line)]
    unknown = [q for q in dict.fromkeys(quoted) if len(plain(q)) >= 3 and plain(q) not in everything and q not in names
               and redact.MASK not in q and str(folder) not in q]
    if unknown:
        look.append({"quoted, but not found in the speech or screen text": unknown[:12]})

    known = [[plain(x) for x in p.read_text(encoding="utf-8").split("\n")] for p in saved(folder)]
    for block in fences:
        lines = [plain(x) for x in block.split("\n") if len(plain(x)) >= 4 and codefiles.GAP not in x]
        if len(lines) >= 4 and not any(sum(x in k for x in lines) >= 0.95 * len(lines) for k in known) and \
                sum(x in everything for x in lines) < 0.95 * len(lines):
            look.append({"code block that differs from the saved code": block.strip().split("\n")[0][:80]})
    if "verified" in text.lower() and not any(v.get("label") == "verified" for f in files_of(folder) for v in f["versions"]):
        problems.append("The answer says verified, but no code has that label. Use save-code first.")
    return {"problems": list(dict.fromkeys(problems)), "look_at": look, "times_checked": len(times)}


def files_of(folder):
    return codefiles.load(folder) if (folder / "code" / "files.json").exists() else []


def saved(folder):
    return [folder / v["saved"] for f in files_of(folder) for v in f["versions"] if v.get("saved") and (folder / v["saved"]).is_file()]
