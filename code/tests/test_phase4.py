import re
from pathlib import Path

import pytest

from agent import config, db, evidence, feasibility, llm, parser, planner, tools, verifier

AS_OF = "2026-05-30"


def _req(**kw):
    base = {"case_id": "case_01", "campaign_id": "campaign_x", "budget_usd": 100.0, "outcome_value_usd": None,
            "incentive_cost_usd": None, "secondary_limit_pct": 10.0, "decision_deadline": "2026-06-02",
            "objective": "cost_per_outcome", "success_event": "first_fulfilled_order", "as_of": AS_OF,
            "secondary_metric": "seven_day_uninstall_rate", "secondary_operator": "<=", "question": "q"}
    base.update(kw)
    return base


def mk_row(ad, sid, cap=60.0, p=5.0, s=4.0, ok=True, why="scope_max_spend", sec_status="confirmed", p_status="confirmed"):
    return {"ad_variant_id": ad, "scope": {"scope_id": sid}, "spend_usd": 20.0, "qualifying_outcomes": 4,
            "primary": {"name": "cost_per_outcome", "unit": "USD", "value": p, "status": p_status},
            "secondary": {"name": "seven_day_uninstall_rate", "unit": "percent", "value": s, "status": sec_status,
                          "numerator": 1, "denominator": 25, "operator": "<=", "limit": 10.0, "meets_limit": ok},
            "fundable_cap_usd": cap, "cap_binding": why, "src": {"deliveries": [], "outcomes": [], "secondary": []},
            "cap_sources": [sid]}


def mk_pack():
    return {"metrics": [mk_row("ad_1", "scope_1", 60, p=4.0), mk_row("ad_2", "scope_1", 80, p=6.0),
                        mk_row("ad_1", "scope_2", 100, p=5.0), mk_row("ad_3", "scope_2", 50, p=3.0, s=14.0, ok=False)],
            "scopes": [{"scope_id": "scope_1", "eligible": True, "max_spend_usd": 90},
                       {"scope_id": "scope_2", "eligible": True, "max_spend_usd": 200},
                       {"scope_id": "scope_9", "eligible": False, "max_spend_usd": 50}],
            "ads": [{"ad": "ad_1"}, {"ad": "ad_2"}, {"ad": "ad_3"}],
            "ab_tests": [{"comparison_id": "ab-test_01", "isolates_element": False,
                          "arms": [{"arm_id": "arm_01"}, {"arm_id": "arm_02"}]},
                         {"comparison_id": "ab-test_02", "isolates_element": True,
                          "arms": [{"arm_id": "arm_03"}, {"arm_id": "arm_04"}]}]}


def mk_ctx(parsed=None, creatives=None, **kw):
    return verifier.Ctx(req=_req(**kw), pack=mk_pack(), parsed=parsed or parser.ParsedQuestion(),
                        campaign_ads={"ad_1", "ad_2", "ad_3"}, creatives=creatives or {})


def A(ad, sid, amt):
    return {"ad_variant_id": ad, "scope": {"scope_id": sid}, "allocation_usd": amt}


def rules(viol):
    return {v.rule for v in viol}


# ---- rule 1: allocations ------------------------------------------------------------------------------

def test_allocation_rules():
    ctx = mk_ctx()
    ok = verifier.check_allocations([A("ad_1", "scope_1", 50), A("ad_1", "scope_2", 50)], 0, ctx)
    assert ok == []
    bad = verifier.check_allocations([
        A("ad_77", "scope_1", 10), A("ad_1", "scope_9", 10), A("ad_1", "scope_1", 0), A("ad_2", "scope_1", 85),
        A("ad_2", "scope_1", 5), A("ad_3", "scope_2", 20), A("ad_9", "scope_2", 5)], 7, ctx)
    assert {"alloc.ad_not_campaign", "alloc.scope_ineligible", "alloc.non_positive", "alloc.over_cap",
            "alloc.duplicate", "alloc.fails_limit", "alloc.no_evidence_row", "alloc.over_scope_cap",
            "alloc.unallocated_mismatch"} <= rules(bad)
    assert "alloc.scope_not_in_case" in rules(verifier.check_allocations([A("ad_1", "scope_77", 5)], 95, ctx))
    over = verifier.check_allocations([A("ad_1", "scope_1", 60), A("ad_1", "scope_2", 100)], None, ctx)
    assert "alloc.over_budget" in rules(over)


