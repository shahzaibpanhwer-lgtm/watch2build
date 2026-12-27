#!/usr/bin/env python3
"""FLEURS speech benchmark: Whisper baselines vs IndicConformer and IndicWhisper.

This is a developer tool. Unlike the skill itself, it USES THE NETWORK: it downloads the
FLEURS test split and the ASR models from Hugging Face the first time, and it is not
sandboxed by netguard. Run it only on a machine where that is fine.

What it measures
----------------
For each (engine, language) it reports, over N FLEURS-test clips:
  - WER  : word error rate, after the normalization below
  - CER  : character error rate (matters more for Urdu/Hindi than WER)
  - RTF  : median real-time factor (seconds of compute per second of audio; lower is faster)

Engines
-------
  small          faster-whisper small    (the skill's current default)
  turbo          faster-whisper large-v3-turbo (the skill's optional model)
  indicconformer AI4Bharat indic-conformer-600m-multilingual, CTC decoding (ur + hi)
  indicwhisper   vasista22/whisper-hindi-large-v2 (HINDI ONLY)

Honesty notes baked into the report
-----------------------------------
  * IndicWhisper has NO Urdu checkpoint, so it is skipped for Urdu.
  * vasista22's training data includes FLEURS train+dev, so its FLEURS-test Hindi number
    is optimistic (train/test overlap). The report marks it. Do not compare it head-to-head
    with the others as if it were clean.
  * The published 36%/42% numbers in REQUIREMENTS_STATUS used an undocumented normalizer.
    This harness defines its normalization explicitly (see normalize()), so its baseline
    numbers may differ a little from those. Everything in ONE run is comparable; numbers
    across different normalizers are not.

Normalization (see normalize())
-------------------------------
  NFC; drop Arabic/Urdu harakat, tatweel and zero-width marks; unify common Urdu letter
  variants (Arabic yeh/kaf -> Urdu); map Arabic-Indic / Devanagari digits -> ASCII; drop
  punctuation; lowercase Latin; collapse whitespace. Devanagari gets the indic-nlp
  normalizer when that library is installed, else NFC only (a note is printed).

Usage
-----
  python3 compare/speech_bench.py --langs ur,hi --engines small,turbo,indicconformer,indicwhisper
  python3 compare/speech_bench.py --limit 20            # quick smoke slice
  python3 compare/speech_bench.py --engines indicconformer --langs ur --out ur.json

Dependencies (install only what you benchmark):
  pip install "datasets>=2.18" soundfile librosa
  pip install faster-whisper                 # small / turbo
  pip install torch torchaudio transformers  # indicconformer / indicwhisper
  # jiwer is optional; a built-in WER/CER is used when it is missing.

The IndicConformer repo on Hugging Face may be gated: request access and `huggingface-cli
login` first, or the engine is reported as skipped with the reason.
"""
import argparse
import json
import sys
import time
import unicodedata
from dataclasses import dataclass, field

# FLEURS config name per language code used in the skill.
FLEURS = {"ur": "ur_pk", "hi": "hi_in", "en": "en_us"}

# Characters to delete outright (diacritics, joiners, tatweel).
_STRIP = dict.fromkeys(
    [0x0640]                               # tatweel
    + list(range(0x064B, 0x0653))          # Arabic harakat
    + [0x0670]                             # superscript alef
    + list(range(0x200B, 0x2010))          # zero-width + direction marks
    + [0xFEFF]                             # BOM / ZWNBSP
    + [0x0591 + i for i in range(0)]       # (placeholder, keep list extensible)
)
# Letter unifications so the same word written two ways scores as one word.
_FOLD = {
    "\u064A": "\u06CC",  # Arabic yeh   -> Urdu yeh
    "\u0649": "\u06CC",  # alef maksura -> Urdu yeh
    "\u0643": "\u06A9",  # Arabic kaf   -> Urdu keheh
    "\u0629": "\u06C1",  # teh marbuta  -> heh goal
    "\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627",  # alef w/ hamza/madda -> bare alef
}
# Digit maps -> ASCII.
for _base in (0x0660, 0x06F0, 0x0966):  # Arabic-Indic, Extended (Urdu), Devanagari
    for _i in range(10):
        _FOLD[chr(_base + _i)] = str(_i)


