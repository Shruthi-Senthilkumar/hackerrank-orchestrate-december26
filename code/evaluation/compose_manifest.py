"""Compose code/run_manifest.json for the submitted output.csv when it came from one full run plus targeted reruns.

The record is built from the usage ledger and the per-case traces, not typed by hand: for each run id it lists when it
ran, its model calls, tokens and cost, and which cases' final rows it produced. The current code version, prompt and
dataset hashes and model chains come from agent.manifest.build(). The reasons for each rerun group are given on the
command line.

Usage: python code/evaluation/compose_manifest.py --run 5b-full --rerun "5b-full:case_1,case_2:why" ...
"""
import argparse
import csv
import json
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from agent import config, manifest  # noqa: E402


def ledger_runs(run_ids):
    out = {r: {"calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
               "first_call": None, "last_call": None} for r in run_ids}
    with open(config.USAGE_LEDGER, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            s = out.get(row.get("run_id"))
            if s is None:
                continue
            if row.get("cache_hit"):
                s["cache_hits"] += 1
                continue
            s["calls"] += 1
            s["input_tokens"] += row.get("input_tokens", 0)
            s["output_tokens"] += row.get("output_tokens", 0)
            s["cost_usd"] += row.get("cost_usd", 0.0)
            ts = row.get("ts")
            s["first_call"] = min(filter(None, [s["first_call"], ts]))
            s["last_call"] = max(filter(None, [s["last_call"], ts]))
    for s in out.values():
        s["cost_usd"] = round(s["cost_usd"], 4)
    return out


def main(argv=None):
    """Build run_manifest.json from the ledger, the traces and the --rerun groups given on the command line."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default=str(config.DEFAULT_INPUT))
    ap.add_argument("--run", required=True, help="run id of the full run")
    ap.add_argument("--rerun", action="append", default=[],
                    help="RUN_ID:case_a,case_b:reason (cases rerun under that run id and why)")
    ap.add_argument("--out", default=str(manifest.MANIFEST))
    a = ap.parse_args(argv)
    with open(a.input, encoding="utf-8", newline="") as f:
        ids = [r["case_id"] for r in csv.DictReader(f)]
    rerun_groups = []
    for spec in a.rerun:
        rid, cases, reason = spec.split(":", 2)
        rerun_groups.append({"run_id": rid, "cases": [c for c in cases.split(",") if c], "reason": reason})
    run_ids = [a.run] + sorted({g["run_id"] for g in rerun_groups} - {a.run})
    produced = {}
    for cid in ids:
        trace = json.loads((config.TRACES_DIR / f"{cid}.json").read_text(encoding="utf-8"))
        produced.setdefault(trace.get("run_id") or "unknown", []).append(cid)
    runs = ledger_runs(run_ids)
    for rid, s in runs.items():
        s["final_rows_from_this_run_id"] = len(produced.get(rid, []))
    record = manifest.build(None)
    record.update({
        "run_id": a.run,
        "kind": "submission record: one full run plus targeted reruns",
        "started_at": runs[a.run]["first_call"], "finished_at": max(filter(None, (s["last_call"] for s in runs.values()))),
        "argv": None, "flags": None, "workers": 6,
        "cases_total": len(ids), "cases_in_output": sum(len(v) for v in produced.values()),
        "runs": runs, "reruns": rerun_groups,
        "totals": {k: round(sum(s[k] for s in runs.values()), 4)
                   for k in ("calls", "cache_hits", "input_tokens", "output_tokens", "cost_usd")},
        "note": "Reruns of the same case under the same run id replace that case's trace. Calls from the replaced "
                "attempts are kept in the ledger and counted above.",
    })
    unknown = sorted(set(produced) - set(run_ids))
    if unknown:
        record["traces_from_other_run_ids"] = {r: produced[r] for r in unknown}
    manifest.write(record, Path(a.out))
    print(f"wrote {a.out}: runs {run_ids}, totals {record['totals']}, other run ids in traces: {unknown}")


if __name__ == "__main__":
    main()
