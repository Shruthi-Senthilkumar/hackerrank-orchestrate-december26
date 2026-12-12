"""Offline replay: re-run the deterministic part of the planner (verify, cleanup, fallback) on stored traces.

No model call is made (OFFLINE=1; the repair step is a stub that fails, which exercises the fallback).
"""
import json
import os
import sys
from pathlib import Path

os.environ["OFFLINE"] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
sys.stdout.reconfigure(encoding="utf-8")
from agent import config, evidence, llm, parser, planner, tools  # noqa: E402


def no_repair(ctx, plan, violations, meta, chain):
    raise llm.LLMError("replay: no model repair")


def replay(path):
    old = json.loads(Path(path).read_text(encoding="utf-8"))
    cid = old["case_id"]
    req = tools.get_request(cid)
    parsed = parser.ParsedQuestion(**old["parsed"])
    unit_values = {u.ad_id: u.usd_per_unit for u in parsed.per_ad_unit_values}
    pack = evidence.build_evidence_pack(cid, unit_values=unit_values or None, sections=tuple(old.get("pack_sections", ())))
    ctx = planner.build_ctx(req, parsed, pack, planner.suggest_allocation(req, pack))
    plan = planner.Plan(**old["raw_plan"])
    trace = {}
    planner.finalize_plan(ctx, plan, trace, {}, old.get("path", "full") == "lite" and "lite" or "planner", repair_fn=no_repair)
    return old, trace


def main(folder=None):
    folder = Path(folder or config.TRACES_DIR)
    tot = {"old_initial": 0, "new_initial": 0, "new_final": 0, "template": 0, "dropped": 0}
    for p in sorted(folder.glob("case_*.json")):
        old, new = replay(p)
        tot["old_initial"] += len(old.get("violations_initial", []))
        tot["new_initial"] += len(new["violations_initial"])
        tot["new_final"] += len(new["violations_final"])
        tot["template"] += new["template_test_used"]
        tot["dropped"] += len(new["citations_dropped"])
        print(f"{old['case_id']}: initial {len(old.get('violations_initial', []))} -> {len(new['violations_initial'])}; "
              f"final {len(new['violations_final'])}; template={new['template_test_used']}; "
              f"citations dropped={[d['source_id'] for d in new['citations_dropped']]}")
    print("totals:", tot)


if __name__ == "__main__":
    main(*sys.argv[1:2])
