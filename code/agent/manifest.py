"""Reproducibility record for one run: code version, prompts, data and model chain hashes, flags and timing."""
import hashlib
import json
import platform
import subprocess
import sys
import time

from . import config, llm, parser, planner

MANIFEST = config.CODE_DIR / "run_manifest.json"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git_state():
    """(commit, dirty) of the repository, or ('unknown', None) outside git."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=config.ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=config.ROOT,
                               capture_output=True, text=True, timeout=10)
        return head.stdout.strip() or "unknown", bool(dirty.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return "unknown", None


def dataset_hashes():
    """sha256 of every dataset table/CSV/brief; media files are summarised by one hash over names and sizes."""
    out = {}
    base = config.DATASET
    files = sorted(list(base.glob("*.sqlite")) + list(base.glob("*.csv")) + list(base.glob("*.md"))
                   + list((base / "campaign_briefs").glob("*.md")))
    for p in files:
        out[p.relative_to(base).as_posix()] = sha256_file(p)
    if config.MEDIA_DIR.is_dir():
        listing = [f"{p.relative_to(base).as_posix()}:{p.stat().st_size}" for p in sorted(config.MEDIA_DIR.rglob("*")) if p.is_file()]
        out["media/ (names+sizes)"] = sha256_text(chr(10).join(listing))
    return out


def prompt_hashes():
    texts = {"planner.SYSTEM": planner.SYSTEM, "planner.REPAIR_SYSTEM": planner.REPAIR_SYSTEM,
             "planner.LITE_SYSTEM": planner.LITE_SYSTEM, "parser.PARSER_SYSTEM": parser.PARSER_SYSTEM,
             "llm.SYSTEM_PREAMBLE": llm.SYSTEM_PREAMBLE}
    out = {k: sha256_text(v) for k, v in texts.items()}
    for name in ("planner.py", "parser.py", "verifier.py", "feasibility.py", "llm.py"):
        out[f"agent/{name}"] = sha256_file(config.CODE_DIR / "agent" / name)
    return out


def build(args=None):
    commit, dirty = git_state()
    cache = config.CREATIVE_CACHE
    req = config.CODE_DIR / "requirements.txt"
    return {
        "run_id": config.run_id(),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "finished_at": None,
        "git_commit": commit, "git_dirty": dirty,
        "python": sys.version.split()[0], "platform": platform.platform(),
        "argv": sys.argv[1:],
        "flags": {k: v for k, v in vars(args).items()} if args is not None else {},
        "workers": getattr(args, "workers", None),
        "offline": config.offline(),
        "chains": {n: [f"{p}:{m}" for p, m in config.chain(n)] for n in ("planner", "lite", "judge", "vision")},
        "providers_with_keys": sorted(p for p in config.PROVIDERS if config.provider_available(p)),
        "spend_cap_usd": config.SPEND_CAP_USD, "case_cap_usd": config.CASE_CAP_USD,
        "prompt_hashes": prompt_hashes(),
        "dataset_hashes": dataset_hashes(),
        "creative_cache_sha256": sha256_file(cache) if cache.is_file() else None,
        "requirements_sha256": sha256_file(req) if req.is_file() else None,
    }


def write(manifest, path=None):
    """Write the manifest (and a copy under code/.cache/manifests/<run_id>.json); never contains keys."""
    text = json.dumps(manifest, ensure_ascii=False, indent=1, default=str) + chr(10)
    for target in (path or MANIFEST, config.CACHE_DIR / "manifests" / f"{manifest['run_id']}.json"):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline=chr(10))


def finish(manifest, done, failed, path=None, degraded=0):
    manifest["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    manifest["cases_done"], manifest["cases_failed"], manifest["cases_degraded"] = done, failed, degraded
    write(manifest, path)
