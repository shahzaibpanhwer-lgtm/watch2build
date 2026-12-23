"""Make the comparison videos: python3 compare/make_videos.py <out folder> <folder with node_modules and shot.js> <piper voice.onnx>
Needs ffmpeg, piper-tts, node with Playwright, highlight.js and the two fonts (see tests/data/README.md)."""
import json
import random
import subprocess
import sys
from pathlib import Path

out, tools, voice = (Path(p).resolve() for p in sys.argv[1:4])
out.mkdir(parents=True, exist_ok=True)

CODE = '''import csv
import sqlite3
from dataclasses import dataclass
from pathlib import Path

DB_PATH = Path("data") / "stock_v7.db"
LOW_LIMIT = 15


@dataclass
class Item:
    sku: str
    name: str
    count: int
    price_cents: int = 0

    @property
    def is_low(self) -> bool:
        return 0 <= self.count < LOW_LIMIT


def connect(path=DB_PATH):
    conn = sqlite3.connect(path, timeout=2.5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    return conn


def load_items(conn, prefix="A1-"):
    rows = conn.execute(
        "SELECT sku, name, count, price_cents FROM items WHERE sku LIKE ? ORDER BY name",
        (f"{prefix}%",),
    )
    return [Item(**dict(r)) for r in rows]


def total_value(items):
    return sum(i.count * i.price_cents for i in items) / 100


def write_report(items, target="low_stock.csv"):
    low = [i for i in items if i.is_low]
    with open(target, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["sku", "name", "count"])
        for i in sorted(low, key=lambda i: (i.count, i.sku)):
            writer.writerow([i.sku, i.name, i.count])
    return len(low)


if __name__ == "__main__":
    with connect() as conn:
        items = load_items(conn)
        print(f"{write_report(items)} low items, value {total_value(items):.2f}")
'''
FINAL = CODE.replace("timeout=2.5", "timeout=30").replace("LOW_LIMIT = 15", "LOW_LIMIT = 12").replace(
    'conn.execute("PRAGMA journal_mode=WAL")\n', 'conn.execute("PRAGMA journal_mode=WAL")\n    conn.execute("PRAGMA foreign_keys=ON")\n')


def page(html, name):
    script = tools / "page.js"
    script.write_text("const {chromium}=require('playwright'),fs=require('fs');(async()=>{const b=await chromium.launch();for(const x of JSON.parse("
                      "fs.readFileSync(process.argv[2]))){const p=await b.newPage({viewport:{width:x.w,height:x.h}});await p.setContent(x.html);"
                      "await p.screenshot({path:x.path})}await b.close()})()")
    spec = tools / "pages.json"
    spec.write_text(json.dumps([{"html": h, "path": str(out / f"{n}.png"), "w": 1280, "h": 720} for h, n in zip(html, name)]))
    subprocess.run(["node", str(script), str(spec)], cwd=tools, check=True)


def slide(title, lines):
    items = "".join(f"<li>{x}</li>" for x in lines)
    return f'<body style="margin:0;background:#fff;color:#223;font:30px sans-serif"><h1 style="margin:60px 80px 30px;font-size:46px">{title}</h1><ul style="margin:0 100px;line-height:62px">{items}</ul>'


def speak(lines, length, path):
    """Voice lines [(second, text)] on a silent track."""
    parts, args = [], ["-f", "lavfi", "-t", str(length), "-i", "anullsrc=r=22050:cl=mono"]
    for n, (t, text) in enumerate(lines, 1):
        wav = out / f"say{n}.wav"
        subprocess.run([sys.executable, "-m", "piper", "-m", str(voice), "-f", str(wav)], input=text, text=True, check=True, capture_output=True)
        args += ["-i", str(wav)]
        parts.append(f"[{n}:a]adelay={int(t * 1000)}:all=1[a{n}]")
    names = "".join(f"[a{n}]" for n in range(1, len(lines) + 1))
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", ";".join(parts) + f";[0:a]{names}amix={len(lines) + 1}:duration=first:normalize=0",
                    "-ar", "44100", str(path)], check=True)


def video(name, shots, lines=()):
    length = sum(s for _, s in shots)
    listing = out / f"{name}.txt"
    listing.write_text("".join(f"file '{out / p}.png'\nduration {s}\n" for p, s in shots) + f"file '{out / shots[-1][0]}.png'\n")
    args = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
    if lines:
        speak(lines, length, out / f"{name}.wav")
        args += ["-i", str(out / f"{name}.wav"), "-c:a", "aac"]
    subprocess.run([*args, "-t", str(length), "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", str(out / f"{name}.mp4")], check=True)


