"""Build dist/vidsense.zip for the Claude apps. Usage: python3 build_zip.py"""
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / "skills" / "vidsense"
ALLOWED = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def check_skill(text):
    """Raise ValueError for anything the Claude apps are documented to reject."""
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise ValueError("SKILL.md must start with frontmatter")
    fields = dict(re.findall(r"^([\w-]+):[ \t]*(.*)$", match[1], re.M))
    extra = set(fields) - ALLOWED
    if extra:
        raise ValueError(f"frontmatter keys not allowed: {sorted(extra)}")
    if fields.get("name") != SKILL.name:
        raise ValueError("name must match the folder name")
    if not 0 < len(fields.get("description", "")) <= 1024:
        raise ValueError("description must be 1 to 1,024 characters")
    if len(fields.get("compatibility", "")) > 500:
        raise ValueError("compatibility must be 500 characters or fewer")
    if len(text.splitlines()) >= 500:
        raise ValueError("SKILL.md must be under 500 lines")


def build(out=ROOT / "dist" / "vidsense.zip"):
    check_skill((SKILL / "SKILL.md").read_text(encoding="utf-8"))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SKILL.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and not f.name.startswith("."):
                # Fixed date, so the same source always gives the same ZIP.
                info = zipfile.ZipInfo("vidsense/" + f.relative_to(SKILL).as_posix(), (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                z.writestr(info, f.read_bytes())
    return out


if __name__ == "__main__":
    print(build())
