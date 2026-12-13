"""Independent recompute of every funded row in output.csv, straight from the SQLite files with its own SQL.

Imports nothing from code/agent. For each funded (ad, scope):
- deliveries: delivery_report rows for that ad and scope delivered by as_of
- outcomes: per delivery, the latest outcome report for the request's success event published by as_of; a null count
  means pending, and a count whose settle date is after as_of is a partial window (not confirmed)
- spend and outcomes summed; primary = cost per outcome (spend / outcomes), outcomes (max_confirmed_outcomes), or net
  value: outcomes x (outcome_value - incentive) - spend when the request gives an outcome value, or the projection
  under signed contribution terms (latest note in ad_limits by as_of) when the row is `projected`; net value from unit
  values stated only in the question text is not recomputed (counted as "not recomputable")
- secondary: per delivery the latest report of the request's metric by as_of; rate = 100 x sum(numerators) /
  sum(denominators) when every part is settled; meets_limit from the request's operator and limit
Rounding: Python round(x, 2), as the worked samples do. Writes the "Independent recompute" section of evaluation.md.
Usage: python code/evaluation/recompute_check.py [--output output.csv] [--dataset DIR] [--report PATH]
"""
import argparse
import csv
import json
import math
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import report_sections  # noqa: E402

CONTRIB = re.compile(r"contribution (?:is |of )?\$\s?([0-9]+(?:\.[0-9]+)?) per qualifying", re.IGNORECASE)


def _con(dataset, name):
    con = sqlite3.connect(f"{(Path(dataset) / f'{name}.sqlite').resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _num(v):
    return None if v in (None, "") else float(v)


def _latest(rows):
    """Latest report per delivery by (reported_on, report_id)."""
    best = {}
    for r in rows:
        cur = best.get(r["delivery_id"])
        if cur is None or (r["reported_on"], r["report_id"]) > (cur["reported_on"], cur["report_id"]):
            best[r["delivery_id"]] = r
    return best


def recompute_row(db, req, ad, scope):
    """Recomputed {spend, outcomes, primary, secondary, meets_limit, note} for one funded row."""
    as_of = req["as_of"]
    dels = [dict(r) for r in db["delivery_report"].execute(
        "select delivery_id, spend_usd from delivery_report where ad_id=? and scope_id=? and delivery_date<=?",
        (ad, scope, as_of))]
    dids = [d["delivery_id"] for d in dels]
    if not dids:
        return {"note": "no deliveries by as_of"}
    marks = ",".join("?" * len(dids))
    spend = round(sum(d["spend_usd"] or 0 for d in dels), 2)
    orows = _latest([dict(r) for r in db["outcome_reports"].execute(
        f"select report_id, delivery_id, count, reported_on, settles_on from outcome_reports "
        f"where event=? and reported_on<=? and delivery_id in ({marks})", (req["success_event"], as_of, *dids))])
    settled = all(d in orows and orows[d]["count"] is not None
                  and not (orows[d]["settles_on"] and orows[d]["settles_on"] > as_of) for d in dids)
    outcomes = sum(orows[d]["count"] for d in dids) if settled else None
    srows = _latest([dict(r) for r in db["secondary_reports"].execute(
        f"select report_id, delivery_id, numerator, denominator, reported_on, settles_on from secondary_reports "
        f"where metric=? and reported_on<=? and delivery_id in ({marks})", (req["secondary_metric"], as_of, *dids))])
    s_ok = all(d in srows and srows[d]["numerator"] is not None and srows[d]["denominator"]
               and not (srows[d]["settles_on"] and srows[d]["settles_on"] > as_of) for d in dids)
    rate = None
    if s_ok:
        den = sum(srows[d]["denominator"] for d in dids)
        rate = round(100.0 * sum(srows[d]["numerator"] for d in dids) / den, 2) if den else None
    op, lim = req["secondary_operator"], _num(req["secondary_limit_pct"])
    meets = None if rate is None or lim is None else {"<=": rate <= lim, ">=": rate >= lim, "<": rate < lim,
                                                      ">": rate > lim}[op]
    obj, note, primary = req["objective"], "", None
    if obj == "cost_per_outcome":
        primary = round(spend / outcomes, 2) if outcomes else None
    elif obj == "max_confirmed_outcomes":
        primary = outcomes
    else:
        budget, inc, uv = _num(req["budget_usd"]), _num(req["incentive_cost_usd"]) or 0.0, _num(req["outcome_value_usd"])
        terms = None
        for r in db["ad_limits"].execute("select reason from ad_limits where scope_id=? and ad_id=? and reported_on<=? "
                                         "and effective_on<=? order by effective_on, reported_on, limit_id",
                                         (scope, ad, as_of, as_of)):
            m = CONTRIB.search(r["reason"] or "")
            if m and "not approved" not in (r["reason"] or "").lower():
                terms = float(m.group(1))
        if uv is not None and outcomes is not None:
            primary = round(outcomes * (uv - inc) - spend, 2)
        elif terms is not None and outcomes and spend:
            n = math.floor(budget * outcomes / spend + 1e-9)
            primary = round(n * (terms - inc) - budget, 2)
            note = "projected"
        else:
            note = "not recomputable (unit value only in the question text)"
    return {"spend": spend, "outcomes": outcomes, "primary": primary, "secondary": rate, "meets_limit": meets,
            "note": note}


def run(output, requests, dataset):
    db = {n: _con(dataset, n) for n in ("delivery_report", "outcome_reports", "secondary_reports", "ad_limits")}
    with open(requests, encoding="utf-8", newline="") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}
    checked, skipped, mism = 0, [], []
    with open(output, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            req = reqs[row["case_id"]]
            metrics = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in json.loads(row["decision_metrics_json"])}
            for a in json.loads(row["allocations_json"]):
                key = (a["ad_variant_id"], a["scope"]["scope_id"])
                got = recompute_row(db, req, *key)
                m = metrics.get(key)
                if m is None:
                    mism.append((row["case_id"], key, "no metric row for the funded pair", "", ""))
                    continue
                if got.get("note", "").startswith("not recomputable") or got.get("note") == "no deliveries by as_of":
                    skipped.append((row["case_id"], key, got["note"]))
                    continue
                checked += 1
                pairs = [("spend", m.get("spend_usd", ...), got["spend"]),
                         ("outcomes", m.get("qualifying_outcomes", ...), got["outcomes"]),
                         ("primary", m["primary"]["value"], got["primary"]), ("secondary", m["secondary"]["value"], got["secondary"]),
                         ("meets_limit", m["secondary"].get("meets_limit", ...), got["meets_limit"])]
                for name, ours, theirs in pairs:
                    if ours is not ... and ours != theirs:          # a field the row does not report is not compared
                        mism.append((row["case_id"], key, name, ours, theirs))
    return checked, skipped, mism