# ---- rule 2: metrics ---------------------------------------------------------------------------------

def test_metric_rules():
    ctx = mk_ctx()
    good = planner.decision_metrics(ctx.pack)
    assert verifier.check_metrics(good, ctx) == []
    bad = planner.decision_metrics(ctx.pack)
    bad[0] = {**bad[0], "primary": {**bad[0]["primary"], "value": 1.0}}
    bad[1] = {**bad[1], "secondary": {**bad[1]["secondary"], "status": "pending"}}
    bad[2] = {**bad[2], "secondary": {**bad[2]["secondary"], "meets_limit": False}}
    got = rules(verifier.check_metrics(bad[:3], ctx))
    assert {"metrics.mismatch", "metrics.pending_not_null", "metrics.meets_limit", "metrics.missing_rows"} <= got


# ---- rule 3: citations -------------------------------------------------------------------------------

def _row(**kw):
    base = {"case_id": "case_01", "allocations_json": [], "unallocated_budget_usd": 100, "decision_metrics_json": [],
            "creative_recommendations_json": [], "comparisons_json": [], "evidence_refs_json": [], "rationale": "ok"}
    base.update(kw)
    return base


def test_citation_rules_use_the_dataset_and_as_of():
    ctx = mk_ctx()
    refs = [{"source_id": s, "detail": "x"} for s in ("case_01", "scope_110", "ad_13", "delivery_01")]
    assert verifier.check_citations(_row(evidence_refs_json=refs), ctx) == []
    bad = [{"source_id": s, "detail": "x"} for s in ("scope_99999", "delivery_722", "case_02", "outcome-report_999999")]
    got = verifier.check_citations(_row(evidence_refs_json=bad), ctx)
    assert {"cite.unknown_id", "cite.after_as_of", "cite.other_case"} <= rules(got)
    assert tools.source_status("ab-test_01", AS_OF) == "future" and tools.source_status("video-segment_01", AS_OF) == "ok"


# ---- rule 4: creative claims -------------------------------------------------------------------------

def _video(description=True):
    d = {"duration_s": 10.0, "on_screen_text": "", "timeline": [
        {"start": "00:00", "end": "00:04", "visual": "barista", "on_screen_text": "Order ahead", "audio_or_voiceover": ""},
        {"start": "00:04", "end": "00:10", "visual": "phone", "on_screen_text": "Pick up in minutes", "audio_or_voiceover": ""}]}
    return {"ad_id": "ad_1", "ad_copy": "Skip the line. Order in the app and pick up fast.", "cta": "Order Now",
            "kind": "video", "description": d if description else None, "descriptions": [d] if description else [],
            "segments": [{"start_ms": 0, "end_ms": 4000}, {"start_ms": 4000, "end_ms": 10000}]}


def test_creative_rules():
    ctx = mk_ctx(creatives={"ad_1": _video(), "ad_2": _video(description=False)})
    rec = lambda **kw: {"ad_variant_id": "ad_1", "element": "video opening", "proposed_change": "x", **kw}
    assert verifier.check_creatives([rec(reference="00:04–00:07.8")], ctx) == []
    assert "creative.timestamp_beyond_video" in rules(verifier.check_creatives([rec(reference="00:12")], ctx))
    assert verifier.check_creatives([rec(element="copy", reference="“Order in the app and pick up fast.”")], ctx) == []
    assert verifier.check_creatives([rec(element="copy", reference="“Pick up in minutes”")], ctx) == []
    assert "creative.quote_not_found" in rules(
        verifier.check_creatives([rec(element="copy", reference="“Free delivery on every order today”")], ctx))
    bad = verifier.check_creatives([{"ad_variant_id": "ad_2", "element": "opening shot", "proposed_change": "x",
                                     "reference": "00:03"}], ctx)
    assert rules(bad) == {"creative.not_inspected"}
    assert "creative.no_ad_for_timestamp" in rules(
        verifier.check_creatives([{"ad_variant_id": None, "element": "opening", "proposed_change": "x", "reference": "00:03"}], ctx))


# ---- rule 5: comparisons -----------------------------------------------------------------------------

