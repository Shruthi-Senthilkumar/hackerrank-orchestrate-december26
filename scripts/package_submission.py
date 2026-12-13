"""Stage and zip the submission: code.zip, chat_transcript.zip (log.txt + agent-trace.zip). Output.csv is checked.

Usage: package_submission.py [--dry-run] [--skip-chat]
--dry-run lists the files and sizes and runs every check, but writes no staging directory and no zips.
Excludes: .cache, __pycache__, .venv, *.pyc, .env files, other zips, sample (non-scored) traces.
A secret scan runs on every staged file and aborts the build on a hit.
"""
import argparse
import csv
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.stdout.reconfigure(encoding="utf-8")

EXCLUDE_DIRS = {".cache", "__pycache__", ".venv", "node_modules", ".pytest_cache", ".git", ".idea", ".vscode",
                "submission-stage", "failed"}
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".zip", ".tmp", ".log"}
BINARY_SUFFIX = {".jpg", ".jpeg", ".png", ".mp4", ".zip", ".sqlite", ".gif", ".webp"}
from agent.config import SECRET_PATTERNS  # noqa: E402


def scored_ids():
    with open(ROOT / "dataset" / "marketing_requests.csv", encoding="utf-8", newline="") as f:
        return {r["case_id"] for r in csv.DictReader(f)}


def is_excluded(rel, scored):
    """True for files that must not ship: caches, envs, bytecode, zips, traces of non-scored (sample) cases and the
    generated viewer pages (evaluation/viewer/)."""
    parts = set(rel.parts)
    if parts & EXCLUDE_DIRS or rel.suffix in EXCLUDE_SUFFIX:
        return True
    if rel.name == ".env" or (rel.name.startswith(".env.") and rel.name != ".env.example"):
        return True
    if rel.parts[0] == "traces":
        return rel.suffix != ".json" or rel.stem not in scored
    if rel.parts[:2] == ("evaluation", "viewer"):      # generated HTML (a build artifact): viewer.py regenerates it
        return True
    return False


def code_files(code_dir, scored):
    return sorted(p for p in code_dir.rglob("*") if p.is_file() and not is_excluded(p.relative_to(code_dir), scored))


def scan_secrets(paths):
    """Return [(path, label)] for files containing key-like strings (binary files are skipped)."""
    hits = []
    for p in paths:
        if p.suffix.lower() in BINARY_SUFFIX:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, pat in SECRET_PATTERNS:
            if pat.search(text):
                hits.append((p, label))
                break
    return hits


def project_trace_dir():
    """~/.claude/projects folder of this repo: the repo path with every non-alphanumeric character as '-'."""
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))


def human(n):
    return f"{n / 1024:,.1f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:,.1f} MB"


