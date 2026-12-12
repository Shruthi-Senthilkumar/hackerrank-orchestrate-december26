"""CLI entry point: reads requests, runs the agent per case, writes output.csv."""
import argparse
import csv
import json
import re
import statistics
import sys
import time
from pathlib import Path

from agent import config, evidence, llm, parser, planner, tools, writer


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Campaign budget allocation agent")
    p.add_argument("--input", default=str(config.DEFAULT_INPUT), help="requests CSV")
    p.add_argument("--output", default=str(config.DEFAULT_OUTPUT), help="output CSV")
    p.add_argument("--cases", help="comma-separated case ids to run")
    p.add_argument("--limit", type=int, help="run only the first N cases")
    p.add_argument("--resume", action="store_true", help="reuse rows from existing traces")
    p.add_argument("--dry-run", action="store_true", help="build evidence packs only, make no model calls")
    return p.parse_args(argv)


def read_case_ids(path, only=None, limit=None):
    with open(path, encoding="utf-8", newline="") as f:
        ids = [r["case_id"] for r in csv.DictReader(f)]
    if only:
        wanted = [c.strip() for c in only.split(",") if c.strip()]
        missing = [c for c in wanted if c not in ids]
        if missing:
            raise SystemExit(f"unknown case ids: {missing}")
        ids = wanted
    return ids[:limit] if limit else ids


def trace_path(case_id):
    return config.TRACES_DIR / f"{case_id}.json"


def save_trace(case_id, trace):
    config.TRACES_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(trace, ensure_ascii=False, indent=1, default=str) + "\n"
    trace_path(case_id).write_text(text, encoding="utf-8", newline="\n")


def load_trace(case_id):
    p = trace_path(case_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


ASK_PROXY = re.compile(r"test|experiment|arms?|a/b|edit|rewrite|change|creative|brief|timestamp|playback|segment|"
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


def run(ids, args):
    rows, failures, tokens = [], [], []
    try:
        for cid in ids:
            old = load_trace(cid) if args.resume else None
            if old and old.get("final_row"):
                rows.append(old["final_row"])
                continue
            trace = {"case_id": cid, "input": Path(args.input).name,
                     "model_config": {"reasoning": config.REASONING_MODEL, "fallbacks": config.FALLBACK_MODELS}}
            t0 = time.time()
            try:
                rows.append(planner.plan_case(cid, trace))
            except (llm.LLMError, planner.PlanError) as e:
                trace["error"] = str(e)[:300]
                failures.append(cid)
            trace["seconds"] = round(time.time() - t0, 1)
            save_trace(cid, trace)
            tok = trace.get("tokens", {})
            total = (tok.get("input") or 0) + (tok.get("output") or 0)
            tokens.append(total)
            status = "FAILED " + trace["error"][:80] if cid in failures else "ok"
            n_alloc = len(trace.get("final_row", {}).get("allocations_json", []))
            print(f"{cid}: {status} tokens={total} allocs={n_alloc} {trace['seconds']}s", flush=True)
    finally:
        if rows:
            writer.write_csv(args.output, rows)
    if tokens:
        print(f"cases run={len(tokens)} failed={len(failures)} avg tokens/case={sum(tokens) // len(tokens)} "
              f"total tokens={sum(tokens)}")
        stats = [t for t in (load_trace(c) for c in ids) if t and "violations_initial" in t]
        if stats:
            print(f"paths: lite={sum(t['path'] == 'lite' for t in stats)} full={sum(t['path'] == 'full' for t in stats)}; "
                  f"violations before repair={sum(len(t['violations_initial']) for t in stats)} "
                  f"after repair={sum(len(t['violations_after_repair']) for t in stats)} "
                  f"final={sum(len(t['violations_final']) for t in stats)}; "
                  f"repair turns={sum(t['repair_used'] for t in stats)} fallbacks={sum(t['fallback_used'] for t in stats)}")
    print(f"wrote {len(rows)} rows to {args.output}")
    return 1 if failures else 0


def main(argv=None):
    args = parse_args(argv)
    ids = read_case_ids(args.input, args.cases, args.limit)
    if args.dry_run:
        return dry_run(ids)
    return run(ids, args)


if __name__ == "__main__":
    sys.exit(main())
