"""Read caption files and choose caption tracks that are in the spoken language."""
import html
import re

TIME = re.compile(r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{3})")


def decode(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def seconds(text):
    total = 0.0
    for part in text.replace(",", ".").split(":"):
        total = total * 60 + float(part)
    return round(total, 3)


def parse(text, rolling=False):
    """Cues from SRT or WebVTT text. `rolling` removes the repeats in auto-generated captions."""
    rows, shown = [], []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip("\n").split("\n")
        at = next((i for i, line in enumerate(lines) if TIME.search(line)), None)
        if at is None:
            continue
        start, end = (seconds(t) for t in TIME.search(lines[at]).groups())
        body = [html.unescape(re.sub(r"<[^>]+>", "", line)).strip() for line in lines[at + 1:]]
        body = [line for line in body if line]
        if rolling:
            body, shown = [line for line in body if line not in shown], body
        if body and end >= start:
            rows.append({"start": start, "end": end, "text": " ".join(body)})
    return rows


def base(code):
    return (code or "").lower().split("-")[0]


def choose_tracks(raw):
    """Pick caption tracks from yt-dlp's video info. A track in another language is never picked:
    it would be a translation or belong to a dub. Returns {"tracks": [...], "note": sentence or None}."""
    human = [k for k in raw.get("subtitles") or {} if k != "live_chat"]
    auto = raw.get("automatic_captions") or {}
    originals = [k for k in auto if k.endswith("-orig")]
    audio = base(raw.get("language"))   # the language of the audio track that was downloaded
    if len(originals) > 1:              # automatic dubs: every dub has its own "-orig" captions
        originals = [k for k in originals if base(k) == audio]
        if not audio:
            return {"tracks": [], "note": "This video has dubs in several languages and the site does not say which one "
                                          "was downloaded, so its captions were not used."}
    original = originals[0] if originals else None
    spoken = base(original) or audio
    if not spoken:
        note = f"Captions exist in {', '.join(human[:5])}, but the spoken language is unknown, so they were not used."
        return {"tracks": [], "note": note if human else None}
    tracks = [{"key": k, "kind": "human", "lang": base(k)}
              for k in sorted(human, key=lambda k: (k.lower() != spoken, k)) if base(k) == spoken][:1]
    if not original:
        original = next((k for k, v in auto.items() if base(k) == spoken
                         and not any("tlang=" in f.get("url", "") for f in v)), None)
    if original:
        tracks.append({"key": original, "kind": "auto", "lang": spoken})
    note = None
    if human and not any(t["kind"] == "human" for t in tracks):
        note = f"Human captions exist only in {', '.join(human[:5])}, not in the spoken language, so they were not used."
    return {"tracks": tracks, "note": note}
