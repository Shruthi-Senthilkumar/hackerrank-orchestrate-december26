"""Recompute the hashes in code/evaluation/integrity.json and report every mismatch, missing file and extra file.
Exit code 0 when everything matches, 1 otherwise.
Usage: verify_integrity.py [--manifest PATH]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import integrity_manifest as im  # noqa: E402


def compare(label, want, got):
    """List of problem strings for two {name: sha256} maps (or two hashes)."""
    if isinstance(want, str):
        return [] if want == got else [f"{label}: hash changed"]
    out = [f"{label}: {k} changed" for k in sorted(set(want) & set(got)) if want[k] != got[k]]
    out += [f"{label}: {k} missing" for k in sorted(set(want) - set(got))]
    out += [f"{label}: {k} not in the manifest" for k in sorted(set(got) - set(want))]
    return out


def verify(manifest, root=im.ROOT):
    now = im.build(root)
    problems = []
    for key in ("output_csv", "code_zip_members", "dataset", "traces"):
        problems += compare(key, manifest[key], now[key])
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", default=str(im.ROOT / "code" / "evaluation" / "integrity.json"))
    a = ap.parse_args(argv)
    manifest = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    problems = verify(manifest)
    for p in problems[:50]:
        print("MISMATCH", p)
    sizes = {k: (len(manifest[k]) if isinstance(manifest[k], dict) else 1)
             for k in ("output_csv", "code_zip_members", "dataset", "traces")}
    print(f"integrity: {len(problems)} problem(s); checked {sizes}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
