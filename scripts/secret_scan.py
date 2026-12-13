"""Scan files, folders and zip archives (nested zips too) for key-shaped strings and .env files.
Prints only the location and the pattern name, never the matched text. Exit code 1 on any hit.
Usage: secret_scan.py PATH [PATH ...]"""
import io
import re
import sys
import zipfile
from pathlib import Path

PATTERNS = {
    "openai_key": re.compile(rb"sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}"),
    "groq_key": re.compile(rb"gsk_[A-Za-z0-9]{20,}"),
    "google_key": re.compile(rb"AIza[0-9A-Za-z_\-]{30,}"),
    "bearer_token": re.compile(rb"Bearer\s+[A-Za-z0-9._\-]{20,}"),
    "cerebras_key": re.compile(rb"csk-[A-Za-z0-9]{20,}"),
}
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".cache"}
hits = []


def scan_bytes(label, data):
    name = label.replace("\\", "/").rsplit("/", 1)[-1]
    if name == ".env" or (name.startswith(".env") and name != ".env.example"):
        hits.append((label, "env_file"))
    if name == ".env.example" and re.search(rb"=[ \t]*[^\s#]", data):
        hits.append((label, "env_example_has_value"))
    for pname, rx in PATTERNS.items():
        if rx.search(data):
            hits.append((label, pname))


def scan_zip(label, data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            inner = z.read(info)
            sub = f"{label}!{info.filename}"
            if info.filename.lower().endswith(".zip"):
                scan_zip(sub, inner)
            else:
                scan_bytes(sub, inner)


def scan_path(p):
    p = Path(p)
    if p.is_dir():
        for f in p.rglob("*"):
            if f.is_file() and not (SKIP_DIRS & set(f.relative_to(p).parts)) and f.suffix != ".sqlite":
                scan_path(f)
        return
    data = p.read_bytes()
    if p.suffix.lower() == ".zip":
        scan_zip(str(p), data)
    else:
        scan_bytes(str(p), data)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        scan_path(arg)
    for label, pname in hits:
        print(f"HIT {pname}: {label}")
    print(f"secret scan: {len(hits)} hit(s) over {', '.join(sys.argv[1:])}")
    sys.exit(1 if hits else 0)
