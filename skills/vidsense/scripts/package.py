"""Export an index as one .vidsense.zip without the video, and import it safely on another device."""
import json
import re
import shutil
import stat
import zipfile

import index_store as store

SUFFIX = ".vidsense.zip"
MOST_FILES, MOST_BYTES, MOST_ONE = 3000, 400_000_000, 60_000_000
SAFE = re.compile(r"(?:manifest\.json|chapters\.json|(?:speech|frames|ocr)\.jsonl|evidence/\d{2,3}\.md|"
                  r"(?:sheets|frames|crops|zoom)/[\w-]+\.jpg|code/files\.json|code/\d{2,3}-[\w.-]{1,60}/v\d{2,3}/[\w-][\w.-]{0,80})")
FOLDERS = ("evidence", "sheets", "frames", "crops", "zoom", "code")


class PackageError(Exception):
    """One sentence for the user."""


def export(folder, manifest, out):
    """Write the ZIP. The path of the video on this computer is left out."""
    clean = json.loads(json.dumps(manifest))
    source = clean["source"]
    clean["source"] = {k: source[k] for k in ("url", "platform", "platform_id", "title", "name", "captions", "caption_note") if k in source}
    clean["source"]["type"] = "imported"
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink() and p.name != "manifest.json"
             and SAFE.fullmatch(p.relative_to(folder).as_posix())]
    part = out.with_name(out.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(clean, ensure_ascii=False))
        for p in files:
            z.write(p, p.relative_to(folder).as_posix(), zipfile.ZIP_STORED if p.suffix == ".jpg" else zipfile.ZIP_DEFLATED)
    part.replace(out)
    return round(out.stat().st_size / 1e6, 2)


def check(z):
    """The entries of an untrusted ZIP, or an error."""
    entries = z.infolist()
    if len(entries) > MOST_FILES:
        raise PackageError("This index has too many files, so it was not opened.")
    names, total = set(), 0
    for e in entries:
        mode = e.external_attr >> 16
        if e.is_dir():
            continue
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG) or not SAFE.fullmatch(e.filename) or ".." in e.filename or e.filename.lower() in names:
            raise PackageError("This is not a clean vidsense index: it contains a file that does not belong there.")
        names.add(e.filename.lower())
        total += e.file_size
        if e.file_size > MOST_ONE or total > MOST_BYTES:
            raise PackageError("This index is too large when unpacked, so it was not opened.")
    if "manifest.json" not in names:
        raise PackageError("This ZIP is not a vidsense index.")
    return [e for e in entries if not e.is_dir()]


def inspect(folder, manifest):
    """The data may name files too. Refuse any name that leads out of the index or does not exist in it."""
    def inside(name):
        return isinstance(name, str) and SAFE.fullmatch(name) and ".." not in name and (folder / name).is_file()
    view = manifest["view"]
    named = [x["file"] for x in [*view["sheets"], *view["frames"], *manifest["evidence"]]]
    for f in store.read_json(folder / "code" / "files.json"):
        if not re.fullmatch(r"\d{2,3}-[\w.-]{1,60}", f["folder"]) or ".." in f["folder"]:
            raise KeyError("folder")
        named += [v["saved"] for v in f["versions"] if v.get("saved")]
        if not all(isinstance(v["version"], int) for v in f["versions"]) or not all(re.fullmatch(r"f\d+", v["frame"]) for v in f["views"]):
            raise KeyError("version")
    if not all(inside(n) for n in named):
        raise KeyError("file")
    float(manifest["media"]["duration_s"])
    for key in ("speech", "text", "code", "stages", "settings", "warnings"):
        manifest[key]


def import_(home, path):
    """Unpack into the home folder. Returns (id, True when it was new)."""
    try:
        with zipfile.ZipFile(path) as z:
            entries = check(z)
            with z.open("manifest.json") as f:
                manifest = json.loads(f.read(MOST_ONE).decode("utf-8"))
            id_ = manifest.get("id") if isinstance(manifest, dict) else None
            if not isinstance(id_, str) or not store.ID.fullmatch(id_) or not str(manifest.get("sha256", "")).startswith(id_):
                raise PackageError("This ZIP is not a vidsense index.")
            if manifest.get("schema_version") != store.SCHEMA_VERSION:
                raise PackageError("This index was made by another version of vidsense and cannot be read by this one.")
            if not isinstance(manifest.get("view"), dict) or manifest.get("source", {}).get("type") != "imported":
                raise PackageError("This index is not finished. Finish it on the first device and export it again.")
            if (home / id_).exists():
                return id_, False
            scratch = home / f"import-{id_}"
            shutil.rmtree(scratch, ignore_errors=True)
            scratch.mkdir(parents=True)
            try:
                room = MOST_BYTES
                for e in entries:
                    target = scratch / e.filename
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(e) as source, open(target, "wb") as out:    # count real bytes; the header may lie
                        while block := source.read(1 << 20):
                            room -= len(block)
                            if room < 0:
                                raise PackageError("This index is too large when unpacked, so it was not opened.")
                            out.write(block)
                    if target.suffix == ".jpg" and target.read_bytes()[:2] != b"\xff\xd8":
                        raise PackageError("This is not a clean vidsense index: a picture in it is not a picture.")
                for name in ("speech.jsonl", "frames.jsonl", "ocr.jsonl"):
                    store.read_rows(scratch / name)
                store.read_json(scratch / "chapters.json")
                inspect(scratch, manifest)
                scratch.replace(home / id_)
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            return id_, True
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError, AttributeError, RuntimeError, NotImplementedError, OSError):
        raise PackageError("This index file is damaged or is not a vidsense index.") from None
