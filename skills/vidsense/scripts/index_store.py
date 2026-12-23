"""Saved indexes: one folder per video, plus the engine that runs stages and resumes them."""
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from typing import Callable

SCHEMA_VERSION = 1
ID = re.compile(r"[0-9a-f]{16}")
JOB = re.compile(r"url-[0-9a-f]{16}")


class StoreError(Exception):
    """A problem to show the user as one sentence."""


@dataclass
class Stage:
    name: str
    fn: Callable          # generator: fn(ctx, progress). Save work, update progress, then yield.
                          # Yield "done" with the last piece, so a short stage ends in one call.
    uses: tuple = ()      # settings that change this stage's result
    needs: tuple = ()     # earlier stages whose result it reads
    version: int = 1      # raise it when the output format or logic changes


def write_json(path, data):
    """Atomic, so an interruption never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_rows(path, rows):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    os.replace(tmp, path)


def read_rows(path, count=None):
    """The first `count` rows, or all. Rows beyond the count come from a step that was
    interrupted before it was recorded."""
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for i, line in enumerate(f) if count is None or i < count]
    except FileNotFoundError:
        return []


def new(sha, source, settings):
    return {"schema_version": SCHEMA_VERSION, "id": sha[:16], "sha256": sha, "source": source, "media": {},
            "settings": settings, "stages": {}, "warnings": [], "created": int(time.time())}


def save(home, manifest):
    folder = home / manifest["id"]
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "manifest.json", manifest)


def load(home, id_):
    """The manifest, or None when there is no such index."""
    if not ID.fullmatch(id_):
        return None
    try:
        data = json.loads((home / id_ / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        raise StoreError(f"The saved index {id_} is damaged. Delete it and process the video again.") from None
    if data.get("schema_version") != SCHEMA_VERSION:
        raise StoreError(f"The saved index {id_} uses format version {data.get('schema_version')}, but this skill "
                          f"reads version {SCHEMA_VERSION}. Update the skill, or delete the index.")
    return data


def folders(home):
    """Index and unfinished download folders only. Anything else in the home folder is left alone."""
    if not home.is_dir():
        return []
    return sorted(p for p in home.iterdir() if (ID.fullmatch(p.name) or JOB.fullmatch(p.name))
                  and p.is_dir() and not p.is_symlink())


def find_url(home, url=None, job=None):
    """Newest index made from this URL or download job."""
    best = None
    for p in folders(home):
        try:
            m = load(home, p.name)
        except StoreError:
            continue
        if m and (url and m["source"].get("url") == url or job and m["source"].get("job") == job):
            best = m if best is None or m["created"] >= best["created"] else best
    return best


def size_mb(folder):
    return round(sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6, 3)


def listing(home):
    rows = []
    for p in folders(home):
        row = {"id": p.name, "size_mb": size_mb(p)}
        try:
            m = load(home, p.name)
            if m:
                row.update(title=m["source"].get("title") or m["source"].get("name"),
                           duration_s=m["media"].get("duration_s"),
                           stages={k: v["status"] for k, v in m["stages"].items()})
            else:
                row["note"] = "unfinished download"
        except StoreError as e:
            row["note"] = str(e)
        rows.append(row)
    return {"ok": True, "home": str(home), "indexes": rows, "total_mb": round(sum(r["size_mb"] for r in rows), 3)}


def delete(home, id_=None):
    """Delete one index, or all of them when no id is given. Returns the deleted ids."""
    targets = [p for p in folders(home) if id_ is None or p.name == id_]
    for p in targets:
        shutil.rmtree(p)
    return [p.name for p in targets]


class Busy(StoreError):
    pass


class Lock:
    """Keeps two commands from working on one index at the same time, which would mix their results."""
    OLD = 180       # seconds without a sign of life, for computers where the other process cannot be checked

    def __init__(self, folder):
        self.file = folder / "busy.lock"

    def alive(self):
        try:
            pid, age = int(self.file.read_text() or 0), time.time() - self.file.stat().st_mtime
        except (OSError, ValueError):
            return self.file.exists() and time.time() - self.file.stat().st_mtime < 5     # just being written
        if os.name == "posix" and pid:
            try:
                os.kill(pid, 0)         # signal 0 only asks whether the process exists
            except ProcessLookupError:
                return False
            except PermissionError:
                pass
        return age < self.OLD

    def __enter__(self):
        for _ in range(2):
            try:
                with open(self.file, "x") as f:
                    f.write(str(os.getpid()))
                return self
            except FileExistsError:
                if self.alive():
                    raise Busy("Another command is still working on this video. Wait for it, then run resume.") from None
                self.file.unlink(missing_ok=True)
        raise Busy("Another command is still working on this video. Wait for it, then run resume.")

    def __exit__(self, *_):
        self.file.unlink(missing_ok=True)


def stage_key(stage, settings, keys):
    parts = [stage.name, stage.version, {k: settings.get(k) for k in stage.uses}, [keys[n] for n in stage.needs]]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def pending(manifest, stages):
    """Names of the stages that still have to run."""
    keys, out = {}, []
    for s in stages:
        keys[s.name] = stage_key(s, manifest["settings"], keys)
        record = manifest["stages"].get(s.name, {})
        if record.get("key") != keys[s.name] or record.get("status") != "done":
            out.append(s.name)
    return out


def run_stages(home, manifest, stages, deadline, video=None):
    """Run what is missing until the deadline. Returns (finished, names of reused stages).

    At least one step runs per call, so repeated calls always get further.
    """
    ctx = {"home": home, "dir": home / manifest["id"], "manifest": manifest, "video": video}
    todo, keys = pending(manifest, stages), {}
    for s in stages:
        keys[s.name] = stage_key(s, manifest["settings"], keys)
        if s.name not in todo:
            continue
        record = manifest["stages"].get(s.name, {})
        if record.get("key") != keys[s.name]:
            record = {"key": keys[s.name], "status": "partial", "progress": {}}
        manifest["stages"][s.name] = record
        for state in s.fn(ctx, record["progress"]):
            if state == "done":
                record["status"] = "done"
            save(home, manifest)
            if (lock := ctx["dir"] / "busy.lock").exists():
                os.utime(lock)
            last = record["status"] == "done" and s.name == todo[-1]
            if time.monotonic() > deadline and not last:
                return False, [x.name for x in stages if x.name not in todo]
            if state == "done":
                break
        record["status"] = "done"
        save(home, manifest)
    return True, [x.name for x in stages if x.name not in todo]
