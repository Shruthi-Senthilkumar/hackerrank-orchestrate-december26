"""Independent audit of output.csv: no agent code, only the SQLite files and the CSVs.

For every case it re-checks:
- budget: total allocation <= budget_usd, and unallocated_budget_usd = budget - allocations (within $0.01)
- scopes: every funded scope belongs to the case and is eligible; spend per scope <= the scope's max_spend_usd
- ad limits: for each funded (scope, ad), the latest limit reported by as_of: allocation <= max_spend_usd, and no
  spend where remaining_capacity is 0
- citations: every evidence_refs source id exists, was published (or delivered) by as_of, and belongs to the case's
  scopes or to a shared peer scope (case_id null)
Results go to the "Independent audit" section of evaluation.md.
Usage: python code/evaluation/independent_audit.py [--output output.csv] [--requests ...] [--dataset DIR] [--report ...]
"""
import argparse
import csv
import json
import math
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
sys.path.insert(0, str(HERE))
import report_sections  # noqa: E402  (sibling module, no agent imports)

DBS = ("case_scopes", "ad_limits", "ads", "delivery_report", "outcome_reports", "secondary_reports", "ab_tests",
       "video_segment_metrics")
REPORTS = {"outcome-report_": ("outcome_reports", "report_id"), "secondary-report_": ("secondary_reports", "report_id"),
           "ab-test_": ("ab_tests", "comparison_id"), "ad-limit_": ("ad_limits", "limit_id"),
           "video-segment_": ("video_segment_metrics", "segment_report_id")}


class Data:
    """Read-only connections (mode=ro) and parameterised queries only."""

    def __init__(self, dataset):
        self.cons = {}
        for name in DBS:
            path = (Path(dataset) / f"{name}.sqlite").resolve()
            con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            self.cons[name] = con

    def q(self, name, sql, args=()):
        return [dict(r) for r in self.cons[name].execute(sql, args).fetchall()]

    def scope_case(self, scope_id):
        r = self.q("case_scopes", "select case_id from case_scopes where scope_id=?", (scope_id,))
        return r[0]["case_id"] if r else "missing"


def citation_problem(data, sid, req, scopes):
    """Problem text for one cited source id, or None when it exists, is in reach of the case and was out by as_of."""
    as_of = req["as_of"]

    def in_reach(scope_id):
        return scope_id in scopes or data.scope_case(scope_id) is None      # case scope or shared peer scope

    if sid in (req["case_id"], req["campaign_id"]):
        return None
    if sid.startswith("scope_"):
        return None if in_reach(sid) else "scope belongs to another case"
    if sid.startswith("delivery_"):
        d = data.q("delivery_report", "select scope_id, delivery_date from delivery_report where delivery_id=?", (sid,))
        if not d:
            return "unknown id"
        if not in_reach(d[0]["scope_id"]):
            return "delivery in another case's scope"
        return "delivered after as_of" if d[0]["delivery_date"] > as_of else None
    for prefix, (name, key) in REPORTS.items():
        if sid.startswith(prefix):
            rows = data.q(name, f"select * from {name} where {key}=?", (sid,))
            if not rows:
                return "unknown id"
            if max(r["reported_on"] for r in rows) > as_of:
                return "published after as_of"
            if name == "ad_limits":
                return None if in_reach(rows[0]["scope_id"]) else "limit for another case's scope"
            dids = [r["delivery_id"] for r in rows if r.get("delivery_id")]
            if dids:
                ds = data.q("delivery_report", f"select scope_id from delivery_report where delivery_id in "
                            f"({','.join('?' * len(dids))})", tuple(dids))
                if not any(in_reach(x["scope_id"]) for x in ds):
                    return "deliveries in another case's scopes"
            return None
    if sid.startswith("ad_"):
        return None if data.q("ads", "select 1 from ads where ad_id=?", (sid,)) else "unknown id"
    return "unknown id kind"


