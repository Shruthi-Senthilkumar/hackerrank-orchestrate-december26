import sys,csv
sys.path.insert(0,"code"); sys.stdout.reconfigure(encoding="utf-8")
from agent import db, tools, evidence, planner
ids=[r["case_id"] for r in csv.DictReader(open("dataset/sample_marketing_requests.csv",encoding="utf-8"))]
inel=[]; weak=[]
for c in ids:
    req=tools.get_request(c); sc=tools.get_case_scopes(c)
    if any(s["eligible"] is False for s in sc): inel.append(c)
    pack=evidence.build_evidence_pack(c,sections=()); sug=planner.suggest_allocation(req,pack)
    fund={(a.ad_variant_id,a.scope_id) for a in sug}
    other=[r for r in pack["metrics"] if (r["ad_variant_id"],r["scope"]["scope_id"]) not in fund]
    if sug and other: weak.append((c,len(sug),len(other)))
print("ineligible-scope samples",inel[:6]); print("alloc+other rows",weak[:8])
r=db.query("outcome_reports","select report_id,reported_on from outcome_reports where reported_on>'2026-06-01' limit 1"); print(r)
