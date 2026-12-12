"""CLI entry point: reads requests, runs the agent per case (parallel workers), writes output.csv."""
import argparse
import csv
import json
import os
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from agent import config, evidence, llm, manifest, parser, planner, tools, writer

PRINT_LOCK = threading.Lock()
CASE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")   # becomes a file name: no separators or dots


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Campaign budget allocation agent")
    p.add_argument("--input", default=str(config.DEFAULT_INPUT), help="requests CSV")
    p.add_argument("--output", default=str(config.DEFAULT_OUTPUT), help="output CSV")
    p.add_argument("--cases", help="comma-separated case ids to run")
    p.add_argument("--limit", type=int, help="run only the first N cases")
    p.add_argument("--resume", action="store_true", help="reuse rows from existing traces")
    p.add_argument("--dry-run", action="store_true", help="build evidence packs only, make no model calls")
    p.add_argument("--workers", type=int, default=6, help="cases processed in parallel (default 6)")
    p.add_argument("--run-id", help="id stamped on the usage ledger (default: start time)")
    return p.parse_args(argv)


def read_case_ids(path, only=None, limit=None):
    with open(path, encoding="utf-8", newline="") as f:
        ids = [r["case_id"] for r in csv.DictReader(f)]
    bad = [c for c in ids if not CASE_ID.match(c)]
    if bad:
        raise SystemExit(f"unsafe case ids (letters, digits, _ and - only): {bad[:3]}")
    if only:
        wanted = [c.strip() for c in only.split(",") if c.strip()]
        missing = [c for c in wanted if c not in ids]
        if missing:
            raise SystemExit(f"unknown case ids: {missing}")
        ids = wanted
    return ids[:limit] if limit else ids


def atomic_write(path, text):
    """Write text to path through a temp file and os.replace, so a crash never leaves a half-written file."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline=chr(10))
    os.replace(tmp, path)


def resolve_run_id(args):
    """Run id for this process: explicit --run-id, else (with --resume) the id of the last run's manifest."""
    if args.run_id:
        return args.run_id
    if args.resume and manifest.MANIFEST.is_file():
        try:
            return json.loads(manifest.MANIFEST.read_text(encoding="utf-8")).get("run_id") or None
        except ValueError:
            return None
    return None


def trace_path(case_id):
    if not CASE_ID.match(case_id):
        raise ValueError(f"unsafe case id: {case_id!r}")
    return config.TRACES_DIR / f"{case_id}.json"


def save_trace(case_id, trace):
    """Write the per-case trace (one file per case, so workers never share a file); atomic replace."""
    config.TRACES_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write(trace_path(case_id), json.dumps(trace, ensure_ascii=False, indent=1, default=str) + chr(10))


