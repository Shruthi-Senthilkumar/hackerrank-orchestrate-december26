"""Compare a generated sample output with dataset/sample_output.csv (kept to about 40 lines)."""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(encoding="utf-8")


def load(path):
    with open(path, encoding="utf-8", newline="") as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def allocs(r):
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
            for a in json.loads(r["allocations_json"])}


def metric_keys(r):
    return {(m["ad_variant_id"], m["scope"]["scope_id"]): (m["primary"]["value"], m["secondary"]["value"],
                                                           m["secondary"].get("meets_limit"))
            for m in json.loads(r["decision_metrics_json"])}


def main(path):
    mine, ref = load(path), load(ROOT / "dataset" / "sample_output.csv")
    print(f"{'case':9}{'alloc ad,scope,$':18}{'ad+scope':10}{'unalloc':14}{'metrics':9}{'creative':10}comparisons")
    for cid, r in mine.items():
        w = ref[cid]
        a, b = allocs(r), allocs(w)
        exact = "match" if a == b else "DIFF"
        pairs = "match" if set(a) == set(b) else "DIFF"
        un = f"{r['unallocated_budget_usd']} vs {w['unallocated_budget_usd']}"
        ma, mb = metric_keys(r), metric_keys(w)
        mm = f"{sum(ma[k] == mb[k] for k in set(ma) & set(mb))}/{len(mb)}"
        cr = f"{len(json.loads(r['creative_recommendations_json']))} vs {len(json.loads(w['creative_recommendations_json']))}"
        cm = (f"{[c['status'] for c in json.loads(r['comparisons_json'])]} vs "
              f"{[c['status'] for c in json.loads(w['comparisons_json'])]}")
        print(f"{cid:9}{exact:18}{pairs:10}{un:14}{mm:9}{cr:10}{cm}")
        if a != b:
            print(f"    mine={a} ref={b}")
        priced = [(c["estimated_cost_usd"], c["available_for_test_usd"], c["fits_budget"])
                  for c in json.loads(r["comparisons_json"]) if "fits_budget" in c]
        if priced:
            print(f"    priced test (cost, available, fits): {priced}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "code" / ".cache" / "sample_out.csv"))
