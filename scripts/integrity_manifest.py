"""Write code/evaluation/integrity.json: SHA-256 of output.csv, of every member of code.zip, of every dataset file
and of every agent trace. scripts/verify_integrity.py recomputes them and reports mismatches. Text files are hashed
with line endings normalised (CRLF -> LF); binary files byte for byte.

The manifest ships inside code.zip, so the member evaluation/integrity.json is left out of the code.zip list.
Order: build code.zip, run this, rebuild code.zip (the other members are unchanged), then verify.
Usage: integrity_manifest.py [--out PATH]
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF_MEMBER = "evaluation/integrity.json"
# text files are hashed with CRLF normalised to LF, so a git checkout that rewrites line endings is not a change
TEXT_SUFFIXES = (".json", ".csv", ".md", ".py", ".txt", ".html", ".example", ".toml", ".cfg", ".ini", ".yml", ".yaml")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _is_text(name):
    return str(name).lower().endswith(TEXT_SUFFIXES)


def sha256_content(name, data):
    """SHA-256 of a file's bytes; text files (by suffix) have CRLF normalised to LF first."""
    return sha256_bytes(data.replace(b"\r\n", b"\n") if _is_text(name) else data)


def sha256_file(path):
    with open(path, "rb") as f:
        return sha256_content(path, f.read())


def zip_members(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: sha256_content(i.filename, z.read(i)) for i in z.infolist()
                if not i.is_dir() and i.filename != SELF_MEMBER}


def tree(base, pattern="**/*"):
    base = Path(base)
    return {p.relative_to(base).as_posix(): sha256_file(p) for p in sorted(base.glob(pattern)) if p.is_file()}


def build(root=ROOT):
    root = Path(root)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                                check=False).stdout.strip() or None
    except OSError:
        commit = None
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": commit,
        "output_csv": sha256_file(root / "output.csv"),
        "code_zip_members": zip_members(root / "code.zip"),
        "dataset": tree(root / "dataset"),
        "traces": tree(root / "code" / "traces", "case_*.json"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(ROOT / "code" / "evaluation" / "integrity.json"))
    a = ap.parse_args(argv)
    m = build()
    Path(a.out).write_text(json.dumps(m, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {a.out}: output.csv {m['output_csv'][:12]}, {len(m['code_zip_members'])} code.zip members, "
          f"{len(m['dataset'])} dataset files, {len(m['traces'])} traces")


if __name__ == "__main__":
    sys.exit(main())