# --- code.mp4: a small-font tutorial with a scroll, a short error and an edit ---
base = dict(file="stock.py", lang="python", size=15, theme="dark")
ok, bad = "$ python stock.py\n6 low items, value 1843.70", "$ python stock.py\nsqlite3.OperationalError: database is locked"
shots = [dict(base, code=CODE, top=0, term="$ "), dict(base, code=CODE, top=22, term="$ "), dict(base, code=CODE, top=22, term=bad),
         dict(base, code=FINAL, top=0, term="$ "), dict(base, code=FINAL, top=23, term=ok)]
for n, s in enumerate(shots):
    s["name"] = f"c{n}"
(tools / "code.json").write_text(json.dumps(shots))
subprocess.run(["node", "shot.js", str(out), "code.json"], cwd=tools, check=True)
video("code", [("c0", 16), ("c1", 14), ("c2", 0.5), ("c1", 7.5), ("c0", 6), ("c3", 14), ("c4", 14)], [
    (1, "This script finds the products that are running low, and writes them to a file."),
    (9, "The connection waits two and a half seconds when the database is busy."),
    (17, "Here we read the items, and write the report with semicolons."),
    (32, "Did you see that? Another process was writing at the same time."),
    (45, "So I let it wait longer, I turn on foreign keys, and I lower the limit."),
    (59, "Now it runs, and we get six products.")])
(out / "final_stock.py").write_text(FINAL)

# --- slides.mp4: pairs of slides that differ in one word or number, without sound ---
pairs = [("Backup plan", ["Copy the database every 6 hours", "Keep copies for 30 days", "Test a restore each month"], ("30 days", "90 days")),
         ("Access rules", ["Editors can publish pages", "Guests can read drafts", "Admins can delete users"], ("can read drafts", "cannot read drafts")),
         ("Server sizes", ["Web: 4 cores", "Worker: 8 cores", "Database: 16 cores"], ("Worker: 8", "Worker: 6")),
         ("Release steps", ["Merge on Tuesday", "Test on staging", "Release on Thursday"], ("Release on Thursday", "Release on Wednesday")),
         ("Limits", ["100 requests per minute", "Files up to 25 MB", "Reports every 15 minutes"], ("25 MB", "26 MB"))]
html, names = [], []
for n, (title, lines, (a, b)) in enumerate(pairs):
    html += [slide(title, lines), slide(title, [x.replace(a, b) for x in lines])]
    names += [f"s{n}a", f"s{n}b"]
page(html, names)
video("slides", [(n, 9) for n in names])

# --- lecture.mp4: 18 minutes with facts that are only said or only shown ---
rnd = random.Random(4)
topics = ["Harbours", "Lighthouses", "Tides", "Ferries", "Cranes", "Pilots", "Containers", "Docks", "Anchors", "Maps", "Weather", "Signals",
          "Fuel", "Fishing", "Bridges", "Canals", "Safety", "Review"]
shown = {3: "Mean tide at Port Ellery: 4.35 m", 9: "Permit form: HB-2207", 15: "Reading: pages 118 to 141"}
page([slide(t, [f"{t} and trade", f"{t} in the north", *([shown[i]] if i in shown else ["A short history"])]) for i, t in enumerate(topics)],
     [f"l{i:02d}" for i in range(18)])
filler = ["{t} were built for trade, and later they changed with the size of the ships.", "People who work with {t} say that planning matters more than speed.",
          "In the north, {t} look different, because the winters are long and the water is rough.", "We will come back to {t} at the end of the lecture."]
lines = []
for i, t in enumerate(topics):
    for k in range(3):
        lines.append((i * 60 + 3 + k * 19, rnd.choice(filler).format(t=t.lower())))
special = {40: "Remember that the written test is on the ninth of June, in room twelve.", 440: "The oldest lighthouse on this coast was finished in seventeen eighty two.",
           634: "The slide has an old number. The permit now costs forty five euros, not thirty.", 1010: "For next week, compare two canals and send me one page."}
lines = sorted([x for x in lines if not any(abs(x[0] - t) < 14 for t in special)] + list(special.items()))
video("lecture", [(f"l{i:02d}", 60) for i in range(18)], lines)