def test_comparison_rules():
    ctx = mk_ctx()
    ok_prop = {"status": "proposed", "arms": ["a", "b"], "varied": ["opening"], "held_fixed": ["audience"],
               "decision_rule": "Switch if cost per fulfilled order drops and the uninstall rate stays within the limit."}
    assert verifier.check_comparisons([ok_prop], ctx) == []
    bad = verifier.check_comparisons([
        {"status": "analyzed", "comparison_id": "ab-test_99", "arms": ["arm_01"], "finding": "x"},
        {"status": "analyzed", "comparison_id": "ab-test_01", "arms": ["arm_77"], "varied": ["opening"]},
        {"status": "proposed", "arms": [], "varied": [], "held_fixed": [], "decision_rule": "Switch if it feels better."}], ctx)
    assert {"cmp.unknown_comparison", "cmp.unknown_arms", "cmp.no_finding", "cmp.element_not_isolated",
            "cmp.proposed_incomplete", "cmp.decision_rule"} <= rules(bad)
    isolated = {"status": "analyzed", "comparison_id": "ab-test_02", "arms": ["arm_03", "arm_04"],
                "varied": ["opening"], "finding": "x"}
    assert verifier.check_comparisons([isolated], ctx) == []


# ---- rule 6: required content --------------------------------------------------------------------------

def test_required_content_rules():
    parsed = parser.ParsedQuestion(asks_for=["creative_edit", "ab_test_proposal"], per_arm_test_cost_usd=25)
    ctx = mk_ctx(parsed=parsed)
    got = rules(verifier.check_required(_row(), ctx))
    assert {"required.creative", "required.proposed_test"} <= got
    rec = [{"ad_variant_id": "ad_1", "element": "opening", "proposed_change": "x"}]
    prop = [{"status": "proposed", "arms": ["a", "b"], "varied": ["v"], "held_fixed": ["h"], "decision_rule": "x"}]
    assert "required.feasibility" in rules(verifier.check_required(_row(creative_recommendations_json=rec, comparisons_json=prop), ctx))
    prop[0].update(estimated_cost_usd=50, available_for_test_usd=60, fits_budget=True)
    assert verifier.check_required(_row(creative_recommendations_json=rec, comparisons_json=prop), ctx) == []
    brief_ctx = mk_ctx(parsed=parser.ParsedQuestion(asks_for=["new_creative_brief"]))
    assert "required.brief_parts" in rules(verifier.check_required(
        _row(creative_recommendations_json=[{"ad_variant_id": None, "element": "new", "proposed_change": "A scene"}],
             comparisons_json=prop), brief_ctx))
    full = [{"ad_variant_id": None, "element": "new", "proposed_change":
             "Scene: phone on a counter. Headline copy: Skip the line. CTA button: Order now."}]
    assert verifier.check_required(_row(creative_recommendations_json=full, comparisons_json=prop), brief_ctx) == []


# ---- feasibility --------------------------------------------------------------------------------------

def test_feasibility_math_and_deadline():
    parsed = parser.ParsedQuestion(per_arm_test_cost_usd=22, one_time_fees=[parser.Fee(label="setup", usd=6)],
                                   test_start_date="2026-01-28", required_per_arm=15, available_per_arm=34,
                                   daily_capacity_per_arm=18, review_days=2, result_needed_by="2026-01-31")
    f, notes = feasibility.fields(_req(budget_usd=100.0), parsed, rollout_total=47, n_arms=2)
    assert f["estimated_cost_usd"] == 50 and f["available_for_test_usd"] == 53 and f["fits_budget"] is True
    assert f["delivery_days"] == 1 and f["result_ready_on"] == "2026-01-31" and f["fits_deadline"] is True
    assert f["enough_sample"] is True and f["test_start_date"] == "2026-01-28"
    parsed.daily_capacity_per_arm = 7   # ceil(15/7) = 3 delivery days + 2 review days -> Feb 2
    f, _ = feasibility.fields(_req(budget_usd=100.0), parsed, 47, 2)
    assert f["result_ready_on"] == "2026-02-02" and f["fits_deadline"] is False
    f, _ = feasibility.fields(_req(budget_usd=100.0), parsed, 60, 2)
    assert f["fits_budget"] is False and f["available_for_test_usd"] == 40
    parsed.test_start_date = None
    f, notes = feasibility.fields(_req(), parsed, 0, 2)
    assert "fits_deadline" not in f and any("fits_deadline left unset" in n for n in notes)
    none, _ = feasibility.fields(_req(), parser.ParsedQuestion(), 0, 2)
    assert none == {}