def build_zip(zip_path, files, base):
    if zip_path.exists():
        zip_path.replace(zip_path.with_name(zip_path.name + ".prev"))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(base).as_posix())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-chat", action="store_true")
    ap.add_argument("--transcript-only", action="store_true",
                    help="rebuild only agent-trace.zip and chat_transcript.zip (after the last session ends); "
                         "code.zip is left as it is")
    a = ap.parse_args(argv)
    problems = []
    scored = scored_ids()
    code_dir = ROOT / "code"
    files = code_files(code_dir, scored)
    extras = [(ROOT / "docs" / "SECURITY.md", "SECURITY.md")]          # shipped at the archive root beside the README
    rels = {p.relative_to(code_dir).as_posix() for p in files} | {rel for src, rel in extras if src.is_file()}
    print(f"== code.zip: {len(files)} files, {human(sum(p.stat().st_size for p in files))}")
    by_top = {}
    for p in files:
        top = p.relative_to(code_dir).parts[0] if len(p.relative_to(code_dir).parts) > 1 else "(root)"
        s = by_top.setdefault(top, [0, 0])
        s[0] += 1
        s[1] += p.stat().st_size
    for top, (n, size) in sorted(by_top.items()):
        print(f"   {top:18} {n:4} files {human(size):>10}")
    for required in ("main.py", "README.md", "SECURITY.md", "requirements.txt", "evaluation/evaluation.md", "evaluation/usage_report.md",
                     "creative_cache/creatives.json", "agent/config.py"):
        src = code_dir / required if (code_dir / required).is_file() else dict((r, p) for p, r in extras).get(required)
        if required not in rels or src is None or Path(src).stat().st_size == 0:
            problems.append(f"code.zip is missing or has an empty {required}")
    missing_traces = sorted(scored - {Path(r).stem for r in rels if r.startswith("traces/")})
    if missing_traces:
        problems.append(f"{len(missing_traces)} scored traces missing, e.g. {missing_traces[:3]}")
    hits = scan_secrets(files + [src for src, _ in extras if src.is_file()])
    for p, label in hits:
        problems.append(f"SECRET SCAN: {label} pattern in code/{p.relative_to(code_dir).as_posix()}")

    out = ROOT / "output.csv"
    if not out.is_file():
        problems.append("output.csv does not exist at the repo root (run the agent first)")
    else:
        from evaluation import check_output
        bad, n = check_output.check(out, ROOT / "dataset" / "marketing_requests.csv")
        print(f"== output.csv: {n} rows, {'passes check_output' if not bad else str(len(bad)) + ' problem(s)'}")
        problems += [f"output.csv: {b}" for b in bad[:5]]

    if a.transcript_only:
        a.skip_chat = False
        problems = []                     # code.zip is not rebuilt, so only transcript problems count
    trace_files, trace_dir = [], project_trace_dir()
    if not a.skip_chat:
        log = ROOT / "log.txt"
        if not log.is_file():
            problems.append("log.txt is missing")
        else:
            print(f"== chat_transcript.zip: log.txt {human(log.stat().st_size)}")
            if scan_secrets([log]):
                problems.append("SECRET SCAN: key-like string in log.txt")
        if trace_dir.is_dir():
            trace_files = sorted(p for p in trace_dir.rglob("*") if p.is_file() and p.suffix in (".jsonl", ".json", ".txt", ".md"))
            print(f"   agent-trace/claude-code/: {len(trace_files)} files from {trace_dir.name}, "
                  f"{human(sum(p.stat().st_size for p in trace_files))}")
            for p, label in scan_secrets(trace_files):
                problems.append(f"SECRET SCAN: {label} pattern in trace {p.name}")
        else:
            problems.append(f"no Claude Code session folder at {trace_dir}")

    for p in problems:
        print("  PROBLEM:", p)
    if a.dry_run:
        print(f"dry run: nothing written ({len(problems)} problem(s) found)")
        return 1 if problems else 0
    if problems:
        print("aborting: fix the problems above first")
        return 1
    stage = ROOT / "submission-stage"
    if a.transcript_only:
        pass
    elif stage.exists():
        shutil.rmtree(stage)
    for p in ([] if a.transcript_only else files):
        dest = stage / p.relative_to(code_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
    if not a.transcript_only:
        for src, rel in extras:
            if src.is_file():
                shutil.copy2(src, stage / rel)
        staged = sorted(p for p in stage.rglob("*") if p.is_file())
        build_zip(ROOT / "code.zip", staged, stage)
        print(f"wrote code.zip ({len(staged)} files)")
    if not a.skip_chat:
        tdir = ROOT / "agent-trace-stage" / "agent-trace" / "claude-code"
        if tdir.parent.parent.exists():
            shutil.rmtree(tdir.parent.parent)
        tdir.mkdir(parents=True)
        for p in trace_files:
            dest = tdir / p.relative_to(trace_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
        base = ROOT / "agent-trace-stage"
        build_zip(ROOT / "agent-trace.zip", sorted(f for f in base.rglob("*") if f.is_file()), base)
        shutil.rmtree(base)
        build_zip(ROOT / "chat_transcript.zip", [ROOT / "log.txt", ROOT / "agent-trace.zip"], ROOT)
        print("wrote agent-trace.zip and chat_transcript.zip (log.txt + agent-trace.zip at the archive root)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
