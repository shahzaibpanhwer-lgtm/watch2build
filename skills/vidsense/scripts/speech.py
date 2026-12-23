"""Speech stages: find voices, then use captions or transcribe locally. Nothing leaves this machine."""
import hashlib
import importlib.util
import math
import re
import shutil
import subprocess
import time
import urllib.request

import captions
import index_store as store
import redact
from doctor import cpu_count, run_tool
from ingest import as_input

RATE = 16000
CHUNK = 600        # seconds of audio searched for voices per step
MAX_WINDOW = 25    # seconds transcribed per step; Whisper hears at most 30 at once
NONE = "none"
_COMMON = {"tokenizer.json": (2203239, "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
           "vocabulary.txt": (459861, "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913")}
MODELS = {  # pinned revisions, MIT licence
    "small": {"url": "https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/",
              "files": {"config.json": (2370, "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"), **_COMMON,
                        "model.bin": (483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671")}},
    "base": {"url": "https://huggingface.co/Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66/",
             "files": {"config.json": (2309, "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a"), **_COMMON,
                       "model.bin": (145217532, "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9")}},
    # Large v3 turbo: slower and 1.6 GB, but far better at Hindi and Urdu. Only used when the user downloads it.
    "turbo": {"url": "https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/",
              "files": {"config.json": (2263, "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e"),
                        "preprocessor_config.json": (340, "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
                        "tokenizer.json": (2710337, "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd"),
                        "vocabulary.json": (1068114, "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
                        "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da")}},
}


class ModelError(Exception):
    """The model could not be downloaded or is damaged."""


# --- model files ---

def installed():
    return importlib.util.find_spec("faster_whisper") is not None


def model_ready(home, name):
    folder = home / "models" / name
    return all((folder / f).is_file() and (folder / f).stat().st_size == size
               for f, (size, _) in MODELS[name]["files"].items())


def available(home, want="small"):
    """The model to use: the wanted one, else any that is ready, else "none"."""
    if not installed():
        return NONE
    return next((m for m in dict.fromkeys((want, *MODELS)) if model_ready(home, m)), NONE)


def get_model(home, name, deadline):
    """Download the missing files. Returns False when the deadline stops it; call again to continue."""
    folder = home / "models" / name
    folder.mkdir(parents=True, exist_ok=True)
    for file, (size, sha) in MODELS[name]["files"].items():
        target, part = folder / file, folder / (file + ".part")
        if target.is_file() and target.stat().st_size == size:
            continue
        done = part.stat().st_size if part.exists() else 0
        if done < size:
            request = urllib.request.Request(MODELS[name]["url"] + file, headers={"Range": f"bytes={done}-"} if done else {})
            try:
                with urllib.request.urlopen(request, timeout=30) as r, open(part, "ab" if r.status == 206 else "wb") as f:
                    while block := r.read(1 << 18):
                        f.write(block)  # before the time check, so every call gets further
                        if time.monotonic() > deadline:
                            return False
            except OSError as e:
                raise ModelError(f"The speech model could not be downloaded: {str(getattr(e, 'reason', e))[:120]}") from None
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        if h.hexdigest() != sha:
            part.unlink()
            raise ModelError("The downloaded speech model was damaged, so it was deleted. Try again.")
        part.replace(target)
    return True


# --- audio and engine ---

SILENT_DB = -60     # nobody hears anything below this


def read_audio(path, start, length):
    """Mono 16 kHz samples. Silence is added if the audio starts later than the video."""
    import numpy
    p = subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-protocol_whitelist", "file,pipe", "-ss", str(start),
                        "-t", str(length), "-i", as_input(path), "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0",
                        "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"],
                       stdin=subprocess.DEVNULL, capture_output=True)
    return numpy.frombuffer(p.stdout[:len(p.stdout) // 4 * 4], numpy.float32)


def find_voice(audio):
    """[start, end] seconds of every stretch with a voice."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    options = VadOptions(min_silence_duration_ms=500, min_speech_duration_ms=250, speech_pad_ms=200,
                         max_speech_duration_s=MAX_WINDOW - 1)
    return [[round(x["start"] / RATE, 2), round(x["end"] / RATE, 2)] for x in get_speech_timestamps(audio, options)]


class Whisper:
    def __init__(self, folder):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=cpu_count(),
                                  local_files_only=True)

    def detect(self, audio):
        return dict(self.model.detect_language(audio)[2])

    def transcribe(self, audio, language):
        mixed = language in EXAMPLE     # these need a wider search for English terms, and word times to split long pieces
        found, _ = self.model.transcribe(audio, language=language, task="transcribe", beam_size=5 if mixed else 1,
                                         initial_prompt=EXAMPLE.get(language), word_timestamps=mixed,
                                         temperature=[0.0, 0.4], condition_on_previous_text=False)
        out = []
        for s in found:
            pieces = split_long([(w.start, w.end, w.word) for w in s.words or []]) or [(s.start, s.end, s.text)]
            out += [{"start": a, "end": b, "text": text.strip(), "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                     "compression_ratio": s.compression_ratio} for a, b, text in pieces]
        return out


def load_engine(home, name):
    return Whisper(home / "models" / name)


# --- decisions ---

# An example of mixed speech. With it, the model writes English terms in English letters (npm install, server.js)
# instead of guessing at them in Urdu or Hindi letters.
EXAMPLE = {
    "ur": "اس ویڈیو میں ہم React component بنائیں گے، GitHub repository کھولیں گے اور config.py میں timeout 500 لکھیں گے۔",
    "hi": "इस वीडियो में हम React component बनाएंगे, GitHub repository खोलेंगे और config.py में timeout 500 लिखेंगे।"}


def split_long(words, longest=8):
    """Cut (start, end, word) lists at sentence ends, commas and pauses, so that times stay exact enough to quote."""
    if not words:
        return []
    pieces, now = [], []
    for i, w in enumerate(words):
        now.append(w)
        length, last = w[1] - now[0][0], i + 1 == len(words)
        pause = 0 if last else words[i + 1][0] - w[1]
        mark = w[2].strip()[-1:]
        if last or length >= 1.5 and mark in ".?!۔؟।" or length >= 3 and (mark in ",،;" or pause >= 0.5) or length >= longest and (
                pause >= 0.15 or length >= 1.5 * longest):
            pieces.append((now[0][0], w[1], "".join(x[2] for x in now)))
            now = []
    return pieces


def echoes(text, language):
    """True when a segment repeats the example, which would be invented speech."""
    def words(t):
        return re.findall(r"[\w.]+", t.lower())
    example, said = words(EXAMPLE.get(language, "")), words(text)
    runs = {tuple(example[i:i + 5]) for i in range(len(example) - 4)}
    return any(tuple(said[i:i + 5]) in runs for i in range(len(said) - 4))


def windows(regions):
    """Join nearby voices into pieces of up to MAX_WINDOW seconds, split at pauses.
    A pause is where a speaker is most likely to change language."""
    out = []
    for start, end in regions:
        if out:
            pause, so_far = start - out[-1][1], out[-1][1] - out[-1][0]
            if end - out[-1][0] <= MAX_WINDOW and pause <= (1 if so_far >= 5 else 3) and not (so_far >= 10 and pause > 0.8):
                out[-1][1] = end
                continue
        out.append([start, end])
    return out


def pick_language(probs, hint, history, sharp=False):
    """(language, confidence, alternative or None). `sharp` means the model can tell Hindi from Urdu."""
    if hint:
        probs = {k: probs.get(k, 0.0) for k in hint}
        total = sum(probs.values()) or 1
        probs = {k: v / total for k, v in probs.items()}
    lang = max(probs, key=probs.get)
    pair = {"hi", "ur"}
    if lang in pair and not (hint and len(pair & set(hint)) == 1):
        # The two sound nearly the same. Keep one per video, or the script would flip back and forth,
        # and name the other one unless a model that can hear the difference agrees.
        lang = max(pair & set(history), key=history.get, default=lang)
        both = probs.get("hi", 0) + probs.get("ur", 0)
        clear = sharp and probs.get(lang, 0) >= 0.75 * both
        return lang, round(both, 2), None if clear else (pair - {lang}).pop()
    if probs[lang] < 0.5 and history:
        lang = max(history, key=history.get)
    return lang, round(probs.get(lang, 0), 2), None


def _plain(text):
    return re.sub(r"[^\w\s]", "", text.lower()).split()


def flags(seg, previous):
    """Reasons not to trust a segment on its own. `previous` holds the texts just before it."""
    out = []
    if seg["avg_logprob"] < -1.0:
        out.append("low_confidence")
    if seg["no_speech_prob"] > 0.6:
        out.append("maybe_no_speech")
    if seg["compression_ratio"] > 2.4:
        out.append("high_compression")
    words = _plain(seg["text"])
    looped = any(words[i:i + n] * 4 == words[i:i + 4 * n]
                 for n in range(1, len(words) // 4 + 1) for i in range(len(words) - 4 * n + 1))
    if looped or len(previous) >= 2 and all(_plain(p) == words for p in previous[-2:]):
        out.append("repeated")
    return out


# --- stages ---

def _caption_file(folder, *kinds):
    for kind in kinds:
        found = sorted((folder / "captions").glob(kind + ".*"))
        if found:
            return kind, found[0]
    return None, None


def voice(ctx, progress):
    """Stage: where is there a voice? Skipped when good captions make transcription unnecessary."""
    manifest = ctx["manifest"]
    if not manifest["media"]["has_audio"] or _caption_file(ctx["dir"], "user", "human")[0]:
        yield "done"
        return
    if manifest["settings"].get("speech_model", NONE) == NONE:
        log = run_tool([shutil.which("ffmpeg"), "-hide_banner", "-nostats", "-protocol_whitelist", "file", "-i",
                        as_input(ctx["video"]), "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"], timeout=600)[2]
        peak = re.search(r"max_volume: (-?[\d.]+|-inf) dB", log)
        progress["silent"] = bool(peak) and float(peak[1]) < SILENT_DB
        yield "done"
        return
    start, end = manifest["settings"].get("range") or (0, manifest["media"]["duration_s"] or CHUNK)
    regions = progress.setdefault("regions", [])
    while (at := progress.get("at", start)) < end:
        audio = read_audio(ctx["video"], at, min(CHUNK, end - at))
        regions += [[round(a + at, 2), round(b + at, 2)] for a, b in find_voice(audio)]
        progress["loudest"] = max(progress.get("loudest", 0), float(abs(audio).max()) if len(audio) else 0)
        progress["at"] = at + CHUNK
        yield "done" if progress["at"] >= end else None


def _summary(status, source, rows, reason=None, notes=()):
    spoken = {}
    for r in rows:
        spoken[r["lang"] or "unknown"] = round(spoken.get(r["lang"] or "unknown", 0) + r["end"] - r["start"], 1)
    return {"status": status, "source": source, "reason": reason, "segments": len(rows), "language_seconds": spoken,
            "flagged": sum(bool(r["flags"]) for r in rows), "notes": list(notes)}


def _use_captions(ctx, kind, file, notes):
    track = next((t for t in ctx["manifest"]["source"].get("captions", []) if t["kind"] == kind), {})
    rows = [{"id": f"s{i:03d}", **cue, "text": redact.mask(cue["text"])[0], "lang": track.get("lang"), "lang_conf": None, "conf": None,
             "source": f"captions-{kind}", "flags": []}
            for i, cue in enumerate(captions.parse(captions.decode(file.read_bytes()), rolling=kind == "auto"), 1)]
    store.write_rows(ctx["dir"] / "speech.jsonl", rows)
    if kind == "auto":
        notes = [*notes, "The speech comes from the site's automatic captions, which often get names and terms wrong."]
    return {**_summary("captions", kind, rows, notes=notes), "track": track.get("key")}


def speech(ctx, progress):
    """Stage: write speech.jsonl from the best source: user, human captions, local transcription, auto captions."""
    manifest, folder = ctx["manifest"], ctx["dir"]
    note = manifest["source"].get("caption_note")
    notes = [note] if note else []
    found = manifest["stages"]["voice"]["progress"]
    model = manifest["settings"].get("speech_model", NONE)

    def finish(summary, rows=None):
        if rows is not None:
            store.write_rows(folder / "speech.jsonl", rows)
        manifest["speech"] = summary
        return "done"

    kind, file = _caption_file(folder, "user", "human")
    if kind:
        yield finish(_use_captions(ctx, kind, file, notes))
    elif not manifest["media"]["has_audio"]:
        yield finish(_summary(NONE, None, [], "The video has no audio track.", notes), [])
    elif model == NONE:
        kind, file = _caption_file(folder, "auto")
        if found.get("silent"):
            yield finish(_summary(NONE, None, [], "The audio is silent.", notes), [])
        elif kind:
            yield finish(_use_captions(ctx, kind, file, notes))
        else:
            yield finish(_summary("unavailable", None, [], "There is sound, but it was not transcribed. " +
                                  ("Download the speech model with get-model, then run this video again."
                                   if importlib.util.find_spec("faster_whisper") else "faster-whisper is not installed. See doctor."), notes), [])
    elif not found["regions"]:
        silent = 0 <= found.get("loudest", 1) < 10 ** (SILENT_DB / 20)
        yield finish(_summary(NONE, None, [], "The audio is silent." if silent else
                              "No voice was detected in the audio. There are other sounds, which these scripts cannot name.", notes), [])
    else:
        todo, engine = windows(found["regions"]), None
        rows = store.read_rows(folder / "speech.jsonl", progress.get("rows", 0))
        history = progress.setdefault("languages", {})
        while (n := progress.get("window", 0)) < len(todo):
            engine = engine or load_engine(ctx["home"], model)
            start, end = todo[n]
            audio = read_audio(ctx["video"], start, end - start)
            lang, sure, other = pick_language(engine.detect(audio), manifest["settings"].get("languages"), history,
                                              sharp=model == "turbo")
            history[lang] = round(history.get(lang, 0) + end - start, 2)
            for seg in engine.transcribe(audio, lang):
                if not seg["text"] or echoes(seg["text"], lang):
                    continue
                rows.append({
                    "id": f"s{len(rows) + 1:03d}", "start": round(start + seg["start"], 2),
                    "end": round(min(end, start + seg["end"]), 2), "text": redact.mask(seg["text"])[0], "lang": lang, "lang_conf": sure,
                    **({"lang_alt": other} if other else {}), "conf": round(math.exp(min(0, seg["avg_logprob"])), 2),
                    "source": "local-asr",
                    "flags": flags(seg, [r["text"] for r in rows[-2:]]) + (["language_uncertain"] if sure < 0.5 else [])})
            store.write_rows(folder / "speech.jsonl", rows)
            progress.update(window=n + 1, rows=len(rows))
            if n + 1 < len(todo):
                yield
        if any(r.get("lang_alt") for r in rows):
            notes.append("Some speech is Hindi or Urdu, which sound too alike to tell apart automatically. "
                         "If you know which, run again with --languages ur,en or hi,en.")
        if any(r["lang"] in ("hi", "ur") for r in rows):
            notes.append("Local transcription of Hindi and Urdu gets many words wrong. Check important details against the "
                         "screen." + ("" if model == "turbo" else " The turbo speech model is more accurate: get-model turbo, "
                                      "then run again with --speech-model turbo."))
        unsure = sum(bool(r["flags"]) for r in rows)
        if rows and unsure >= 0.6 * len(rows):
            notes.append(f"{unsure} of {len(rows)} speech lines are uncertain. There may be no real speech in this video, and "
                         "the words may be invented by the speech model.")
        yield finish({**_summary("transcribed" if rows else NONE, "local-asr" if rows else None, rows,
                                 None if rows else "A voice was detected, but no words were recognised.", notes),
                      "model": model}, rows)
