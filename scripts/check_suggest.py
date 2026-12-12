"""Offline check: how often does the code's best-first suggestion equal the worked sample allocations?"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.stdout.reconfigure(encoding="utf-8")
from agent import evidence, planner, tools  # noqa: E402

ref = {r["case_id"]: r for r in csv.DictReader(open(ROOT / "dataset" / "sample_output.csv", encoding="utf-8", newline=""))}
exact = pairs = 0
bad = []
for cid, r in ref.items():
    req = tools.get_request(cid)
    pack = evidence.build_evidence_pack(cid, sections=())
    mine = {(a.ad_variant_id, a.scope_id): a.allocation_usd for a in planner.suggest_allocation(req, pack)}
    want = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in json.loads(r["allocations_json"])}
    exact += mine == want
    pairs += set(mine) == set(want)
    if mine != want:
        bad.append(f"{cid} {req['objective'][:6]} budget={req['budget_usd']:.0f} mine={mine} ref={want}")
print(f"exact {exact}/{len(ref)}  same ad+scope {pairs}/{len(ref)}")
for b in bad[:14]:
    print(b[:230])
