"""Build code/evaluation/usage_report.md from the usage ledger for one run.

Usage: usage_report.py --run-id RUN [--requests N] [--ledger PATH] [--out PATH]
--run-id legacy selects ledger lines written before run ids existed; --run-id all selects every line.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import config  # noqa: E402


def load(ledger, run_id):
    rows = []
    with open(ledger, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            rid = r.get("run_id")
            if run_id == "all" or rid in run_id.split(",") or (run_id == "legacy" and rid is None):
                rows.append(r)
    return rows


def cost_of(r):
    if r.get("cost_usd") is not None:
        return r["cost_usd"]
    return config.call_cost(r["model"], r.get("input_tokens", 0), r.get("cached_tokens", 0), r.get("output_tokens", 0))


def summarize(rows):
    """Aggregate ledger rows per (provider, model) and overall."""
    per = {}
    for r in rows:
        k = (r.get("provider", "?"), r["model"])
        a = per.setdefault(k, {"calls": 0, "cache_hits": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0,
                               "fallbacks": 0})
        if r.get("cache_hit"):
            a["cache_hits"] += 1
            continue
        a["calls"] += 1
        a["input"] += r.get("input_tokens", 0)
        a["cached"] += r.get("cached_tokens", 0)
        a["output"] += r.get("output_tokens", 0)
        a["cost"] += cost_of(r)
        a["fallbacks"] += bool(r.get("fallback_used"))
    tot = {k: sum(v[k] for v in per.values()) for k in ("calls", "cache_hits", "input", "cached", "output", "cost", "fallbacks")}
    return per, tot


def table(per, tot):
    lines = ["| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for (prov, model), a in sorted(per.items()):
        lines.append(f"| {prov} | {model} | {a['calls']} | {a['cache_hits']} | {a['input']:,} | {a['cached']:,} | "
                     f"{a['output']:,} | {a['fallbacks']} | {a['cost']:.4f} |")
    lines.append(f"| **Total** | | {tot['calls']} | {tot['cache_hits']} | {tot['input']:,} | {tot['cached']:,} | "
                 f"{tot['output']:,} | {tot['fallbacks']} | {tot['cost']:.4f} |")
    return lines


def _manifest_line(manifest, run_id):
    if manifest and manifest.get("run_id") in run_id.split(","):
        line = (f"Reproducibility record: `code/run_manifest.json` (git commit `{str(manifest.get('git_commit'))[:10]}`, "
                f"started {manifest.get('started_at')}, finished {manifest.get('finished_at')}, workers "
                f"{manifest.get('workers')}, chains {manifest.get('chains')}).")
        for g in manifest.get("reruns") or []:
            line += f"\n- Rerun under `{g['run_id']}`: {', '.join(g['cases'])}. Reason: {g['reason']}."
        return line
    return f"Reproducibility record: `code/run_manifest.json` (no manifest was written for run id `{run_id}`)."


def build(rows, run_id, requests=None, manifest=None, degraded=None):
    main_rows = [r for r in rows if not str(r.get("purpose", "")).startswith("judge")]
    judge_rows = [r for r in rows if str(r.get("purpose", "")).startswith("judge")]
    n = requests or len({r.get("case_id") for r in main_rows if r.get("case_id")}) or 1
    per, tot = summarize(main_rows)
    all_tokens = tot["input"] + tot["output"]
    lines = ["# Token usage and cost", "",
             f"Run id: `{run_id}`. Requests in the run: {n}. Source: the usage ledger (`code/.cache/usage.jsonl`), one line "
             "per model call; cache hits are listed separately and cost nothing.",
             _manifest_line(manifest, run_id), "",
             "## Models used (agent run)", ""]
    lines += table(per, tot)
    lines += ["", "## Totals", "",
              f"- Model calls: {tot['calls']} (plus {tot['cache_hits']} served from the response cache)",
              f"- Tokens: input {tot['input']:,} (of which cached {tot['cached']:,}), output {tot['output']:,}, "
              f"total {all_tokens:,}",
              f"- Average tokens per request: {all_tokens / n:,.0f} (input {tot['input'] / n:,.0f}, output {tot['output'] / n:,.0f})",
              f"- Estimated total cost: ${tot['cost']:.4f}; per request: ${tot['cost'] / n:.5f}",
              f"- Fallback calls (a later model in the chain answered): {tot['fallbacks']}",
              ("- Degraded rows (the model step failed, the row is the rule-based plan): " + str(degraded)) if degraded is not None
              else "- Degraded rows: not counted (no traces folder given)",
              "- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` "
              "(USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).", ""]
    if judge_rows:
        jper, jtot = summarize(judge_rows)
        lines += ["## Judge usage (evaluator, reported separately)", ""] + table(jper, jtot)
        lines += ["", f"Judge cost: ${jtot['cost']:.4f}. Not included in the totals above.", ""]
    else:
        lines += ["## Judge usage", "", "No judge calls in this run.", ""]
    return "\n".join(lines)


def count_degraded(traces_dir, run_id):
    """Number of case traces marked path=degraded (for this run id; every run when run_id is 'all' or 'legacy')."""
    n = 0
    for p in Path(traces_dir).glob("case_*.json"):
        try:
            t = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if t.get("path") == "degraded" and (run_id in ("all", "legacy") or t.get("run_id") in run_id.split(",")):
            n += 1
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--requests", type=int, help="number of requests in the run (default: distinct case_ids)")
    ap.add_argument("--ledger", default=str(config.USAGE_LEDGER))
    ap.add_argument("--traces", default=str(config.TRACES_DIR), help="traces folder, used to count degraded rows")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "usage_report.md"))
    a = ap.parse_args(argv)
    rows = load(a.ledger, a.run_id)
    if not rows:
        print(f"no ledger lines for run id {a.run_id!r}")
        return 1
    mpath = config.CODE_DIR / "run_manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else None
    degraded = count_degraded(a.traces, a.run_id)
    Path(a.out).write_text(build(rows, a.run_id, a.requests, manifest, degraded) + chr(10), encoding="utf-8", newline=chr(10))
    print(f"{len(rows)} ledger lines, {degraded} degraded row(s) -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