def section(checked, skipped, mism):
    lines = ["## Independent recompute", "",
             "`code/evaluation/recompute_check.py` recomputes spend, qualifying outcomes, the primary metric, the "
             "secondary rate and the limit check for every funded row. It uses its own SQL against the SQLite files and "
             "imports no agent code.", "",
             f"Funded rows recomputed: {checked}. Not recomputable: {len(skipped)} (net value from unit values given only "
             f"in the question text). Mismatches: {len(mism)}."]
    if skipped:
        lines.append("Not recomputable: " + ", ".join(sorted({c for c, _, _ in skipped})) + ".")
    if mism:
        lines += ["", "| Case | Row | Field | Output | Recomputed |", "| --- | --- | --- | --- | --- |"]
        lines += [f"| {c} | {k[0]}@{k[1]} | {f} | {o} | {t} |" for c, k, f, o, t in mism[:50]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    """Recompute, write the evaluation.md section, and exit 1 if any mismatch is found."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=str(ROOT / "output.csv"))
    ap.add_argument("--dataset", default=os.environ.get("DATASET_DIR") or str(ROOT / "dataset"))
    ap.add_argument("--requests", default=None)
    ap.add_argument("--report", default=str(HERE / "evaluation.md"))
    a = ap.parse_args(argv)
    checked, skipped, mism = run(a.output, a.requests or str(Path(a.dataset) / "marketing_requests.csv"), a.dataset)
    report_sections.write_section(a.report, "Independent recompute", section(checked, skipped, mism))
    print(f"independent recompute: {checked} funded rows, {len(skipped)} not recomputable, {len(mism)} mismatch(es) -> {a.report}")
    for m in mism[:15]:
        print("  MISMATCH", m)
    return 1 if mism else 0


if __name__ == "__main__":
    sys.exit(main())
