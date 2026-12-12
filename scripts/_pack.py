import sys,csv
sys.path.insert(0,"code")
from agent import evidence
ids=[r["case_id"] for r in csv.DictReader(open("dataset/marketing_requests.csv",encoding="utf-8"))]
sz=sorted((evidence.pack_tokens(evidence.build_evidence_pack(c)),c) for c in ids)
print("min",sz[0],"median",sz[len(sz)//2][0],"p90",sz[int(len(sz)*.9)][0],"max",sz[-1])