# ---- allocation authority --------------------------------------------------------------------------------

def test_override_rejected_and_accepted():
    ctx = mk_ctx()
    ctx.suggestion = [planner.Alloc(ad_variant_id="ad_1", scope_id="scope_1", allocation_usd=60),
                      planner.Alloc(ad_variant_id="ad_1", scope_id="scope_2", allocation_usd=40)]
    same = planner.Plan(allocations=list(ctx.suggestion))
    notes = []
    assert planner.decide_allocations(ctx, same, notes) == ctx.suggestion and not notes
    smaller = planner.Plan(allocations=[planner.Alloc(ad_variant_id="ad_1", scope_id="scope_1", allocation_usd=60)])
    got = planner.decide_allocations(ctx, smaller, notes)
    assert got == ctx.suggestion and "override_rejected" in notes[-1]
    smaller.override_reason, smaller.override_evidence = "hold back, pending result", ["outcome-report_999"]
    assert planner.decide_allocations(ctx, smaller, notes) == ctx.suggestion        # cited id not in the pack
    ctx.pack["metrics"][0]["src"]["outcomes"] = ["outcome-report_5"]
    smaller.override_evidence = ["outcome-report_5"]
    got = planner.decide_allocations(ctx, smaller, notes)
    assert [(a.ad_variant_id, a.scope_id, a.allocation_usd) for a in got] == [("ad_1", "scope_1", 60)]
    assert "override_accepted" in notes[-1]
    bad = planner.Plan(allocations=[planner.Alloc(ad_variant_id="ad_3", scope_id="scope_2", allocation_usd=40)],
                       override_reason="best cost", override_evidence=["outcome-report_5"])
    assert planner.decide_allocations(ctx, bad, notes) == ctx.suggestion             # fails the limit -> verifier rejects
    assert "override_rejected" in notes[-1]


# ---- lite-path selection ------------------------------------------------------------------------------------

def test_lite_selection():
    req = _req()
    pack = mk_pack()
    pack["ab_tests"] = []
    pack["metrics"] = [mk_row("ad_1", "scope_1", 60, p=4.0), mk_row("ad_2", "scope_1", 80, p=6.0)]
    sug = planner.suggest_allocation(req, pack)
    only = parser.ParsedQuestion(asks_for=["allocation"])
    assert planner.lite_decision(req, pack, only, sug)[0] is True
    assert planner.lite_decision(req, pack, parser.ParsedQuestion(asks_for=["allocation", "ab_test_proposal"]), sug)[0] is False
    assert planner.lite_decision(req, pack, parser.ParsedQuestion(asks_for=[]), sug)[0] is False
    assert planner.lite_decision(req, pack, parser.ParsedQuestion(asks_for=["allocation"], min_confirmed_outcomes=9), sug)[0] is False
    near = dict(pack, metrics=[mk_row("ad_1", "scope_1", 60, p=4.0), mk_row("ad_2", "scope_1", 80, p=4.3)])
    ok, why = planner.lite_decision(req, near, only, planner.suggest_allocation(req, near))
    assert ok is False and "near tie" in why
    pend = dict(pack, metrics=pack["metrics"] + [mk_row("ad_3", "scope_2", 50, p=3.0, s=None, ok=None, sec_status="pending")])
    assert planner.lite_decision(req, pend, only, sug)[0] is False
    worse = dict(pack, metrics=pack["metrics"] + [mk_row("ad_3", "scope_2", 50, p=30.0, s=None, ok=None, sec_status="pending")])
    assert planner.lite_decision(req, worse, only, sug)[0] is True   # pending row cannot outrank the funded rows
    withtest = dict(pack, ab_tests=mk_pack()["ab_tests"])
    assert planner.lite_decision(req, withtest, only, sug)[0] is False


# ---- parser consistency ---------------------------------------------------------------------------------------

