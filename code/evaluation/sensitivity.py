"""Sensitivity of the funded rows to a +/-10% move in the primary metric, from the agent traces (no model calls,
no agent imports).

A funded row (ad, scope) "would change" when an unfunded competitor in the same scope (an eligible scope, the
secondary limit met, a confirmed primary value) would overtake it after the move:
- one-sided: only the funded row's primary moves 10% against it (cost per outcome +10%, net value or outcomes -10%)
- two-sided: the funded row moves 10% against it and the competitor 10% in its favour
Rows whose primary value is pending (null) are not ranked. Results go to the "Sensitivity" section of evaluation.md.
Usage: python code/evaluation/sensitivity.py [--traces DIR] [--requests CSV] [--dataset DIR] [--report PATH]
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
sys.path.insert(0, str(HERE))
import report_sections  # noqa: E402

LOWER_IS_BETTER = {"cost_per_outcome"}


def overtakes(objective, funded, rival, move):
    """True if `rival` beats `funded` after the funded row moves `move` against it and the rival `rival_move` for it."""
    f_move, r_move = move
    if objective in LOWER_IS_BETTER:
        return rival * (1 - r_move) < funded * (1 + f_move)
    return rival * (1 + r_move) > funded * (1 - f_move)


def case_sensitivity(objective, metric_rows, allocs, eligible):
    """Returns (funded rows ranked, one-sided changes, two-sided changes, details, rows already at or behind a rival).

    A funded row that a rival already ties or beats before any move (a cap, an ad limit or an accepted override
    decided it) is counted apart and not in the 10% columns."""
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in allocs}
    value = {}
    for m in metric_rows:
        key = (m["ad_variant_id"], m["scope"]["scope_id"])
        v = (m.get("primary") or {}).get("value")
        ok = (m.get("secondary") or {}).get("meets_limit")
        if v is not None and ok is True and eligible.get(key[1]):
            value[key] = float(v)
    ranked = one = two = behind = 0
    details = []
    for key in sorted(funded):
        if key not in value:
            continue
        ranked += 1
        rivals = [(k, v) for k, v in value.items() if k[1] == key[1] and k not in funded]
        if any(v == value[key] for k, v in rivals):
            behind += 1
            details.append((f"{key[0]}@{key[1]}", value[key], ["tie"], None))
            continue
        if any(overtakes(objective, value[key], v, (0.0, 0.0)) for k, v in rivals):
            behind += 1
            details.append((f"{key[0]}@{key[1]}", value[key], ["rival already better"], None))
            continue
        hit1 = [k for k, v in rivals if overtakes(objective, value[key], v, (0.10, 0.0))]
        hit2 = [k for k, v in rivals if overtakes(objective, value[key], v, (0.10, 0.10))]
        one += bool(hit1)
        two += bool(hit2)
        if hit2:
            details.append((f"{key[0]}@{key[1]}", value[key], [f"{k[0]} ({value[k]})" for k in hit2[:2]], bool(hit1)))
    return ranked, one, two, details, behind


def run(traces, requests, dataset):
    """Per case: (objective, funded rows ranked, one-sided changes, two-sided changes, details, rows already behind)."""
    with open(requests, encoding="utf-8", newline="") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}
    con = sqlite3.connect(f"{(Path(dataset) / 'case_scopes.sqlite').resolve().as_uri()}?mode=ro", uri=True)
    out = {}
    for cid, req in reqs.items():
        t = json.loads((Path(traces) / f"{cid}.json").read_text(encoding="utf-8"))
        row = t["final_row"]
        metric_rows = row["decision_metrics_json"]
        metric_rows = json.loads(metric_rows) if isinstance(metric_rows, str) else metric_rows
        allocs = row["allocations_json"]
        allocs = json.loads(allocs) if isinstance(allocs, str) else allocs
        eligible = {s: bool(e) for s, e in con.execute("select scope_id, eligible from case_scopes where case_id=?",
                                                        (cid,)).fetchall()}
        out[cid] = (req["objective"],) + case_sensitivity(req["objective"], metric_rows, allocs, eligible)
    return out


def section(res):
    """Markdown for the 'Sensitivity' section of evaluation.md."""
    by_obj = {}
    for obj, ranked, one, two, _, behind in res.values():
        s = by_obj.setdefault(obj, [0, 0, 0, 0, 0, 0])
        s[0] += 1
        s[1] += ranked
        s[2] += one
        s[3] += two
        s[4] += bool(two)
        s[5] += behind
    tot = [sum(s[i] for s in by_obj.values()) for i in range(6)]
    lines = ["## Sensitivity", "",
             "`code/evaluation/sensitivity.py` reads the agent traces. For every funded row it asks whether an "
             "unfunded competitor in the same scope would overtake it if the primary metric moved by 10%. The "
             "competitor must be eligible, meet the secondary limit and have a confirmed value. One-sided: only "
             "the funded row moves against itself (cost per outcome +10%, or net value / outcomes -10%). "
             "Two-sided: the funded row and the competitor move 10% in opposite directions. Pending values are "
             "not ranked. A funded row that a rival already ties or beats before any move is counted under \"Rival "
             "already level or better\" and left out of the 10% columns. A cap, an ad limit or an accepted override "
             "decided those rows.", "",
             "| Objective | Cases | Funded rows ranked | Rival already level or better | Change one-sided | Change two-sided | Cases with any two-sided change |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for obj, s in sorted(by_obj.items()):
        lines.append(f"| {obj} | {s[0]} | {s[1]} | {s[5]} | {s[2]} | {s[3]} | {s[4]} |")
    lines.append(f"| **all** | {tot[0]} | {tot[1]} | {tot[5]} | {tot[2]} | {tot[3]} | {tot[4]} |")
    ties = sum(1 for r in res.values() for d in r[4] if d[2] == ["tie"])
    ahead = sum(1 for r in res.values() for d in r[4] if d[2] == ["rival already better"])
    lines += ["", f"Rival already level or better: {ties} exact ties (equal primary value) and {ahead} rows where a "
                  "rival is already better. The planner chose those through an accepted override; the reason is in the "
                  "case trace (`raw_plan.override_reason`)."]
    behind_ids = sorted(cid for cid, r in res.items() for d in r[4] if d[2] == ["rival already better"])
    if behind_ids:
        lines.append(f"Rows where a rival is already better: {', '.join(behind_ids)}.")
    close = sorted(((cid, d) for cid, (_, _, _, two, det, _) in res.items() for d in det if d[3] is not None),
                   key=lambda x: x[0])
    if close:
        lines += ["", "Funded rows that a two-sided 10% move would change (first 40; one-sided as well where marked):"]
        for cid, (row, v, rivals, one) in close[:40]:
            lines.append(f"- `{cid}` {row} ({v}) vs {', '.join(rivals)}{' (one-sided too)' if one else ''}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--traces", default=str(CODE / "traces"))
    ap.add_argument("--dataset", default=os.environ.get("DATASET_DIR") or str(ROOT / "dataset"))
    ap.add_argument("--requests", default=None)
    ap.add_argument("--report", default=str(HERE / "evaluation.md"))
    a = ap.parse_args(argv)
    res = run(a.traces, a.requests or str(Path(a.dataset) / "marketing_requests.csv"), a.dataset)
    report_sections.write_section(a.report, "Sensitivity", section(res))
    two = sum(r[3] for r in res.values())
    print(f"sensitivity: {len(res)} cases, {sum(r[1] for r in res.values())} funded rows ranked, "
          f"{sum(r[5] for r in res.values())} already level or behind a rival, "
          f"{sum(r[2] for r in res.values())} change one-sided, {two} two-sided -> {a.report}")


if __name__ == "__main__":
    main()
