"""Install the Python packages in a private folder, and use them from there.

Many systems (Homebrew, Ubuntu, Debian) refuse `pip install` for the whole computer. A folder of our own always works,
changes nothing else on the computer, and is easy to remove.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"


class SetupError(Exception):
    """One sentence for the user."""


def paths(home):
    """(folder, its programs, its Python, the file that says it is complete)"""
    folder = home / "python"
    programs = folder / ("Scripts" if os.name == "nt" else "bin")
    return folder, programs, programs / ("python.exe" if os.name == "nt" else "python"), folder / "vidsense-ready.txt"


def step(args, deadline):
    """Run one install step. False when the time is up; what pip already downloaded stays in its cache."""
    try:
        p = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=max(5, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        return False
    if p.returncode:
        lines = [x.strip() for x in (p.stderr + "\n" + p.stdout).splitlines() if x.strip()]
        text = " ".join(lines)
        if "ensurepip" in text:
            raise SetupError("Python cannot make its own folder yet. Install that part first: sudo apt install python3-venv")
        errors = [x for x in lines if x.lower().startswith("error")]
        raise SetupError("The Python packages could not be installed: " + (errors or lines or ["unknown error"])[-1][:300])
    return True


def install(home, deadline):
    """True when finished, False when the time is up."""
    folder, _, python, ready = paths(home)
    wanted = REQUIREMENTS.read_text(encoding="utf-8")
    if ready.is_file() and python.is_file() and ready.read_text(encoding="utf-8") == wanted:
        return True
    ready.unlink(missing_ok=True)
    if sys.version_info < (3, 10):
        raise SetupError("Python 3.10 or newer is required.")
    # Inside our own folder already: only the packages need an update.
    if Path(sys.prefix).resolve() != folder.resolve() and not step([sys.executable, "-m", "venv", "--clear", folder], deadline):
        return False
    if not step([python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-r", REQUIREMENTS], deadline):
        return False
    ready.write_text(wanted, encoding="utf-8")
    return True


def find_tesseract(windows=os.name == "nt"):
    """The usual Tesseract installer for Windows does not add its folder to the PATH."""
    if windows and not shutil.which("tesseract"):
        folder = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR"
        if folder.is_dir():
            os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(folder)


def switch(home, argv):
    """Run this command again with the private Python, if there is one. Returns its exit code, or None to go on here."""
    if not home:
        return None
    folder, programs, python, ready = paths(home)
    if not ready.is_file() or not python.is_file() or Path(sys.prefix).resolve() == folder.resolve():
        return None
    # yt-dlp is started by name, so its folder must be on the PATH.
    env = {**os.environ, "PATH": str(programs) + os.pathsep + os.environ.get("PATH", "")}
    args = [str(python), str(Path(argv[0]).resolve()), *argv[1:]]
    if os.name != "nt":
        os.execve(args[0], args, env)
    return subprocess.run(args, env=env).returncode