def load_trace(case_id):
    p = trace_path(case_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


ASK_PROXY = re.compile(r"test|experiment|\barms?\b|a/b|edit|rewrite|change|creative|brief|timestamp|playback|segment|"
                       r"opening|benchmark|peer|diagnos|why |compar|lift|caused|claim|repeat|revise|follow-up", re.I)


def dry_run(ids):
    """Build packs only (no model calls); report pack sizes and the lite-path share."""
    sizes, code_ok, proxy_ok = [], 0, 0
    only_alloc = parser.ParsedQuestion(asks_for=["allocation"])
    for cid in ids:
        req = tools.get_request(cid)
        pack = evidence.build_evidence_pack(cid, sections=())
        sizes.append(evidence.pack_tokens(pack))
        ok, _ = planner.lite_decision(req, pack, only_alloc, planner.suggest_allocation(req, pack))
        code_ok += ok
        proxy_ok += ok and not ASK_PROXY.search(req["question"])
    print(f"dry run: {len(ids)} packs, tokens min={min(sizes)} median={int(statistics.median(sizes))} max={max(sizes)}")
    print(f"lite path: {code_ok}/{len(ids)} pass the code-side checks; about {proxy_ok}/{len(ids)} if asks_for were "
          f"allocation-only by a keyword proxy (the real share depends on the parser's asks_for)")
    return 0


def run_case(cid, args):
    """Plan one case and checkpoint its trace. Returns (case_id, row or None, trace)."""
    old = load_trace(cid) if args.resume else None
    if old and old.get("final_row"):
        return cid, old["final_row"], old
    trace = {"case_id": cid, "input": Path(args.input).name, "run_id": config.run_id(),
             "model_config": {n: [f"{p}:{m}" for p, m in config.chain(n)] for n in ("planner", "lite")}}
    t0 = time.time()
    row = None
    try:
        row = planner.plan_case(cid, trace)
    except llm.AuthError:
        raise                                           # a wrong key must stop the run, not fail case after case
    except (llm.LLMError, planner.PlanError) as e:      # includes OfflineError: a cache miss under OFFLINE=1
        trace["error"] = config.redact(str(e))[:300]
    except Exception as e:  # noqa: BLE001  one buggy case must not take the other cases down; --resume retries it
        trace["error"] = f"{type(e).__name__}: {config.redact(str(e))[:250]}"
        trace["crashed"] = True
    trace["seconds"] = round(time.time() - t0, 1)
    if row is None and (load_trace(cid) or {}).get("final_row"):
        # a failed retry must not overwrite a good checkpoint: keep the failure beside the cache instead
        failed = config.CACHE_DIR / "failed"
        failed.mkdir(parents=True, exist_ok=True)
        atomic_write(failed / f"{cid}.json", json.dumps(trace, default=str))
    else:
        save_trace(cid, trace)
    return cid, row, trace


def run(ids, args):
    rows, failures, fatal = {}, [], None
    stats = {"tokens": 0, "cost": 0.0, "done": 0}
    progress = config.CACHE_DIR / f"progress_{config.run_id()}.json"
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def checkpoint():
        atomic_write(progress, json.dumps({"run_id": config.run_id(), "done": sorted(rows), "failed": failures,
                                           "total": len(ids)}))

    record = manifest.build(args)
    manifest.write(record)
    ex = ThreadPoolExecutor(max_workers=max(1, args.workers))
    try:
        futures = {ex.submit(run_case, cid, args): cid for cid in ids}
        for fut in as_completed(futures):
            try:
                cid, row, trace = fut.result()
            except llm.AuthError as e:
                fatal = str(e)
                print(f"FATAL: {fatal}. Fix the key and rerun with --resume; stopping now.", flush=True)
                ex.shutdown(wait=False, cancel_futures=True)
                break
            with PRINT_LOCK:
                if row is not None:
                    rows[cid] = row
                else:
                    failures.append(cid)
                tok = trace.get("tokens", {})
                total = (tok.get("input") or 0) + (tok.get("output") or 0)
                stats["tokens"] += total
                stats["cost"] += tok.get("cost_usd") or 0
                stats["done"] += 1
                status = "FAILED " + trace["error"][:80] if row is None else "ok"
                n_alloc = len((row or {}).get("allocations_json", []))
                print(f"{cid}: {status} tokens={total} path={trace.get('path', '-')} allocs={n_alloc} "
                      f"{trace.get('seconds', 0)}s", flush=True)
                checkpoint()
    except KeyboardInterrupt:
        ex.shutdown(wait=False, cancel_futures=True)
        print("interrupted: writing the cases finished so far", flush=True)
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
        ordered = []
        cols = writer.header()
        for c in ids:
            if c not in rows:
                continue
            try:
                writer.format_row(rows[c], cols)           # refuses formula-looking cells before anything is written
            except writer.UnsafeCellError as e:
                failures.append(c)
                print(f"{c}: not written: {e}", flush=True)
                rows.pop(c)
                continue
            ordered.append(rows[c])
        if ordered:
            writer.write_csv(args.output, ordered)
        manifest.finish(record, len(rows), len(failures))
    if stats["done"]:
        print(f"cases run={stats['done']} failed={len(failures)} avg tokens/case={stats['tokens'] // stats['done']} "
              f"total tokens={stats['tokens']} cost=${stats['cost']:.4f} run_id={config.run_id()}")
        traces = [t for t in (load_trace(c) for c in ids) if t and "violations_initial" in t]
        if traces:
            print(f"paths: lite={sum(t['path'] == 'lite' for t in traces)} full={sum(t['path'] == 'full' for t in traces)}; "
                  f"violations before repair={sum(len(t['violations_initial']) for t in traces)} "
                  f"after repair={sum(len(t['violations_after_repair']) for t in traces)} "
                  f"final={sum(len(t['violations_final']) for t in traces)}; "
                  f"repair turns={sum(t['repair_used'] for t in traces)} fallbacks={sum(t['fallback_used'] for t in traces)} "
                  f"template tests={sum(t.get('template_test_used', False) for t in traces)} "
                  f"citations dropped={sum(len(t.get('citations_dropped', [])) for t in traces)}")
    print(f"wrote {len(rows)} rows to {args.output}")
    if fatal:
        return 2
    return 1 if failures else 0


def main(argv=None):
    args = parse_args(argv)
    rid = resolve_run_id(args)
    if rid:
        os.environ["RUN_ID"] = rid
        if args.resume and not args.run_id:
            print(f"resuming run id {rid}")
    ids = read_case_ids(args.input, args.cases, args.limit)
    if args.dry_run:
        return dry_run(ids)
    return run(ids, args)


if __name__ == "__main__":
    sys.exit(main())