def normalize(text, indic_normalizer=None):
    """Return the comparison form of a transcript. See module docstring for the scheme."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(_STRIP)
    text = "".join(_FOLD.get(ch, ch) for ch in text)
    if indic_normalizer is not None:
        text = indic_normalizer.normalize(text)
    # Keep letters, marks and digits; turn everything else into a space.
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        out.append(ch.lower() if cat[0] in "LMN" else " ")
    return " ".join("".join(out).split())


def _distance(ref, hyp):
    """Levenshtein distance over two token lists (or two strings, char-wise)."""
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1]


class Scorer:
    """Accumulates reference/hypothesis pairs and reports corpus WER and CER."""

    def __init__(self):
        self.w_err = self.w_tot = self.c_err = self.c_tot = 0

    def add(self, ref, hyp):
        rw, hw = ref.split(), hyp.split()
        self.w_err += _distance(rw, hw)
        self.w_tot += len(rw)
        self.c_err += _distance(list(ref.replace(" ", "")), list(hyp.replace(" ", "")))
        self.c_tot += len(ref.replace(" ", ""))

    def wer(self):
        return 100.0 * self.w_err / self.w_tot if self.w_tot else float("nan")

    def cer(self):
        return 100.0 * self.c_err / self.c_tot if self.c_tot else float("nan")


# --------------------------------------------------------------------------- engines

@dataclass
class Result:
    engine: str
    lang: str
    clips: int = 0
    wer: float = float("nan")
    cer: float = float("nan")
    rtf: float = float("nan")
    note: str = ""
    skipped: str = ""


class Engine:
    """Base class. Subclasses load lazily and implement transcribe(wav16k, lang) -> str."""
    name = "base"
    langs = {"ur", "hi", "en"}

    def load(self):
        pass

    def transcribe(self, wav, lang):
        raise NotImplementedError


class FasterWhisper(Engine):
    def __init__(self, size, home_name):
        self.name, self.size, self.home_name, self.model = f"fw:{home_name}", size, home_name, None

    def load(self):
        from pathlib import Path
        from faster_whisper import WhisperModel
        import os
        # Prefer a model the skill already downloaded to ~/.vidsense/models/<name>.
        local = Path(os.path.expanduser("~/.vidsense/models")) / self.home_name
        src = str(local) if (local / "model.bin").is_file() else self.size
        self.model = WhisperModel(src, device="cpu", compute_type="int8",
                                  local_files_only=(src == str(local)))

    def transcribe(self, wav, lang):
        segs, _ = self.model.transcribe(wav, language=lang, task="transcribe",
                                        beam_size=1, condition_on_previous_text=False)
        return " ".join(s.text for s in segs)


class IndicConformer(Engine):
    name = "indicconformer"
    langs = {"ur", "hi"}  # also many others; these are the two we test

    def __init__(self, decoding="ctc"):
        self.decoding, self.model = decoding, None

    def load(self):
        import torch
        from transformers import AutoModel
        self.torch = torch
        self.model = AutoModel.from_pretrained("ai4bharat/indic-conformer-600m-multilingual",
                                               trust_remote_code=True)
        self.model.eval()

    def transcribe(self, wav, lang):
        import torch
        wav_t = torch.from_numpy(wav).unsqueeze(0)  # (1, samples), already 16 kHz mono
        with torch.no_grad():
            out = self.model(wav_t, lang, self.decoding)
        return out[0] if isinstance(out, (list, tuple)) else str(out)


class IndicWhisper(Engine):
    name = "indicwhisper"
    langs = {"hi"}  # vasista22 ships no Urdu checkpoint

    def __init__(self):
        self.pipe = None

    def load(self):
        import torch
        from transformers import pipeline
        self.pipe = pipeline("automatic-speech-recognition",
                             model="vasista22/whisper-hindi-large-v2",
                             device="cuda:0" if torch.cuda.is_available() else "cpu",
                             chunk_length_s=30)
        # Force Hindi transcription (not translation).
        self.pipe.model.config.forced_decoder_ids = (
            self.pipe.tokenizer.get_decoder_prompt_ids(language="hi", task="transcribe"))

    def transcribe(self, wav, lang):
        return self.pipe({"array": wav, "sampling_rate": 16000})["text"]


def build_engines(names):
    table = {
        "small": lambda: FasterWhisper("small", "small"),
        "turbo": lambda: FasterWhisper("large-v3-turbo", "turbo"),
        "indicconformer": lambda: IndicConformer("ctc"),
        "indicwhisper": lambda: IndicWhisper(),
    }
    missing = [n for n in names if n not in table]
    if missing:
        sys.exit(f"Unknown engine(s): {', '.join(missing)}. Choose from {', '.join(table)}.")
    return [table[n]() for n in names]


# --------------------------------------------------------------------------- data + run

def load_indic_normalizers(langs):
    """Return {lang: normalizer or None}. Devanagari benefits from indic-nlp; Urdu does not."""
    out = {lang: None for lang in langs}
    if "hi" in langs:
        try:
            from indicnlp.normalize.indic_normalize import IndicNormalizerFactory
            out["hi"] = IndicNormalizerFactory().get_normalizer("hi")
        except Exception:
            print("note: indic-nlp-library not installed; Hindi uses NFC normalization only.",
                  file=sys.stderr)
    return out


def fleurs_clips(lang, limit):
    """Yield (float32-16k-mono numpy audio, reference text) from the FLEURS test split.

    Audio is decoded here with soundfile+librosa, not through the datasets Audio feature,
    so no torchcodec dependency is needed (newer `datasets` requires it otherwise).
    """
    import io
    import numpy as np
    import soundfile as sf
    import librosa
    from datasets import load_dataset, Audio
    ds = load_dataset("google/fleurs", FLEURS[lang], split="test")
    ds = ds.cast_column("audio", Audio(decode=False))  # keep raw {"path","bytes"}, don't decode
    for i, row in enumerate(ds):
        if limit and i >= limit:
            break
        a = row["audio"]
        src = io.BytesIO(a["bytes"]) if a.get("bytes") else a["path"]
        wav, sr = sf.read(src, dtype="float32")
        if wav.ndim > 1:
            wav = wav.mean(axis=1)
        if sr != 16000:
            wav = librosa.resample(wav, orig_sr=sr, target_sr=16000)
        ref = row.get("raw_transcription") or row.get("transcription") or ""
        yield np.ascontiguousarray(wav, dtype=np.float32), ref


def run(engine, lang, limit, normalizers):
    r = Result(engine.name, lang)
    if lang not in engine.langs:
        r.skipped = "no checkpoint for this language"
        return r
    try:
        engine.load()
    except Exception as e:  # missing dep, gated model, no network, OOM...
        r.skipped = f"load failed: {type(e).__name__}: {str(e)[:160]}"
        return r
    scorer, rtfs = Scorer(), []
    norm = normalizers.get(lang)
    try:
        for audio, ref_raw in fleurs_clips(lang, limit):
            t0 = time.monotonic()
            hyp_raw = engine.transcribe(audio, lang)
            rtfs.append((time.monotonic() - t0) / max(len(audio) / 16000, 1e-6))
            scorer.add(normalize(ref_raw, norm), normalize(hyp_raw, norm))
            r.clips += 1
    except Exception as e:
        r.skipped = f"run failed after {r.clips} clips: {type(e).__name__}: {str(e)[:160]}"
        return r
    if r.clips:
        rtfs.sort()
        r.wer, r.cer, r.rtf = scorer.wer(), scorer.cer(), rtfs[len(rtfs) // 2]
    if engine.name == "indicwhisper":
        r.note = "FLEURS train+dev is in its training data -> optimistic; not a clean comparison"
    return r


def table(results):
    head = f"{'engine':<16}{'lang':<6}{'clips':>6}{'WER%':>9}{'CER%':>9}{'RTF':>8}  note"
    lines = [head, "-" * len(head)]
    for r in results:
        if r.skipped:
            lines.append(f"{r.engine:<16}{r.lang:<6}{'':>6}{'  skipped':>9}{'':>9}{'':>8}  {r.skipped}")
        else:
            lines.append(f"{r.engine:<16}{r.lang:<6}{r.clips:>6}{r.wer:>9.1f}{r.cer:>9.1f}"
                         f"{r.rtf:>8.2f}  {r.note}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="FLEURS WER/CER benchmark for vidsense speech engines.")
    ap.add_argument("--langs", default="ur,hi", help="comma list from ur,hi,en")
    ap.add_argument("--engines", default="small,turbo,indicconformer,indicwhisper",
                    help="comma list from small,turbo,indicconformer,indicwhisper")
    ap.add_argument("--limit", type=int, default=0, help="clips per language (0 = whole test split)")
    ap.add_argument("--out", help="write full results as JSON here")
    args = ap.parse_args()

    langs = [x.strip() for x in args.langs.split(",") if x.strip()]
    bad = [l for l in langs if l not in FLEURS]
    if bad:
        sys.exit(f"Unknown language(s): {', '.join(bad)}. Choose from {', '.join(FLEURS)}.")
    engines = build_engines([x.strip() for x in args.engines.split(",") if x.strip()])
    normalizers = load_indic_normalizers(langs)

    results = []
    for engine in engines:
        for lang in langs:
            r = run(engine, lang, args.limit, normalizers)
            results.append(r)
            print(f"  done: {r.engine} / {r.lang} -> "
                  f"{'SKIPPED ' + r.skipped if r.skipped else f'WER {r.wer:.1f}% CER {r.cer:.1f}% over {r.clips} clips'}",
                  file=sys.stderr)

    print("\n" + table(results))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump([r.__dict__ for r in results], f, ensure_ascii=False, indent=2)
        print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
