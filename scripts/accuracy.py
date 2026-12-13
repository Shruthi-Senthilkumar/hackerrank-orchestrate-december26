"""Field-level accuracy of a sample-run output against dataset/sample_output.csv.

Usage: accuracy.py OURS.csv [--label NAME] [--json OUT.json]
Fields scored per case (1 = match, 0 = mismatch, None = not applicable):
  alloc_exact     same (ad, scope, amount) set
  alloc_1pct      same (ad, scope) pairs, every amount within 1%
  unallocated     unallocated_budget_usd equal (within $0.01)
  metric_values   every reference metric row (ad, scope) present with the same primary and secondary value
  secondary_status every reference row has the same secondary status and meets_limit
  comparisons     same list of comparison statuses (analyzed / proposed), in any order
  creative        creative recommendations present exactly when the reference has them
  test_fields     for a reference proposed test with priced fields: same estimated cost, available, fits_budget
  citations       every cited source exists for the case and was available at as_of (scripts/audit_output.py rules)
Question type comes from the case trace (parsed.question_type) of the run being scored.
"""
import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "code"))
sys.stdout.reconfigure(encoding="utf-8")
from audit_output import check_source  # noqa: E402
from agent import db  # noqa: E402

FIELDS = ["alloc_exact", "alloc_1pct", "unallocated", "metric_values", "secondary_status", "comparisons", "creative",
          "test_fields", "citations"]


def load(path):
    with open(path, encoding="utf-8", newline="") as f:
        return {r["case_id"]: {k: (json.loads(v) if k.endswith("_json") else v) for k, v in r.items()}
                for r in csv.DictReader(f)}


def allocs(r):
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): float(a["allocation_usd"]) for a in r["allocations_json"]}


def metrics(r):
    return {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in r["decision_metrics_json"]}


def priced(r):
    return sorted((c.get("estimated_cost_usd"), c.get("available_for_test_usd"), c.get("fits_budget"))
                  for c in r["comparisons_json"] if c.get("status") == "proposed" and "fits_budget" in c)


def score_case(ours, ref, req):
    out, why = {}, {}
    a, b = allocs(ours), allocs(ref)
    out["alloc_exact"] = int(a == b)
    out["alloc_1pct"] = int(set(a) == set(b) and all(math.isclose(a[k], b[k], rel_tol=0.01, abs_tol=0.01) for k in b))
    if not out["alloc_exact"]:
        why["alloc_exact"] = (a, b)
    out["unallocated"] = int(abs(float(ours["unallocated_budget_usd"]) - float(ref["unallocated_budget_usd"])) <= 0.01)
    if not out["unallocated"]:
        why["unallocated"] = (ours["unallocated_budget_usd"], ref["unallocated_budget_usd"])
    mo, mr = metrics(ours), metrics(ref)
    bad_v = [k for k, m in mr.items() if k not in mo or mo[k]["primary"]["value"] != m["primary"]["value"]
             or mo[k]["secondary"]["value"] != m["secondary"]["value"]]
    bad_s = [k for k, m in mr.items() if k not in mo or mo[k]["secondary"].get("status") != m["secondary"].get("status")
             or mo[k]["secondary"].get("meets_limit") != m["secondary"].get("meets_limit")]
    out["metric_values"], out["secondary_status"] = (int(not bad_v) if mr else None), (int(not bad_s) if mr else None)
    if bad_v:
        k = bad_v[0]
        why["metric_values"] = (k, (mo[k]["primary"]["value"], mo[k]["secondary"]["value"]) if k in mo else "missing row",
                                (mr[k]["primary"]["value"], mr[k]["secondary"]["value"]))
    if bad_s:
        k = bad_s[0]
        why["secondary_status"] = (k, (mo[k]["secondary"].get("status"), mo[k]["secondary"].get("meets_limit"))
                                   if k in mo else "missing row",
                                   (mr[k]["secondary"].get("status"), mr[k]["secondary"].get("meets_limit")))
    co = Counter(c.get("status") for c in ours["comparisons_json"])
    cr = Counter(c.get("status") for c in ref["comparisons_json"])
    out["comparisons"] = int(co == cr)
    if co != cr:
        why["comparisons"] = (dict(co), dict(cr))
    out["creative"] = int(bool(ours["creative_recommendations_json"]) == bool(ref["creative_recommendations_json"]))
    if not out["creative"]:
        why["creative"] = (len(ours["creative_recommendations_json"]), len(ref["creative_recommendations_json"]))
    pr = priced(ref)
    out["test_fields"] = (int(priced(ours) == pr) if pr else None)
    if pr and priced(ours) != pr:
        why["test_fields"] = (priced(ours), pr)
    scopes = {s["scope_id"]: s for s in db.query("case_scopes", "select * from case_scopes where case_id=?",
                                                 (req["case_id"],))}
    bad_c = [(e["source_id"], p) for e in ours["evidence_refs_json"]
             for p in [check_source(str(e.get("source_id")), req, scopes)] if p]
    out["citations"] = int(not bad_c)
    if bad_c:
        why["citations"] = (bad_c[:3], None)
    return out, why


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ours")
    ap.add_argument("--label", default="run")
    ap.add_argument("--json")
    ap.add_argument("--exclude", default="", help="comma-separated case ids left out of the totals")
    ap.add_argument("--traces", default=str(ROOT / "code" / "traces"))
    a = ap.parse_args(argv)
    ours, ref = load(a.ours), load(ROOT / "dataset" / "sample_output.csv")
    with open(ROOT / "dataset" / "sample_marketing_requests.csv", encoding="utf-8", newline="") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}
    cases = {}
    skip = {c for c in a.exclude.split(",") if c}
    for cid in ref:
        if cid not in ours or cid in skip:
            continue
        qt = json.loads((Path(a.traces) / f"{cid}.json").read_text(encoding="utf-8")).get("parsed", {}).get(
            "question_type", "unknown")
        s, why = score_case(ours[cid], ref[cid], reqs[cid])
        cases[cid] = {"type": qt, "scores": s, "why": {k: [str(x) for x in v] for k, v in why.items()}}
    tot = {f: [c["scores"][f] for c in cases.values() if c["scores"][f] is not None] for f in FIELDS}
    print(f"{a.label}: {len(cases)} cases")
    for f in FIELDS:
        v = tot[f]
        print(f"  {f:17} {sum(v)}/{len(v)} = {100 * sum(v) / len(v):.1f}%" if v else f"  {f:17} n/a")
    allv = [x for v in tot.values() for x in v]
    print(f"  overall (all scored fields) {sum(allv)}/{len(allv)} = {100 * sum(allv) / len(allv):.1f}%")
    if a.json:
        Path(a.json).write_text(json.dumps(cases, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