def test_parser_consistency_checks():
    q = "Price the test and report by January 31. The test slot starts January 28; ad_5 is worth $20 per unit."
    p = parser.ParsedQuestion(result_needed_by="2026-01-31", test_start_date="2026-01-28",
                              per_ad_unit_values=[parser.UnitValue(ad_id="ad_5", usd_per_unit=20)])
    clean, drops = parser.guard(p, q, _req(as_of="2026-01-27"), valid_ad_ids={"ad_5"})
    assert clean.result_needed_by == "2026-01-31" and clean.test_start_date == "2026-01-28" and not drops
    assert len(clean.per_ad_unit_values) == 1
    clean, drops = parser.guard(p, q, _req(as_of="2026-01-27"), valid_ad_ids={"ad_9"})
    assert not clean.per_ad_unit_values and any("not a campaign ad" in d for d in drops)
    clean, drops = parser.guard(p, q, _req(as_of="2026-02-15"), valid_ad_ids={"ad_5"})
    assert clean.result_needed_by is None and any("before as_of" in d for d in drops)
    p2 = parser.ParsedQuestion(result_needed_by="31 January", test_start_date="2026-03-03")
    clean, drops = parser.guard(p2, q, _req(as_of="2026-01-27"))
    assert clean.result_needed_by is None and clean.test_start_date is None and len(drops) == 2
    words = parser.ParsedQuestion(review_days=2, available_per_arm=8)
    clean, _ = parser.guard(words, "Allow two days after delivery; eight recipients per arm.", _req())
    assert clean.review_days == 2 and clean.available_per_arm == 8


def test_parser_reask_then_drop(monkeypatch):
    calls = []

    def fake(purpose, messages, schema, case_id=None, max_tokens=1500, meta=None, chain="planner"):
        calls.append(purpose)
        if purpose == "parse_question":
            return parser.ParsedQuestion(per_arm_test_cost_usd=999, asks_for=["allocation"])
        return parser.ParsedQuestion(per_arm_test_cost_usd=999, asks_for=["allocation"])

    monkeypatch.setattr(llm, "complete_json", fake)
    req = tools.get_request("case_01")
    clean, drops = parser.parse_question(req, "case_01", {}, quote_texts=[])
    assert calls == ["parse_question", "parse_question/reask"]
    assert clean.per_arm_test_cost_usd is None and any(d.startswith("after re-ask") for d in drops)


# ---- repair loop, fallback, end to end (mocked) ----------------------------------------------------------------

def _mock_plan_case(monkeypatch, plans, parsed=None):
    """plans: list of Plan objects returned in order for plan/repair calls."""
    seen = []
    it = iter(plans)

    def fake(purpose, messages, schema, case_id=None, max_tokens=1500, meta=None, chain="planner"):
        seen.append(purpose)
        if schema is parser.ParsedQuestion:
            return parsed or parser.ParsedQuestion(asks_for=["allocation", "ab_test_proposal"], question_type="allocation")
        plan = next(it)
        return planner.PlannerTurn(plan=plan) if schema is planner.PlannerTurn else plan

    monkeypatch.setattr(llm, "complete_json", fake)
    return seen


ALLOC_ONLY = parser.ParsedQuestion(asks_for=["allocation"], question_type="allocation")


def _good_plan(case_id="case_01"):
    req = tools.get_request(case_id)
    pack = evidence.build_evidence_pack(case_id, sections=())
    sug = planner.suggest_allocation(req, pack)
    return planner.Plan(allocations=sug, rationale="Goal, budget and limit met."), sug


def test_repair_then_fallback_path(monkeypatch):
    plan, sug = _good_plan()
    bad = plan.model_copy(deep=True)
    bad.evidence_refs = [planner.EvidenceRef(source_id="outcome-report_999999", detail="invented")]
    bad.creative_recommendations = [planner.CreativeRec(ad_variant_id=sug[0].ad_variant_id, element="opening shot",
                                                        proposed_change="x", reference="09:59")]
    # repair fixes the bad ref but not the timestamp -> fallback drops the creative item
    fixed_refs = bad.model_copy(deep=True)
    fixed_refs.evidence_refs = []
    seen = _mock_plan_case(monkeypatch, [bad, fixed_refs], ALLOC_ONLY)
    trace = {}
    row = planner.plan_case("case_01", trace)
    assert seen.count("repair") == 1
    assert trace["violations_initial"] and trace["repair_used"] and trace["fallback_used"]
    assert trace["violations_after_repair"]
    assert all(not v["rule"].startswith("cite") for v in trace["violations_after_repair"])
    assert trace["violations_final"] == []
    assert row["creative_recommendations_json"] == [] or all(c.get("reference") != "09:59"
                                                             for c in row["creative_recommendations_json"])
    assert "removed" in row["rationale"]
    assert {a["ad_variant_id"] for a in row["allocations_json"]} == {a.ad_variant_id for a in sug}


