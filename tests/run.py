"""Run every test, several at a time. Usage: python3 tests/run.py"""
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
names = sorted({t.id() for file in unittest.defaultTestLoader.discover(str(HERE))
                for group in file for t in (group if isinstance(group, unittest.TestSuite) else [group])})


def run(name):
    start = time.time()
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", name], cwd=HERE, capture_output=True, encoding="utf-8")
    return name, p.returncode, p.stderr, time.time() - start


failed = skipped = 0
with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
    for name, code, log, seconds in pool.map(run, names):
        skip = "skipped=" in log
        skipped += skip
        print(f"{'FAIL' if code else 'SKIP' if skip else 'ok':5}{name}  {seconds:.1f}s", flush=True)
        if code:
            failed += 1
            print(log)
print(f"{len(names)} tests, {failed} failed, {skipped} skipped")
sys.exit(bool(failed))
