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


def _parsed(case_id):
    from agent import parser
    return parser.ParsedQuestion(**{k: v for k, v in json.loads(
        (config.TRACES_DIR / f"{case_id}.json").read_text(encoding="utf-8"))["parsed"].items()
        if k in parser.ParsedQuestion.model_fields})


def test_clearance_date_becomes_the_test_start_date():
    # case_138 / case_426: the signed note gives the start only as "talent clearance ... begins 2026-12-10"
    from agent import feasibility, parser, tools
    for cid, start, ready in (("case_138", "2026-12-10", "2026-12-13"), ("case_426", "2026-12-11", "2026-12-14")):
        req = tools.get_request(cid)
        p = parser.fill_test_terms_from_notes(_parsed(cid), tools.get_test_term_texts(cid, req["as_of"]))
        assert p.test_start_date == start and str(feasibility.result_date(p)[0]) == ready


def test_two_quote_slots_pick_the_largest_feasible_one():
    # case_433: Accelerated (16/arm, 17 available, 1 day) fits by 02-25; Standard (24/arm, 2 days) does not
    # case_459: Accelerated has only 13 available, Standard is late: report Standard so fits_deadline is false
    from agent import feasibility, parser, tools
    req = tools.get_request("case_433")
    p = parser.fill_test_terms_from_notes(_parsed("case_433"), tools.get_test_term_texts("case_433", req["as_of"]))
    assert (p.required_per_arm, p.available_per_arm, p.per_arm_test_cost_usd) == (16.0, 17.0, 11.0)
    assert str(feasibility.result_date(p)[0]) == "2026-02-25"
    req = tools.get_request("case_459")
    p = parser.fill_test_terms_from_notes(_parsed("case_459"), tools.get_test_term_texts("case_459", req["as_of"]))
    assert p.required_per_arm == 24.0 and str(feasibility.result_date(p)[0]) == "2026-02-26"


def test_fill_never_overrides_parsed_values():
    from agent import parser
    p = parser.ParsedQuestion(test_start_date="2026-01-01", result_needed_by="2026-01-05", review_days=1)
    texts = [{"text": "Talent clearance begins 2026-02-02."}]
    assert parser.fill_test_terms_from_notes(p, texts) == p


def _ctx(case_id, asks):
    from agent import evidence, parser, planner, tools
    req = tools.get_request(case_id)
    pack = evidence.build_evidence_pack(case_id, sections=())
    return planner.build_ctx(req, parser.ParsedQuestion(asks_for=asks), pack, planner.suggest_allocation(req, pack))


def test_creative_edit_without_a_test_request_needs_no_test():
    from agent import verifier
    row = {"creative_recommendations_json": [{"ad_variant_id": "ad_13", "element": "opening", "proposed_change": "x"}],
           "comparisons_json": [], "rationale": "x"}
    assert not [v for v in verifier.check_required(row, _ctx("case_01", ["allocation", "creative_edit"]))
                if v.rule == "required.proposed_test"]
    assert [v for v in verifier.check_required(row, _ctx("case_01", ["allocation", "creative_edit", "ab_test_proposal"]))
            if v.rule == "required.proposed_test"]


def test_new_creative_brief_may_be_written_as_an_edit_of_an_existing_ad():
    from agent import verifier
    recs = [{"ad_variant_id": "ad_107", "element": "Scene", "proposed_change": "Keep the direct-to-camera opening."},
            {"ad_variant_id": "ad_107", "element": "Copy", "proposed_change": "Lead with \\u201cCheck your link.\\u201d"},
            {"ad_variant_id": "ad_107", "element": "CTA", "proposed_change": "Keep the \\u201cSign Up\\u201d CTA."}]
    row = {"creative_recommendations_json": recs, "comparisons_json": [], "rationale": "x"}
    assert not [v for v in verifier.check_required(row, _ctx("case_170", ["allocation", "new_creative_brief"]))
                if v.rule == "required.brief_parts"]


def test_viewer_decision_card_and_index_are_static():
    from evaluation import viewer
    trace = json.loads(((config.TRACES_DIR / "case_59.json") if (config.TRACES_DIR / "case_59.json").is_file()
                        else sorted(config.TRACES_DIR.glob("case_*.json"))[0]).read_text(encoding="utf-8"))
    page = viewer.render(trace)
    assert 'id="card"' in page and "Margin to next best" in page and "<script" not in page
    index = viewer.render_index([trace])
    assert "default-src 'none'" in index and "<script" not in index and 'type="radio"' in index
    assert f'href="{trace["case_id"]}.html"' in index