def test_repair_success_skips_fallback(monkeypatch):
    plan, _ = _good_plan()
    bad = plan.model_copy(deep=True)
    bad.comparisons = [planner.Comparison(status="analyzed", comparison_id="ab-test_99", arms=["arm_01"], finding="x")]
    good = plan.model_copy(deep=True)
    seen = _mock_plan_case(monkeypatch, [bad, good], ALLOC_ONLY)
    trace = {}
    planner.plan_case("case_01", trace)
    assert seen.count("repair") == 1 and trace["repair_used"] and not trace["fallback_used"]
    assert trace["violations_initial"] and trace["violations_after_repair"] == [] and trace["violations_final"] == []


def test_bad_citations_are_cleaned_without_a_model_turn(monkeypatch):
    plan, sug = _good_plan()
    bad = plan.model_copy(deep=True)
    bad.evidence_refs = [planner.EvidenceRef(source_id="scope_99999", detail="invented"),
                         planner.EvidenceRef(source_id="request", detail="invented")]
    bad.creative_recommendations = [planner.CreativeRec(ad_variant_id=sug[0].ad_variant_id, element="copy line",
                                                        proposed_change="x", source_id="evidence_1")]
    seen = _mock_plan_case(monkeypatch, [bad], ALLOC_ONLY)
    trace = {}
    row = planner.plan_case("case_01", trace)
    assert "repair" not in seen and trace["auto_cleaned"] == 3 and trace["violations_final"] == []
    assert all(r["source_id"] not in ("scope_99999", "request") for r in row["evidence_refs_json"])
    assert row["creative_recommendations_json"] and "source_id" not in row["creative_recommendations_json"][0]


def test_dropped_invalid_test_is_replaced_by_template(monkeypatch):
    plan, sug = _good_plan()
    empty_test = planner.Comparison(status="proposed", arms=[], varied=[], held_fixed=[], decision_rule="x")
    bad = plan.model_copy(deep=True)
    bad.comparisons = [empty_test]
    parsed = parser.ParsedQuestion(asks_for=["allocation", "ab_test_proposal"], per_arm_test_cost_usd=10)  # 10 = the request limit
    seen = _mock_plan_case(monkeypatch, [bad, bad], parsed)
    trace = {}
    row = planner.plan_case("case_01", trace)
    assert trace["fallback_used"] and trace["violations_final"] == []
    prop = [c for c in row["comparisons_json"] if c["status"] == "proposed"]
    assert prop and prop[0]["estimated_cost_usd"] == 20 and "fits_budget" in prop[0]
    assert any("template proposed test" in n for n in trace["notes"])


def test_clean_plan_needs_no_repair_and_override_is_logged(monkeypatch):
    plan, sug = _good_plan()
    plan.allocations = [planner.Alloc(ad_variant_id=sug[0].ad_variant_id, scope_id=sug[0].scope_id, allocation_usd=1)]
    seen = _mock_plan_case(monkeypatch, [plan], ALLOC_ONLY)
    trace = {}
    row = planner.plan_case("case_01", trace)
    assert "repair" not in seen and any("override_rejected" in n for n in trace["notes"])
    assert row["allocations_json"][0]["allocation_usd"] == sug[0].allocation_usd
    req = tools.get_request("case_01")
    assert row["unallocated_budget_usd"] == req["budget_usd"] - sum(a.allocation_usd for a in sug)
    assert trace["path"] in ("lite", "full")


# ---- no hardcoded ids or sample answers -------------------------------------------------------------------------

def test_no_hardcoded_case_ids_or_models_in_agent_code():
    agent_dir = Path(config.CODE_DIR) / "agent"
    for f in agent_dir.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"\bcase_\d+\b", text), f"case id literal in {f.name}"
        if f.name != "config.py":
            assert not re.search(r"qwen|gpt-oss|gemini-\d|llama|claude-", text), f"model name literal in {f.name}"
