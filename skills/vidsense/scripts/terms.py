"""Use words seen on screen to correct technical terms in the speech text (FR-11). The original text is never changed."""
import re
from difflib import SequenceMatcher

NEAR = 60       # seconds between seeing and saying
NAMED = re.compile(r"(?:\bimport\s+|\bfrom\s+['\"]?|require\(\s*['\"]|\bnpx\s+)([@\w][\w./@-]{2,})")
INSTALL = re.compile(r"\b(?:install|add|npm i)\s+(.+)")
WORD = re.compile(r"[^\W\d_]*[A-Za-z][\w]*(?:[.+#-]\w+)*")


def bare(word):
    return re.sub(r"[^a-z0-9]", "", word.lower())


def special(word):
    """Names that normal text does not contain: useState, FastAPI, Next.js, my_var, node-fetch."""
    return bool(re.search(r"[a-z][A-Z]|[A-Z]{2,}[a-z]|\w[._-]\w|[A-Za-z]\d", word)) and len(bare(word)) >= 5


def on_screen(ocr):
    """{term: [times]} for package names and special words that were read with confidence."""
    found = {}
    for row in ocr:
        if row["conf"] < 0.6:
            continue
        names = set(NAMED.findall(row["text"])) | {w for w in WORD.findall(row["text"]) if special(w)}
        for packages in INSTALL.findall(row["text"]):       # every package on the line, without options
            names |= {w for w in packages.split() if re.fullmatch(r"@?[a-z][\w./@-]{2,}", w)}
        for n in names:
            found.setdefault(n.strip("./-"), []).append(row["t"])
    return found


def mark(speech, ocr):
    """Add "fixes" to segments: [{"heard", "screen", "seen"}]."""
    known = on_screen(ocr)
    everyday = {}       # a word the speaker uses often is probably what was said
    for s in speech:
        for w in WORD.findall(s["text"]):
            everyday[w.lower()] = everyday.get(w.lower(), 0) + 1
    for s in speech:
        s.pop("fixes", None)
        words, fixes, used = list(WORD.finditer(s["text"])), [], set()
        for term, times in known.items():
            seen = min(times, key=lambda t: abs(t - s["start"]))
            if s["start"] - NEAR <= seen <= s["end"] + NEAR:
                hit = match(term, words, s["text"], everyday)
                if hit and not used & set(hit[1]):
                    used |= set(hit[1])
                    fixes.append({"heard": hit[0], "screen": term, "seen": seen})
        if fixes:
            s["fixes"] = sorted(fixes, key=lambda f: s["text"].find(f["heard"]))


def match(term, words, text, everyday):
    """(what was heard, word positions) or None."""
    want = bare(term)
    for size in (1, 2, 3):
        for i in range(len(words) - size + 1):
            heard = text[words[i].start():words[i + size - 1].end()]
            got = bare(heard)
            if got == want:
                return (heard, range(i, i + size)) if heard != term and (size > 1 or heard.lower() != term.lower()) else None
    if len(want) < 5:
        return None
    for i, w in enumerate(words):
        got = bare(w[0])
        if (got[:1] == want[:1] and abs(len(got) - len(want)) <= 2 and everyday[w[0].lower()] <= 2
                and SequenceMatcher(None, got, want).ratio() >= 0.83):
            return w[0], range(i, i + 1)
    return None
