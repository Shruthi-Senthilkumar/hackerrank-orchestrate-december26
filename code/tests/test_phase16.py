"""Phase 16: independent recompute (no agent imports) and the generated results page."""
import csv
import json
from pathlib import Path

from agent import config
from evaluation import recompute_check, report_sections


def test_recompute_check_imports_no_agent_code():
    src = Path(recompute_check.__file__).read_text(encoding="utf-8")
    assert "from agent" not in src and "import agent" not in src


def test_recompute_matches_a_worked_plan_and_catches_a_wrong_value(tmp_path):
    with open(config.DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        row = next(r for r in csv.DictReader(f) if r["case_id"] == "case_01")
    out = tmp_path / "o.csv"
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        w.writeheader()
        w.writerow(row)
    req = config.DATASET / "sample_marketing_requests.csv"
    checked, skipped, mism = recompute_check.run(out, req, config.DATASET)
    assert checked >= 1 and mism == []
    metrics = json.loads(row["decision_metrics_json"])
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in json.loads(row["allocations_json"])}
    target = next(m for m in metrics if (m["ad_variant_id"], m["scope"]["scope_id"]) in funded)
    target["primary"]["value"] = 999.0
    bad = dict(row, decision_metrics_json=json.dumps(metrics))
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        w.writeheader()
        w.writerow(bad)
    _, _, mism = recompute_check.run(out, req, config.DATASET)
    assert any(m[2] == "primary" for m in mism)


def test_evaluator_keeps_the_recompute_section():
    assert "Independent recompute" in report_sections.KEPT_SECTIONS
