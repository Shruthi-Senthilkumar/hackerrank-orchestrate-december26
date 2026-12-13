"""Phase 8 audit of output.csv, independent of the agent's own verifier: structure, budget, eligibility, caps,
ad limits, and that every cited source id exists for the case and was available at as_of. Prints counts and case ids."""
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.stdout.reconfigure(encoding="utf-8")
from agent import db  # noqa: E402  (read-only, parameterised)

COLS = ["allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
        "evidence_refs_json"]


def one(name, sql, args):
    rows = db.query(name, sql, args)
    return rows[0] if rows else None


def _shared(scope_id):
    """A scope with no case_id is a shared peer market (benchmark data), visible to any case that has peers there."""
    r = one("case_scopes", "select case_id from case_scopes where scope_id=?", (scope_id,))
    return r is not None and r["case_id"] is None


def check_source(sid, req, scopes):
    """Return a problem string or None for one cited source id."""
    as_of = req["as_of"]
    if sid == req["case_id"] or sid == req["campaign_id"]:
        return None
    if sid.startswith("scope_"):
        return None if sid in scopes or _shared(sid) else "scope not in case"
    if sid.startswith("delivery_"):
        d = one("delivery_report", "select scope_id, delivery_date from delivery_report where delivery_id=?", (sid,))
        if not d:
            return "missing"
        if d["scope_id"] not in scopes and not _shared(d["scope_id"]):
            return "delivery outside case scopes"
        return "delivered after as_of" if d["delivery_date"] > as_of else None
    table = {"outcome-report_": ("outcome_reports", "report_id"), "secondary-report_": ("secondary_reports", "report_id"),
             "ab-test_": ("ab_tests", "comparison_id"), "ad-limit_": ("ad_limits", "limit_id"),
             "video-segment_": ("video_segment_metrics", "segment_report_id")}
    for prefix, (name, key) in table.items():
        if sid.startswith(prefix):
            rows = db.query(name, f"select * from {name} where {key}=?", (sid,))
            if not rows:
                return "missing"
            if max(r["reported_on"] for r in rows) > as_of:
                return "reported after as_of"
            dids = [r["delivery_id"] for r in rows if r.get("delivery_id")]
            if dids:
                ds = db.query("delivery_report", f"select scope_id from delivery_report where delivery_id in "
                              f"({','.join('?' * len(dids))})", tuple(dids))
                if not any(x["scope_id"] in scopes or _shared(x["scope_id"]) for x in ds):
                    return "deliveries outside case scopes"
            if name == "ad_limits" and rows[0]["scope_id"] not in scopes:
                return "limit outside case scopes"
            return None
    if sid.startswith("ad_"):
        return None if one("ads", "select ad_id from ads where ad_id=?", (sid,)) else "missing"
    return "unknown id kind"


def main(path=ROOT / "output.csv"):
    raw = Path(path).read_bytes()
    print("UTF-8 ok:", bool(raw.decode("utf-8")), "| CRLF present:", b"\r\n" in raw)
    header = next(csv.reader(open(ROOT / "dataset" / "output.csv", encoding="utf-8")))
    rows = list(csv.DictReader(open(path, encoding="utf-8", newline="")))
    reqs = list(csv.DictReader(open(ROOT / "dataset" / "marketing_requests.csv", encoding="utf-8", newline="")))
    print("header identical:", list(rows[0].keys()) == header, "| rows:", len(rows),
          "| ids in order:", [r["case_id"] for r in rows] == [q["case_id"] for q in reqs])
    issues = {k: [] for k in ("json", "empty", "nan_none", "budget", "unalloc", "ineligible", "scope_cap",
                              "ad_limit", "source")}
    src_total = 0
    for row, req in zip(rows, reqs):
        cid, budget, as_of = row["case_id"], float(req["budget_usd"]), req["as_of"]
        for k, v in row.items():
            if k != "rationale" and k not in COLS and v.strip() == "" and k != "unallocated_budget_usd":
                issues["empty"].append((cid, k))
            if v.strip() in ("NaN", "nan", "None", "null", "") and k in ("case_id", "unallocated_budget_usd", "rationale"):
                issues["nan_none"].append((cid, k))
            if any(t in v for t in ('"NaN"', "NaN,", ": NaN", '"None"')):
                issues["nan_none"].append((cid, k))
        try:
            j = {c: json.loads(row[c]) for c in COLS}
            assert all(isinstance(j[c], list) and all(isinstance(o, dict) for o in j[c]) for c in COLS)
        except Exception as e:  # noqa: BLE001
            issues["json"].append((cid, str(e)[:60]))
            continue
        allocs = j["allocations_json"]
        spent = sum(a["allocation_usd"] for a in allocs)
        if spent > budget + 1e-9:
            issues["budget"].append(cid)
        if not math.isclose(float(row["unallocated_budget_usd"]), budget - spent, abs_tol=0.005):
            issues["unalloc"].append(cid)
        scopes = {s["scope_id"]: s for s in db.query("case_scopes", "select * from case_scopes where case_id=?", (cid,))}
        per_scope = {}
        for a in allocs:
            sid, ad, usd = a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"]
            s = scopes.get(sid)
            if not s or not s["eligible"]:
                issues["ineligible"].append((cid, sid))
                continue
            per_scope[sid] = per_scope.get(sid, 0) + usd
            lim = db.query("ad_limits", "select * from ad_limits where scope_id=? and ad_id=? and reported_on<=? "
                           "order by reported_on desc, limit_id desc limit 1", (sid, ad, as_of))
            if lim and lim[0]["max_spend_usd"] is not None and usd > lim[0]["max_spend_usd"] + 1e-9:
                issues["ad_limit"].append((cid, ad, sid, usd, lim[0]["max_spend_usd"]))
        for sid, usd in per_scope.items():
            cap = scopes[sid]["max_spend_usd"]
            if cap is not None and usd > cap + 1e-9:
                issues["scope_cap"].append((cid, sid, usd, cap))
        for e in j["evidence_refs_json"]:
            src_total += 1
            p = check_source(str(e.get("source_id")), req, scopes)
            if p:
                issues["source"].append((cid, e.get("source_id"), p))
    print("cited source ids checked:", src_total)
    for k, v in issues.items():
        print(f"{k}: {len(v)}", v[:8] if v else "", sorted({x[0] if isinstance(x, tuple) else x for x in v}) if v else "")


if __name__ == "__main__":
    main(*sys.argv[1:])
