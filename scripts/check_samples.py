"""Compare computed per ad x scope metrics with dataset/sample_output.csv decision_metrics_json."""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
from agent import evidence  # noqa: E402


def close(a, b):
    if a is None or b is None:
        return a is b
    return abs(a - b) < 0.011


def main(limit_lines=30):
    with open(ROOT / "dataset" / "sample_output.csv", encoding="utf-8", newline="") as f:
        samples = list(csv.DictReader(f))
    total = ok = 0
    bad = []
    for s in samples:
        cid = s["case_id"]
        mine = {(r["ad_variant_id"], r["scope"]["scope_id"]): r for r in evidence.compute_metrics(cid)}
        for exp in json.loads(s["decision_metrics_json"]):
            key = (exp["ad_variant_id"], exp["scope"]["scope_id"])
            got = mine.get(key)
            total += 1
            if got is None:
                bad.append(f"{cid} {key}: missing")
                continue
            ep, es, gp, gs = exp["primary"], exp["secondary"], got["primary"], got["secondary"]
            diffs = []
            if not close(ep["value"], gp["value"]) or ep["status"] != gp["status"]:
                diffs.append(f"primary exp={ep['value']}/{ep['status']} got={gp['value']}/{gp['status']}")
            if not close(es["value"], gs["value"]) or es["status"] != gs["status"] or es.get("meets_limit") != gs["meets_limit"]:
                diffs.append(f"secondary exp={es['value']}/{es['status']}/{es.get('meets_limit')} "
                             f"got={gs['value']}/{gs['status']}/{gs['meets_limit']}")
            if diffs:
                bad.append(f"{cid} {key}: " + "; ".join(diffs))
            else:
                ok += 1
    print(f"match {ok}/{total} = {100 * ok / total:.1f}%")
    for line in bad[:limit_lines]:
        print(line)
    if len(bad) > limit_lines:
        print(f"... {len(bad) - limit_lines} more")


if __name__ == "__main__":
    main()