def audit(output, requests, dataset):
    """Re-check every row of `output`; returns (cases, {check: items checked}, [(case_id, check, detail)])."""
    data = Data(dataset)
    with open(requests, encoding="utf-8", newline="") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}
    with open(output, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    checks = {k: 0 for k in ("budget", "unallocated", "scope_in_case", "scope_eligible", "scope_max_spend",
                             "ad_max_spend", "ad_capacity", "citations")}
    viol = []
    for row in rows:
        cid = row["case_id"]
        req = reqs[cid]
        budget, as_of = float(req["budget_usd"]), req["as_of"]
        allocs = json.loads(row["allocations_json"])
        spent = sum(float(a["allocation_usd"]) for a in allocs)
        checks["budget"] += 1
        if spent > budget + 1e-9:
            viol.append((cid, "budget", f"allocated {spent} > budget {budget}"))
        checks["unallocated"] += 1
        if not math.isclose(float(row["unallocated_budget_usd"]), budget - spent, abs_tol=0.01):
            viol.append((cid, "unallocated", f"{row['unallocated_budget_usd']} != {budget - spent}"))
        scopes = {s["scope_id"]: s for s in data.q("case_scopes", "select * from case_scopes where case_id=?", (cid,))}
        per_scope = {}
        for a in allocs:
            sid, ad, usd = a["scope"]["scope_id"], a["ad_variant_id"], float(a["allocation_usd"])
            checks["scope_in_case"] += 1
            if sid not in scopes:
                viol.append((cid, "scope_in_case", sid))
                continue
            checks["scope_eligible"] += 1
            if not scopes[sid]["eligible"]:
                viol.append((cid, "scope_eligible", sid))
            per_scope[sid] = per_scope.get(sid, 0.0) + usd
            lim = data.q("ad_limits", "select * from ad_limits where scope_id=? and ad_id=? and reported_on<=? "
                         "order by effective_on desc, reported_on desc, limit_id desc limit 1", (sid, ad, as_of))
            if lim:
                checks["ad_max_spend"] += 1
                if lim[0]["max_spend_usd"] is not None and usd > lim[0]["max_spend_usd"] + 1e-9:
                    viol.append((cid, "ad_max_spend", f"{ad}@{sid} {usd} > {lim[0]['max_spend_usd']}"))
                if lim[0]["remaining_capacity"] is not None:
                    checks["ad_capacity"] += 1
                    if lim[0]["remaining_capacity"] == 0 and usd > 0:
                        viol.append((cid, "ad_capacity", f"{ad}@{sid} funded with no remaining capacity"))
        for sid, usd in per_scope.items():
            checks["scope_max_spend"] += 1
            cap = scopes[sid]["max_spend_usd"]
            if cap is not None and usd > cap + 1e-9:
                viol.append((cid, "scope_max_spend", f"{sid} {usd} > {cap}"))
        for e in json.loads(row["evidence_refs_json"]):
            checks["citations"] += 1
            p = citation_problem(data, str(e.get("source_id")), req, scopes)
            if p:
                viol.append((cid, "citations", f"{e.get('source_id')}: {p}"))
    return len(rows), checks, viol


def section(n, checks, viol):
    """Markdown for the 'Independent audit' section of evaluation.md."""
    lines = ["## Independent audit", "",
             f"`code/evaluation/independent_audit.py` re-checks `output.csv` against the SQLite files and the request "
             f"CSV without importing any agent code. Cases: {n}. Violations: {len(viol)}.", "",
             "| Check | Items checked | Violations |", "| --- | --- | --- |"]
    for k, c in checks.items():
        lines.append(f"| {k} | {c} | {sum(1 for v in viol if v[1] == k)} |")
    if viol:
        lines += ["", "Violations:"] + [f"- `{c}` {k}: {d}" for c, k, d in viol[:50]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=str(ROOT / "output.csv"))
    ap.add_argument("--requests", default=None)
    ap.add_argument("--dataset", default=os.environ.get("DATASET_DIR") or str(ROOT / "dataset"))
    ap.add_argument("--report", default=str(HERE / "evaluation.md"))
    a = ap.parse_args(argv)
    requests = a.requests or str(Path(a.dataset) / "marketing_requests.csv")
    n, checks, viol = audit(a.output, requests, a.dataset)
    report_sections.write_section(a.report, "Independent audit", section(n, checks, viol))
    print(f"independent audit: {n} cases, {sum(checks.values())} checks, {len(viol)} violation(s) -> {a.report}")
    return 1 if viol else 0


if __name__ == "__main__":
    sys.exit(main())
